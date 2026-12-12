"""健康检查：对已部署的 Agent 服务与网关各探一次。

用法：python -m ops.healthcheck --agent-url http://host:8080 --gateway-url http://host:4000
退出码 0 表示两端均健康，1 表示至少一端异常。供启停脚本与故障演练调用。
"""

from __future__ import annotations

import argparse
import sys

import httpx


def probe(url: str, path: str, timeout: float = 10.0) -> bool:
    try:
        response = httpx.get(f"{url.rstrip('/')}{path}", timeout=timeout)
    except httpx.HTTPError as exc:
        print(f"FAIL {url}{path}: {exc}")
        return False
    ok = response.status_code == 200
    print(f"{'OK  ' if ok else 'FAIL'} {url}{path}: HTTP {response.status_code}")
    return ok


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Agent 服务与网关健康检查")
    parser.add_argument("--agent-url", required=True)
    parser.add_argument("--gateway-url", required=True)
    args = parser.parse_args(argv)
    results = [
        probe(args.agent_url, "/healthz"),
        probe(args.gateway_url, "/health/liveliness"),
    ]
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
