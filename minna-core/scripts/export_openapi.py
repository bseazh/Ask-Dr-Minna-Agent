"""导出最新 docs/api/openapi.json。

用法（在 minna-core 目录或任意目录执行均可，脚本自动定位仓库根）：

    python scripts/export_openapi.py            # 覆盖 docs/api/openapi.json
    python scripts/export_openapi.py --check    # 只校验文档是否与当前 app 一致，不写盘

退出码：0 一致（或已写出）；1 不一致（--check 模式）；2 导入 app 失败。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
DOC_PATH = REPO_ROOT / "docs" / "api" / "openapi.json"
# 保证从仓库根或任意 cwd 都能导入 minna 包
CORE_ROOT = Path(__file__).resolve().parents[1]
if str(CORE_ROOT) not in sys.path:
    sys.path.insert(0, str(CORE_ROOT))


def build_spec() -> dict:
    from minna.api.app import app  # noqa: E402  延迟导入，保证 sys.path 先就位

    return app.openapi()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check",
        action="store_true",
        help="只校验 docs/api/openapi.json 是否与当前 app 一致，不写盘",
    )
    args = parser.parse_args()

    try:
        spec = build_spec()
    except Exception as exc:  # pragma: no cover - 环境问题直接报错退出
        print(f"FAIL: 无法导入 minna.api.app: {exc}", file=sys.stderr)
        return 2

    current = json.loads(DOC_PATH.read_text(encoding="utf-8")) if DOC_PATH.exists() else None
    if current == spec:
        print(f"OK: {DOC_PATH.relative_to(REPO_ROOT)} 与当前 app 一致（{len(spec['paths'])} paths）")
        return 0

    if args.check:
        print(
            f"STALE: {DOC_PATH.relative_to(REPO_ROOT)} 与当前 app 不一致"
            f"（文档 {len((current or {}).get('paths', {}))} paths / app {len(spec['paths'])} paths），"
            f"请运行 python scripts/export_openapi.py 重新导出"
        )
        return 1

    DOC_PATH.parent.mkdir(parents=True, exist_ok=True)
    DOC_PATH.write_text(json.dumps(spec, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"WROTE: {DOC_PATH.relative_to(REPO_ROOT)}（{len(spec['paths'])} paths）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
