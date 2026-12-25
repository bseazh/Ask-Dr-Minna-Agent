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

PG environment resolution (DRILL_PG_BIN / DRILL_PG_USER / DRILL_SRC_DB /
DRILL_PGPASSWORD env overrides first, then the verified local facts, then —
for CI runners without the local layout — the job's own MINNA_DATABASE_URL
parsed with pg_dump located on PATH; skip when nothing resolvable):
see :func:`_resolve_pg`.
"""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path
from urllib.parse import urlparse

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
DRILL = REPO_ROOT / "minna-core" / "scripts" / "pg_backup_restore_drill.sh"

# Local environment facts (verified 2026-12-25, see task-3C report):
# PostgreSQL 14.20 (Homebrew postgresql@14), superuser Apple, server on
# 127.0.0.1:5432. The script's built-in defaults (postgresql@16 / postgres)
# do not match this machine, so every run pins them via env.
LOCAL_PG_BIN = "/opt/homebrew/opt/postgresql@14/bin"
LOCAL_PG_HOST = "127.0.0.1"
LOCAL_PG_PORT = "5432"
LOCAL_PG_USER = "Apple"
LOCAL_SRC_DB = "minna_e2e"  # read-only access only (SHOW server_version / pg_tables / count(*))
CORRUPT_TEST_DB = "minna_drill_corrupt_test"  # drill scratch DB, dropped by the script

INTEGRITY_FAIL_WORDING = "dump integrity check failed (pg_restore -l)"
USAGE_FAIL_WORDING = "Unknown argument"


def _resolve_pg(*, local_pg_bin: str = LOCAL_PG_BIN) -> dict[str, str]:
    """Resolve the drill's PG environment, most specific source wins.

    1. Explicit ``DRILL_PG_BIN`` (and friends) — must really contain pg_dump,
       otherwise ignored (a wrong override must not silently win).
    2. The verified local facts (Homebrew postgresql@14, superuser Apple).
    3. CI-style machines without the local layout: parse the job's
       ``MINNA_DATABASE_URL`` (the reachable service DB) and locate pg_dump
       on PATH.
    4. Nothing resolvable → ``pytest.skip`` (coverage needs real binaries).
    """
    override_bin = os.environ.get("DRILL_PG_BIN", "")
    if override_bin and os.path.isfile(os.path.join(override_bin, "pg_dump")):
        return {
            "PG_BIN": override_bin,
            "PG_HOST": os.environ.get("DRILL_PG_HOST", "127.0.0.1"),
            "PG_PORT": os.environ.get("DRILL_PG_PORT", "5432"),
            "PG_USER": os.environ.get("DRILL_PG_USER", "postgres"),
            "SRC_DB": os.environ.get("DRILL_SRC_DB", "postgres"),
            "PGPASSWORD": os.environ.get("DRILL_PGPASSWORD", ""),
        }
    if os.path.isfile(os.path.join(local_pg_bin, "pg_dump")):
        return {
            "PG_BIN": LOCAL_PG_BIN,
            "PG_HOST": LOCAL_PG_HOST,
            "PG_PORT": LOCAL_PG_PORT,
            "PG_USER": LOCAL_PG_USER,
            "SRC_DB": LOCAL_SRC_DB,
            "PGPASSWORD": "",
        }
    # CI-style: no Homebrew layout. The job env carries a reachable URL for
    # the same server the drill will talk to; pg_dump comes from PATH
    # (postgresql-client on GitHub runners).
    url = os.environ.get("MINNA_DATABASE_URL", "")
    found = shutil.which("pg_dump")
    if url and found:
        parsed = urlparse(url)
        return {
            "PG_BIN": os.path.dirname(found),
            "PG_HOST": parsed.hostname or "127.0.0.1",
            "PG_PORT": str(parsed.port or 5432),
            "PG_USER": parsed.username or "postgres",
            "SRC_DB": (parsed.path or "/").lstrip("/") or "postgres",
            "PGPASSWORD": parsed.password or "",
        }
    pytest.skip("pg_dump not resolvable (no DRILL_PG_BIN, no local default, not on PATH)")


_PG = _resolve_pg()
PG_BIN = _PG["PG_BIN"]
PG_HOST = _PG["PG_HOST"]
PG_PORT = _PG["PG_PORT"]
PG_USER = _PG["PG_USER"]
SRC_DB = _PG["SRC_DB"]
PSQL = f"{PG_BIN}/psql"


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
    if _PG.get("PGPASSWORD"):
        env["PGPASSWORD"] = _PG["PGPASSWORD"]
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
            f"{PG_BIN}/psql",
            "-h", PG_HOST,
            "-p", PG_PORT,
            "-U", PG_USER,
            "-d", "postgres",
            "-At",
            "-c", f"SELECT count(*) FROM pg_database WHERE datname='{db}'",
        ],
        env=_drill_env("postgres"),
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


def test_resolve_pg_prefers_valid_env_override(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """An explicit DRILL_PG_BIN that really contains pg_dump wins outright.

    The override dir is fabricated in tmp_path so the assertion is
    machine-independent (LOCAL_PG_BIN does not exist on CI runners)."""
    fake_bin = tmp_path / "fake-pg"
    fake_bin.mkdir()
    (fake_bin / "pg_dump").write_text("", encoding="utf-8")
    monkeypatch.setenv("DRILL_PG_BIN", str(fake_bin))
    monkeypatch.setenv("DRILL_PG_USER", "someone")
    resolved = _resolve_pg()
    assert resolved["PG_BIN"] == str(fake_bin)
    assert resolved["PG_USER"] == "someone"


def test_resolve_pg_falls_back_to_minna_database_url(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """CI simulation: no local Homebrew layout; the job's MINNA_DATABASE_URL
    carries the reachable service DB and pg_dump is on PATH."""
    monkeypatch.setattr(shutil, "which", lambda _: str(tmp_path / "pg_dump"))
    monkeypatch.setenv(
        "MINNA_DATABASE_URL",
        "postgresql+psycopg://postgres:pw@10.0.0.5:6543/ci_minna_test",
    )
    monkeypatch.delenv("DRILL_PG_BIN", raising=False)
    resolved = _resolve_pg(local_pg_bin=str(tmp_path / "no-homebrew-layout"))
    assert resolved["PG_BIN"] == str(tmp_path)
    assert resolved["PG_USER"] == "postgres"
    assert resolved["SRC_DB"] == "ci_minna_test"
    assert resolved["PGPASSWORD"] == "pw"
    assert resolved["PG_PORT"] == "6543"


def test_resolve_pg_skips_when_nothing_resolvable(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """No override, no local layout, no MINNA_DATABASE_URL, no pg_dump on
    PATH → skip (coverage requires real binaries)."""
    monkeypatch.setattr(shutil, "which", lambda _: None)
    monkeypatch.delenv("DRILL_PG_BIN", raising=False)
    monkeypatch.delenv("MINNA_DATABASE_URL", raising=False)
    with pytest.raises(pytest.skip.Exception):
        _resolve_pg(local_pg_bin=str(tmp_path / "no-homebrew-layout"))
