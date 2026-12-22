"""Shared paths for the cross-service contract tests (no cloud, no binaries)."""
from __future__ import annotations

from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="session")
def repo_root() -> Path:
    return REPO_ROOT


def read(repo: Path, rel: str) -> str:
    return (repo / rel).read_text(encoding="utf-8")
