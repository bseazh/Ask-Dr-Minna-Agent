"""REST contract: frontend engine client ↔ engine router, plus the OpenAPI
snapshot freshness gate. Static scan + one local FastAPI export — no cloud."""
from __future__ import annotations

import json
import re
import subprocess
import sys

from conftest import REPO_ROOT, read

# Frontend engine calls (cv-engine/frontend/src/services/api.ts)
FRONTEND_CALLS = {
    ("POST", "/api/v1/sessions"),
    ("DELETE", "/api/v1/sessions/{id}"),
    ("POST", "/api/v1/sessions/{id}/message"),
    ("GET", "/api/v1/characters"),
}


def test_frontend_calls_are_registered_engine_routes(repo_root):
    router = read(repo_root, "cv-engine/server/internal/api/router.go")
    registered = set(re.findall(r'HandleFunc\("([A-Z]+) ([^"]+)"', router))
    registered = {(m, p) for m, p in registered}
    missing = FRONTEND_CALLS - registered
    assert not missing, f"frontend calls routes the engine no longer registers: {sorted(missing)}"


def test_openapi_snapshot_matches_the_business_api(repo_root):
    """export_openapi.py --check IS the freshness gate: it diffs the committed
    docs/api/openapi.json against the live minna.api.app and exits non-zero
    on drift (read-only: without --check it REWRITES the snapshot)."""
    result = subprocess.run(
        [sys.executable, "scripts/export_openapi.py", "--check"],
        capture_output=True,
        text=True,
        cwd=repo_root / "minna-core",
        env={
            "PYTHONPATH": str(repo_root / "minna-core"),
            "MINNA_ENV": "development",
        },
        timeout=120,
    )
    assert result.returncode == 0, (
        f"OpenAPI snapshot drifted from minna.api.app:\n{result.stdout[-400:]}{result.stderr[-400:]}"
    )
    assert "OK" in result.stdout, f"unexpected verifier output: {result.stdout[:200]}"
