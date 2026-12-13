#!/usr/bin/env python3
"""Report frontend source files unreachable from ``src/main.ts`` (K5).

Walks the static import graph starting at the entry file and prints every
``.ts``/``.vue`` file under ``cv-engine/frontend/src`` that nothing reachable
imports. Used before deleting dead code (WP0.5): the deletion list must be the
output of this script, never a hand-maintained list.

Why static parsing is complete here (verified 2026-12-13, plan §9): the
frontend configures no path alias (no ``resolve.alias`` in ``vite.config.ts``,
no ``paths`` in the tsconfigs), so every intra-``src`` import is relative; the
router lazy-loads pages via ``import('...')`` which the parser handles; and the
guard below fails loudly if any dynamic-loading construct appears. Import
matching includes ``from``/``import(...)``/bare-import forms; ``from '...'``
inside comments only over-approximates the reachable set, which errs on the
safe side for deletion.

Usage: ``python3 scripts/check_frontend_reachability.py``. Prints the
unreachable count and list; exit code is non-zero only when the analysis
guards trip (dynamic constructs found, entry missing).
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
FRONTEND_SRC = REPO_ROOT / "cv-engine" / "frontend" / "src"
ENTRY = FRONTEND_SRC / "main.ts"

# `from '...'` (static and re-exports), bare `import '...'`, dynamic `import('...')`.
FROM_RE = re.compile(r"""from\s+['"]([^'"]+)['"]""")
BARE_RE = re.compile(r"""^\s*import\s+['"]([^'"]+)['"]""", re.MULTILINE)
DYN_RE = re.compile(r"""import\(\s*['"]([^'"]+)['"]""")

# Constructs that would make static parsing incomplete; analysis must not
# run (and this script must not exit 0) while any of them is present.
GUARD_RE = re.compile(r"""import\.meta\.glob|defineAsyncComponent|\.component\(""")

EXT_CANDIDATES = ("", ".ts", ".vue", ".js", ".tsx", "/index.ts", "/index.vue")


def _resolve(specifier: str, importer: Path) -> Path | None:
    """Map an import specifier to a file on disk, or None for externals."""
    if not specifier.startswith("."):
        return None  # bare package specifier (vue, pinia, ...) — external
    base = (importer.parent / specifier).resolve()
    for suffix in EXT_CANDIDATES:
        candidate = Path(str(base) + suffix)
        if candidate.is_file():
            return candidate
    return None


def reachable() -> set[Path]:
    if not ENTRY.is_file():
        print(f"entry missing: {ENTRY}", file=sys.stderr)
        raise SystemExit(2)
    seen: set[Path] = set()
    stack = [ENTRY]
    while stack:
        current = stack.pop()
        if current in seen:
            continue
        seen.add(current)
        text = current.read_text(encoding="utf-8", errors="replace")
        specifiers = (
            [m.group(1) for m in FROM_RE.finditer(text)]
            + BARE_RE.findall(text)
            + DYN_RE.findall(text)
        )
        for spec in specifiers:
            target = _resolve(spec, current)
            if target is not None and target not in seen:
                stack.append(target)
    return seen


def main() -> int:
    guard_hits = sorted(
        str(p.relative_to(REPO_ROOT))
        for p in FRONTEND_SRC.rglob("*")
        if p.is_file() and p.suffix in (".ts", ".vue") and GUARD_RE.search(p.read_text(encoding="utf-8", errors="replace"))
    )
    if guard_hits:
        print("dynamic-loading constructs found — static analysis incomplete:", file=sys.stderr)
        for hit in guard_hits:
            print(f"  {hit}", file=sys.stderr)
        return 2

    reach = reachable()
    everything = {p for p in FRONTEND_SRC.rglob("*") if p.is_file() and p.suffix in (".ts", ".vue")}
    unreachable = sorted(everything - reach)
    lines = sum(
        len(p.read_text(encoding="utf-8", errors="replace").splitlines()) for p in unreachable
    )
    print(f"reachable: {len(reach)} files; unreachable: {len(unreachable)} files, {lines} lines")
    for p in unreachable:
        print(f"  {p.relative_to(REPO_ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
