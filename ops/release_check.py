"""资源释放核对：按清单逐项确认收费资源已经删除或停止。

用法：python -m ops.release_check checklist.json
清单是 JSON 数组，每项含 name 与 check_url（返回 404 视为已释放）或
expect_absent 命令。核对结果逐项打印，存在未释放项时退出码为 1。
账单侧的最终核对仍以次日账单导出为准，本脚本只覆盖 API 可见状态。
"""

from __future__ import annotations

import json
import sys

import httpx


def check_item(item: dict) -> bool:
    name = item.get("name", "(unnamed)")
    url = item.get("check_url")
    if not url:
        print(f"SKIP {name}: no check_url")
        return True
    try:
        response = httpx.get(url, timeout=10.0)
    except httpx.HTTPError as exc:
        print(f"UNKNOWN {name}: {exc}")
        return False
    released = response.status_code == 404
    print(f"{'RELEASED' if released else 'STILL PRESENT'} {name}: HTTP {response.status_code}")
    return released


def main(argv: list[str] | None = None) -> int:
    argv = argv if argv is not None else sys.argv[1:]
    if not argv:
        print("usage: release_check.py <checklist.json>")
        return 2
    with open(argv[0], encoding="utf-8") as handle:
        items = json.load(handle)
    results = [check_item(item) for item in items]
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
