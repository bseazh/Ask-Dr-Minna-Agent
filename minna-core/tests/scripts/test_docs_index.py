"""Gate tests for the docs index checker (K3, WP0.3).

Two layers:

- Live-repo assertions: the real ``docs/README.md`` covers every curated
  ``docs/`` file and subdirectory, and no tracked markdown link is broken.
  Anyone adding a doc without indexing it, or moving a file without fixing
  its inbound links, turns these red.
- Synthetic-fixture assertions: the checker itself flags a missing index
  entry and a broken link on a throwaway tree. Without these, a checker that
  silently stopped looking (empty glob, wrong root) would keep the live
  assertions green while catching nothing.
"""
from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
CHECKER = REPO_ROOT / "scripts" / "check_docs_index.py"


def _load_checker():
    spec = importlib.util.spec_from_file_location("check_docs_index", CHECKER)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def test_live_docs_index_covers_every_doc_and_subdir():
    module = _load_checker()
    assert module.curated_missing() == []
    assert module.subdirs_missing() == []


def test_live_repo_has_no_broken_markdown_links():
    module = _load_checker()
    assert module.broken_links() == []


@pytest.fixture()
def sandbox(tmp_path: Path) -> Path:
    """A miniature repo: docs/ with one indexed doc, an unindexed doc and an
    unindexed directory (the README deliberately mentions neither)."""
    docs = tmp_path / "docs"
    docs.mkdir()
    (docs / "README.md").write_text("# index\n\n- [known](known.md)\n", encoding="utf-8")
    (docs / "known.md").write_text("# known\n", encoding="utf-8")
    (docs / "unknown.md").write_text("# nobody links me\n", encoding="utf-8")
    (docs / "reports").mkdir()
    return tmp_path


def test_checker_flags_unindexed_doc(sandbox: Path):
    module = _load_checker()
    module.REPO_ROOT = sandbox
    module.DOCS_DIR = sandbox / "docs"
    module.INDEX_FILE = sandbox / "docs" / "README.md"

    assert module.curated_missing() == ["docs/unknown.md"]
    assert module.subdirs_missing() == ["docs/reports/"]


def test_checker_flags_broken_link(sandbox: Path):
    module = _load_checker()
    module.REPO_ROOT = sandbox
    module.DOCS_DIR = sandbox / "docs"
    module.INDEX_FILE = sandbox / "docs" / "README.md"
    (sandbox / "known.md").write_text("# known\n\n[ghost](ghost.md)\n", encoding="utf-8")
    module.SCAN_ROOTS = ()
    module.SCAN_EXTRA_FILES = ("known.md",)

    assert module.broken_links() == ["known.md -> ghost.md"]


def test_checker_ignores_anchors_and_external_targets(sandbox: Path):
    module = _load_checker()
    module.REPO_ROOT = sandbox
    module.DOCS_DIR = sandbox / "docs"
    module.INDEX_FILE = sandbox / "docs" / "README.md"
    (sandbox / "known.md").write_text(
        "# known\n\n[sec](#sec) [web](https://example.com) [dir](docs/reports/)\n",
        encoding="utf-8",
    )
    module.SCAN_ROOTS = ()
    module.SCAN_EXTRA_FILES = ("known.md",)

    assert module.broken_links() == []
