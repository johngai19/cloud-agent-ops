"""第 8 章集群部署文件的静态校验（deploy/gke 与 infra/cluster）。

只读仓内文件，不访问任何集群与云接口。校验四件事，原生清单的
对象齐备且互相引用成立，环境取值文件只许以摘要指定镜像，Argo CD
应用的同步口径与自动扩缩不冲突，原生清单与 Helm 图表渲染结果
逐对象一致。最后一项需要本机装有 Helm，缺 Helm 时跳过。
"""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
GKE = ROOT / "deploy" / "gke"
MANIFESTS = GKE / "manifests"
CHART = GKE / "chart"
HELM = os.environ.get("HELM_BIN") or shutil.which("helm")


def load_all(text: str) -> dict[tuple[str, str], dict]:
    """把多文档 YAML 按（类型，名称）建索引，便于逐对象比较。"""
    docs = [doc for doc in yaml.safe_load_all(text) if doc]
    return {(doc["kind"], doc["metadata"]["name"]): doc for doc in docs}


def manifests() -> dict[tuple[str, str], dict]:
    merged: dict[tuple[str, str], dict] = {}
    for path in sorted(MANIFESTS.glob("*.yaml")):
        merged.update(load_all(path.read_text(encoding="utf-8")))
    return merged


def render_chart(*extra: str) -> dict[tuple[str, str], dict]:
    proc = subprocess.run(
        [HELM, "template", "cloud-ops-agent", str(CHART), *extra],
        capture_output=True, text=True, check=True,
    )
    return load_all(proc.stdout)


def container(objects: dict) -> dict:
    return objects[("Deployment", "cloud-ops-agent")]["spec"]["template"]["spec"]["containers"][0]


def test_manifest_objects_complete():
    assert set(manifests()) == {
        ("ServiceAccount", "cloud-ops-agent"),
        ("Deployment", "cloud-ops-agent"),
        ("Service", "cloud-ops-agent"),
        ("Service", "cloud-ops-gateway"),
        ("HorizontalPodAutoscaler", "cloud-ops-agent"),
        ("PodDisruptionBudget", "cloud-ops-agent"),
    }


def test_deployment_references_resolve():
    objects = manifests()
    pod = objects[("Deployment", "cloud-ops-agent")]["spec"]["template"]
    assert ("ServiceAccount", pod["spec"]["serviceAccountName"]) in objects
    env = {item["name"]: item for item in pod["spec"]["containers"][0]["env"]}
    host = env["MODEL_BASE_URL"]["value"].split("//")[1].split(":")[0]
    assert ("Service", host) in objects
    assert "value" not in env["MODEL_API_KEY"]
    budget = objects[("PodDisruptionBudget", "cloud-ops-agent")]["spec"]
    for key, value in budget["selector"]["matchLabels"].items():
        assert pod["metadata"]["labels"][key] == value


def test_pod_template_carries_cost_labels():
    labels = manifests()[("Deployment", "cloud-ops-agent")]["spec"]["template"]["metadata"]["labels"]
    assert {"team", "env", "workload"} <= set(labels)


def test_disruption_budget_allows_node_drain():
    objects = manifests()
    replicas = objects[("Deployment", "cloud-ops-agent")]["spec"]["replicas"]
    min_available = objects[("PodDisruptionBudget", "cloud-ops-agent")]["spec"]["minAvailable"]
    assert 1 <= min_available < replicas


def test_grace_period_covers_long_tasks():
    pod = manifests()[("Deployment", "cloud-ops-agent")]["spec"]["template"]["spec"]
    assert pod["terminationGracePeriodSeconds"] == 900
    assert pod["containers"][0]["lifecycle"]["preStop"]["sleep"]["seconds"] > 0


def test_gateway_alias_points_to_vm_internal_name():
    spec = manifests()[("Service", "cloud-ops-gateway")]["spec"]
    assert spec["type"] == "ExternalName"
    assert spec["externalName"] == "cloud-ops-agent-vm.asia-east2-a.c.PROJECT_ID.internal"


def test_prod_values_have_no_placeholder():
    text = (CHART / "values-prod.yaml").read_text(encoding="utf-8")
    values = yaml.safe_load(text)
    assert "PROJECT_ID" not in str(values)
    assert "digest" in values["image"]


def test_secret_sync_targets_match_deployment():
    objects = load_all((GKE / "platform" / "secret-sync.yaml").read_text(encoding="utf-8"))
    ref = {item["name"]: item for item in container(manifests())["env"]}["MODEL_API_KEY"]
    ref = ref["valueFrom"]["secretKeyRef"]
    sync = objects[("SecretSync", ref["name"])]["spec"]
    provider = objects[("SecretProviderClass", sync["secretProviderClassName"])]["spec"]
    paths = {item["path"] for item in yaml.safe_load(provider["parameters"]["secrets"])}
    keys = {item["targetKey"]: item["sourcePath"] for item in sync["secretObject"]["data"]}
    assert keys[ref["key"]] in paths


def test_argocd_application_leaves_replicas_to_hpa():
    objects = load_all((GKE / "argocd" / "application.yaml").read_text(encoding="utf-8"))
    app = objects[("Application", "cloud-ops-agent")]["spec"]
    ignored = [
        pointer for rule in app["ignoreDifferences"] if rule["kind"] == "Deployment"
        for pointer in rule["jsonPointers"]
    ]
    assert "/spec/replicas" in ignored
    assert "RespectIgnoreDifferences=true" in app["syncPolicy"]["syncOptions"]
    assert app["syncPolicy"]["automated"]["selfHeal"] is True
    project = objects[("AppProject", app["project"])]["spec"]
    assert app["source"]["repoURL"] in project["sourceRepos"]
    allowed = {(item["group"], item["kind"]) for item in project["namespaceResourceWhitelist"]}
    for kind, name in manifests():
        group = {
            "Deployment": "apps", "HorizontalPodAutoscaler": "autoscaling", "PodDisruptionBudget": "policy",
        }.get(kind, "")
        assert (group, kind) in allowed, name
    assert (ROOT / app["source"]["path"]).is_dir()
    for name in app["source"]["helm"]["valueFiles"]:
        assert (ROOT / app["source"]["path"] / name).is_file()


def test_cluster_module_registers_window_and_surge():
    text = (ROOT / "infra" / "cluster" / "main.tf").read_text(encoding="utf-8")
    for field in ("maintenance_policy", "recurring_window", "upgrade_settings", "secret_sync_config",
                  "cost_management_config", "cluster_ipv4_cidr"):
        assert field in text, field


def test_render_script_replaces_placeholder():
    script = GKE / "render.sh"
    proc = subprocess.run(
        ["bash", str(script)], capture_output=True, text=True, check=True,
        env={**os.environ, "PROJECT_ID": "demo-project"},
    )
    assert "PROJECT_ID" not in proc.stdout
    assert set(load_all(proc.stdout)) == set(manifests())


def test_render_script_requires_project_id():
    env = {key: value for key, value in os.environ.items() if key != "PROJECT_ID"}
    proc = subprocess.run(
        ["bash", str(GKE / "render.sh")], capture_output=True, text=True, check=False, env=env,
    )
    assert proc.returncode != 0


@pytest.mark.skipif(HELM is None, reason="本机未装 Helm")
def test_chart_matches_manifests():
    rendered = render_chart()
    # imagePullPolicy 只在图表一侧给出，其余字段逐项一致。
    container(rendered).pop("imagePullPolicy")
    assert rendered == manifests()


@pytest.mark.skipif(HELM is None, reason="本机未装 Helm")
def test_chart_prefers_digest_over_tag():
    digest = "sha256:" + "a" * 64
    rendered = render_chart("-f", str(CHART / "values-prod.yaml"), "--set", f"image.digest={digest}")
    image = container(rendered)["image"]
    assert image == f"asia-east2-docker.pkg.dev/cloud-agent-ops/cloud-ops/agent@{digest}"
