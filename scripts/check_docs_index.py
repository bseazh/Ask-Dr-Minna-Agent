#!/usr/bin/env python3
"""Check the docs index covers every doc and no markdown link is broken (K3).

Two counts, both must be zero for a green exit:

- ``missing``: curated files under ``docs/`` (top-level ``*.md``/``*.html``
  plus the ``18_架构全景图.png`` figure) that ``docs/README.md`` never links.
  Generated directories (``reports/``, ``eval/`` artifacts) are covered at
  directory granularity: every immediate subdirectory of ``docs/`` must be
  linked from ``docs/README.md`` instead of each file inside it.
- ``broken``: relative markdown links in tracked ``*.md`` files (docs, specs,
  intent, root, devpack, minna-core docs) whose target does not exist on
  disk. Absolute ``/Users/...`` paths and pure anchors are ignored; the
  absolute-path regression is gated separately by the redline script.

Usage: ``python3 scripts/check_docs_index.py [--markdown]``. ``--markdown``
prints the two lists so a human can fix them; the default prints one summary
line per count. Exit code is non-zero when either count is positive.
"""
from __future__ import annotations

import argparse
import re
import sys
import urllib.parse
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
DOCS_DIR = REPO_ROOT / "docs"
INDEX_FILE = DOCS_DIR / "README.md"

# Curated top-level files the index must link individually. Generated report
# artifacts live in subdirectories (covered at directory granularity below).
CURATED_SUFFIXES = (".md", ".html")
CURATED_EXTRA = {"18_架构全景图.png"}
# Files the index intentionally does not link individually.
INDEX_SELF = {"README.md"}

LINK_RE = re.compile(r"\[[^\]]*\]\(([^)\s]+)\)")
SCAN_ROOTS = ("docs", "specs", "intent", "devpack", "minna-core/docs")
SCAN_EXTRA_FILES = ("README.md", "AGENTS.md", "cv-engine/AGENTS.md")


def curated_missing() -> list[str]:
    """Top-level docs files never referenced by docs/README.md."""
    index_text = INDEX_FILE.read_text(encoding="utf-8")
    missing: list[str] = []
    for entry in sorted(DOCS_DIR.iterdir()):
        if entry.name in INDEX_SELF:
            continue
        if entry.is_file() and (
            entry.name.endswith(CURATED_SUFFIXES) or entry.name in CURATED_EXTRA
        ):
            if entry.name not in index_text:
                missing.append(f"docs/{entry.name}")
    return missing


def subdirs_missing() -> list[str]:
    """Immediate subdirectories of docs/ never referenced by docs/README.md."""
    index_text = INDEX_FILE.read_text(encoding="utf-8")
    missing: list[str] = []
    for entry in sorted(DOCS_DIR.iterdir()):
        # Require the trailing slash: a bare mention of the word inside other
        # prose (a filename containing it, a different path) must not count.
        if entry.is_dir() and f"{entry.name}/" not in index_text:
            missing.append(f"docs/{entry.name}/")
    return missing


def _tracked_md_files() -> list[Path]:
    files = [REPO_ROOT / name for name in SCAN_EXTRA_FILES]
    for root in SCAN_ROOTS:
        root_path = REPO_ROOT / root
        if root_path.is_dir():
            files.extend(p for p in root_path.rglob("*.md"))
    return sorted(p for p in files if p.is_file())


def broken_links() -> list[str]:
    """Relative markdown links whose target is missing on disk."""
    broken: list[str] = []
    for md in _tracked_md_files():
        text = md.read_text(encoding="utf-8", errors="replace")
        for match in LINK_RE.finditer(text):
            target = match.group(1)
            if target.startswith(("http://", "https://", "file://", "mailto:", "#")):
                continue
            path_part = urllib.parse.unquote(target.split("#", 1)[0])
            if path_part.startswith("@"):  # obsidian-style embed prefix
                path_part = path_part[1:]
            if not path_part or path_part.startswith("/"):
                continue  # absolute repo paths are the redline script's job
            if not (md.parent / path_part).exists():
                broken.append(f"{md.relative_to(REPO_ROOT)} -> {target}")
    return broken


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--markdown", action="store_true", help="list every finding")
    args = parser.parse_args()

    missing = curated_missing() + subdirs_missing()
    broken = broken_links()

    if args.markdown:
        for item in missing:
            print(f"MISSING {item}")
        for item in broken:
            print(f"BROKEN {item}")
    print(f"docs index coverage: {len(missing)} missing")
    print(f"markdown links: {len(broken)} broken")
    return 1 if missing or broken else 0


if __name__ == "__main__":
    sys.exit(main())
