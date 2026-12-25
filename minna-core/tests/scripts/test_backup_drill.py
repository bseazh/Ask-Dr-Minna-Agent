"""Subprocess-level tests for the backup/restore drill script (F24, D-F24-1).

The drill is a bash script driving a real local PostgreSQL. These tests do
not need app fixtures — they run the script as a subprocess against the
local PG14 instance and assert on the two failure classes a duty operator
must be able to tell apart:

- usage errors (unknown flag -> exit 2, "Unknown argument")
- corrupt-backup rejection (--restore-from a garbage file -> the dedicated
  ``dump integrity check failed (pg_restore -l)`` wording, raised BEFORE the
  scratch DB is created, so the cleanup trap leaves no TEST_DB behind)

The corrupt case only ever points the drill at ``minna_e2e`` read-only
(preflight/inventory/counts); the drill's own scratch DB names are unique to
this suite and dropped by the script itself.
"""
from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
DRILL = REPO_ROOT / "minna-core" / "scripts" / "pg_backup_restore_drill.sh"

# Local environment facts (verified 2026-12-25, see task-3C report):
# PostgreSQL 14.20 (Homebrew postgresql@14), superuser Apple, server on
# 127.0.0.1:5432. The script's built-in defaults (postgresql@16 / postgres)
# do not match this machine, so every run pins them via env.
PG_BIN = "/opt/homebrew/opt/postgresql@14/bin"
PG_HOST = "127.0.0.1"
PG_PORT = "5432"
PG_USER = "Apple"
PSQL = f"{PG_BIN}/psql"
SRC_DB = "minna_e2e"  # read-only access only (SHOW server_version / pg_tables / count(*))
CORRUPT_TEST_DB = "minna_drill_corrupt_test"  # drill scratch DB, dropped by the script

INTEGRITY_FAIL_WORDING = "dump integrity check failed (pg_restore -l)"
USAGE_FAIL_WORDING = "Unknown argument"


def _drill_env(test_db: str) -> dict[str, str]:
    env = dict(os.environ)
    env.update(
        {
            "PG_BIN": PG_BIN,
            "PG_HOST": PG_HOST,
            "PG_PORT": PG_PORT,
            "PG_USER": PG_USER,
            "SRC_DB": SRC_DB,
            "TEST_DB": test_db,
        }
    )
    return env


def _run_drill(args: list[str], test_db: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["bash", str(DRILL), *args],
        env=_drill_env(test_db),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        timeout=120,
        check=False,
    )


def _scratch_db_exists(db: str) -> bool:
    out = subprocess.run(
        [
            PSQL,
            "-h", PG_HOST,
            "-p", PG_PORT,
            "-U", PG_USER,
            "-d", "postgres",
            "-At",
            "-c", f"SELECT count(*) FROM pg_database WHERE datname='{db}'",
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        timeout=30,
        check=False,
    )
    return out.stdout.strip() == "1"


@pytest.fixture(scope="module")
def corrupt_dump(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A >512-byte text file that is definitely not a pg_dump -Fc archive."""
    path = tmp_path_factory.mktemp("drill") / "corrupt.dump"
    path.write_bytes(b"this is definitely not a pg_dump custom-format archive.\n" * 12)
    assert path.stat().st_size >= 512
    return path


def test_restore_aborts_on_corrupt_backup(corrupt_dump: Path) -> None:
    """D-F24-1: a corrupt backup must be rejected by the pg_restore -l
    integrity precheck with the dedicated wording, before any scratch DB is
    created, and the cleanup trap must leave no TEST_DB behind."""
    result = _run_drill(["--restore-from", str(corrupt_dump)], CORRUPT_TEST_DB)

    assert result.returncode != 0, f"expected failure, stdout:\n{result.stdout}"
    assert "[FAIL]" in result.stderr, f"stderr:\n{result.stderr}"
    assert INTEGRITY_FAIL_WORDING in result.stderr, f"stderr:\n{result.stderr}"
    assert _scratch_db_exists(CORRUPT_TEST_DB) is False, (
        f"scratch DB {CORRUPT_TEST_DB} was left behind after the abort"
    )


def test_corrupt_and_usage_failures_are_distinguishable(corrupt_dump: Path) -> None:
    """The two failure classes must never look alike on the duty terminal:
    a usage error keeps the argparse-style wording, the integrity rejection
    carries the pg_restore -l wording — and neither bleeds into the other."""
    corrupt = _run_drill(["--restore-from", str(corrupt_dump)], CORRUPT_TEST_DB)
    usage = _run_drill(["--bogus-flag"], CORRUPT_TEST_DB)

    # Integrity rejection: dedicated wording, no usage wording.
    assert corrupt.returncode != 0
    assert INTEGRITY_FAIL_WORDING in corrupt.stderr
    assert USAGE_FAIL_WORDING not in corrupt.stderr

    # Usage error: argparse-style wording, never the integrity wording.
    assert usage.returncode != 0
    assert USAGE_FAIL_WORDING in usage.stderr
    assert INTEGRITY_FAIL_WORDING not in usage.stderr
