"""Phase 1 trusted-gateway tests (Spec D-5 / D-8 / FC-16, plan 1.4).

Covers: root key + identity header injection, internal-token gate (401/503),
path and URI allowlist enforcement (including traversal attempts), find
threshold / top-k, preset prefix pass-through, CJK raw-body forwarding, and
the repository-wide "zero direct connect" static scan — after this phase only
``minna/ov_gateway/config.py`` and ``client.py`` may know the self-hosted
OpenViking address, key names and root-key header.
"""
from __future__ import annotations

import json
import pathlib
import subprocess

import httpx
import pytest

REPO_ROOT = pathlib.Path(__file__).resolve().parents[3]

# The only modules allowed to hold the OpenViking base/key env names and the
# root-key header name: config.py owns the address/env names, client.py owns
# the outbound header table (it injects the root key on the gateway's behalf).
CONFIG_ALLOWLIST = (
    "minna-core/minna/ov_gateway/config.py",
    "minna-core/minna/ov_gateway/client.py",
)

SCAN_ROOTS = ("minna-core/minna/", "minna-core/scripts/", "cv-engine/scripts/")
SCAN_MARKERS = (
    "127.0.0.1:1933",
    "OPENVIKING_SELFHOST_API_BASE",
    "OPENVIKING_SELFHOST_BASE",
    "OPENVIKING_ROOT_API_KEY",
    "X-API-Key",
)

INTERNAL_TOKEN = "test-internal-token"


def _headers() -> dict[str, str]:
    return {"X-Internal-Token": INTERNAL_TOKEN}


# ---------------------------------------------------------------------------
# auth gate
# ---------------------------------------------------------------------------


@pytest.fixture()
def gateway_client(fake_ov_gateway):
    """httpx client aimed at the fake gateway (real HTTP, real token gate)."""
    return httpx.Client(base_url=fake_ov_gateway, timeout=10.0, trust_env=False)


def test_gateway_route_requires_token(gateway_client):
    res = gateway_client.post(
        "/api/v1/internal/ov/knowledge/search", json={"query": "孩子发脾气"}
    )
    assert res.status_code == 401
    assert res.json()["detail"]["code"] == "INTERNAL_AUTH_INVALID"


def test_gateway_route_disabled_without_token_env(monkeypatch, fake_ov_gateway):
    monkeypatch.delenv("MINNA_CORE_INTERNAL_TOKEN", raising=False)
    res = httpx.post(
        f"{fake_ov_gateway}/api/v1/internal/ov/knowledge/search",
        json={"query": "孩子发脾气"},
        timeout=10.0,
        trust_env=False,
    )
    assert res.status_code == 503
    assert res.json()["detail"]["code"] == "INTERNAL_AUTH_DISABLED"


def test_gateway_rejects_wrong_token(fake_ov_gateway):
    res = httpx.post(
        f"{fake_ov_gateway}/api/v1/internal/ov/knowledge/search",
        json={"query": "q"},
        headers={"X-Internal-Token": "wrong"},
        timeout=10.0,
        trust_env=False,
    )
    assert res.status_code == 401


# ---------------------------------------------------------------------------
# trusted upstream injection
# ---------------------------------------------------------------------------


def test_gateway_injects_root_key_and_identity(fake_ov_gateway, fake_ov_seen):
    res = httpx.post(
        f"{fake_ov_gateway}/api/v1/internal/ov/knowledge/search",
        json={"query": "孩子发脾气怎么办"},
        headers=_headers(),
        timeout=10.0,
        trust_env=False,
    )
    assert res.status_code == 200
    assert res.json()["status"] == "ok"
    searches = [s for s in fake_ov_seen["all"] if s["path"] == "/api/v1/search/search"]
    assert searches, "gateway must dial the OpenViking upstream exactly once"
    call = searches[-1]
    assert call["api_key"] == "test-root-key"
    assert call["account"] == "dr-minna"
    assert call["user"] == "svc-minna"
    assert call["role"] == "user"


def test_gateway_forwards_cjk_body_verbatim(fake_ov_gateway, fake_ov_seen):
    query = "孩子不肯写作业，先连心再教路"
    res = httpx.post(
        f"{fake_ov_gateway}/api/v1/internal/ov/knowledge/search",
        json={"query": query},
        headers=_headers(),
        timeout=10.0,
        trust_env=False,
    )
    assert res.status_code == 200
    body = [s for s in fake_ov_seen["all"] if s["path"] == "/api/v1/search/search"][-1]["body"]
    assert query.encode("utf-8") in body, "CJK must reach OpenViking unescaped"
    assert b"\\u" not in body


# ---------------------------------------------------------------------------
# URI allowlist
# ---------------------------------------------------------------------------


def test_preset_book_prefix_allowed(fake_ov_gateway):
    res = httpx.post(
        f"{fake_ov_gateway}/api/v1/internal/ov/knowledge/find",
        json={"query": "冷静暂停", "target_uri": "viking://resources/parenting-books/iy-ignore/"},
        headers=_headers(),
        timeout=10.0,
        trust_env=False,
    )
    assert res.status_code == 200


def test_uri_out_of_scope_rejected(fake_ov_gateway):
    for uri in (
        "viking://user/other-parent/sessions/x",
        "viking://shared/anything",
        "viking://agent/tools",
        "file:///etc/passwd",
    ):
        res = httpx.post(
            f"{fake_ov_gateway}/api/v1/internal/ov/knowledge/find",
            json={"query": "q", "target_uri": uri},
            headers=_headers(),
            timeout=10.0,
            trust_env=False,
        )
        assert res.status_code == 400, uri
        assert res.json()["code"] == "OV_URI_FORBIDDEN"


def test_uri_traversal_variants_rejected(fake_ov_gateway):
    """A prefix match is not enough: `..` (raw and percent-encoded), empty
    segments, encoded separators and backslashes must not pass, because the
    WebDAV delete path is built by raw concatenation of the URI body."""
    for uri in (
        "viking://resources/../../x",
        "viking://resources/parenting-books/../iy-ignore/",
        "viking://resources/%2e%2e/x",
        "viking://resources/%2E%2E/x",
        "viking://resources/a/..%5cb",
        "viking://resources/a%2fb",
        "viking://resources/a\\b",
        "viking://resources/%5c",
        "viking://resources//double-slash",
        "viking://user/%2e%2e/sessions/x",
        "viking://user/parent/../other/sessions/x",
    ):
        res = httpx.post(
            f"{fake_ov_gateway}/api/v1/internal/ov/knowledge/find",
            json={"query": "q", "target_uri": uri},
            headers=_headers(),
            timeout=10.0,
            trust_env=False,
        )
        assert res.status_code == 400, uri
        assert res.json()["code"] == "OV_URI_FORBIDDEN", uri
    # The namespace root itself (trailing slash, no segments) stays legal.
    res = httpx.post(
        f"{fake_ov_gateway}/api/v1/internal/ov/knowledge/find",
        json={"query": "q", "target_uri": "viking://resources/"},
        headers=_headers(),
        timeout=10.0,
        trust_env=False,
    )
    assert res.status_code == 200


def test_task_id_out_of_scope_rejected(fake_ov_gateway):
    """/tasks/{task_id} interpolates the id into the upstream URL, so path
    syntax must be a 400, never a dial. (Raw ``.``/``..`` and encoded slashes
    never reach the route — httpx strips dot segments client-side and the
    decoded slash misses the route — so those shapes are asserted against the
    module-level guard instead.)"""
    for task_id in ("%2e%2e", "task%20id", "id with space"):
        res = httpx.get(
            f"{fake_ov_gateway}/api/v1/internal/ov/tasks/{task_id}",
            headers=_headers(),
            timeout=10.0,
            trust_env=False,
        )
        assert res.status_code == 400, task_id
        assert res.json()["code"] == "OV_URI_FORBIDDEN", task_id
    from minna.ov_gateway import identity, knowledge

    for bad in (".", "..", "a/b", "..%2Fx", "a\\b", ""):
        with pytest.raises(identity.GatewayIdentityError):
            knowledge.task_status(bad)
    assert knowledge.task_status("task_wave8")  # well-formed ids still dial


def test_path_out_of_scope_not_routed(fake_ov_gateway):
    """Unknown gateway paths stay unknown: no passthrough proxy to OpenViking."""
    res = httpx.get(
        f"{fake_ov_gateway}/api/v1/internal/ov/fs/ls",
        params={"uri": "viking://resources/parenting-books/"},
        headers=_headers(),
        timeout=10.0,
        trust_env=False,
    )
    assert res.status_code == 404


# ---------------------------------------------------------------------------
# find threshold / top-k (plan 1.3)
# ---------------------------------------------------------------------------


def test_find_threshold_and_top_k(fake_ov_gateway, fake_ov_seen):
    from minna.ov_gateway import config

    res = httpx.post(
        f"{fake_ov_gateway}/api/v1/internal/ov/knowledge/find",
        json={"query": "孩子发脾气"},
        headers=_headers(),
        timeout=10.0,
        trust_env=False,
    )
    assert res.status_code == 200
    sources = res.json()["result"]["sources"]
    # upstream offers 3 candidates at 0.78/0.55/0.31: 0.31 dies at the
    # threshold, the rest are capped by top-k.
    assert [s["score"] for s in sources] == sorted(
        [s["score"] for s in sources], reverse=True
    )
    assert all(s["score"] >= config.DEFAULT_FIND_THRESHOLD for s in sources)
    assert len(sources) <= config.DEFAULT_FIND_TOP_K

    call = [s for s in fake_ov_seen["all"] if s["path"] == "/api/v1/search/find"][-1]
    sent = json.loads(call["body"])
    assert sent["limit"] > config.DEFAULT_FIND_TOP_K, "upstream is asked for extra candidates"


def test_find_config_knobs_from_env(monkeypatch, fake_ov_gateway):
    monkeypatch.setenv("MINNA_OV_FIND_THRESHOLD", "0.9")
    monkeypatch.setenv("MINNA_OV_FIND_TOP_K", "1")
    res = httpx.post(
        f"{fake_ov_gateway}/api/v1/internal/ov/knowledge/find",
        json={"query": "q"},
        headers=_headers(),
        timeout=10.0,
        trust_env=False,
    )
    assert res.status_code == 200
    sources = res.json()["result"]["sources"]
    assert sources == [] or sources[0]["score"] >= 0.9


def test_find_threshold_default_calibrated():
    """0.45 against the measured scale: real queries score 0.73-0.79 (probe)."""
    from minna.ov_gateway import config

    assert config.DEFAULT_FIND_THRESHOLD == 0.45
    assert config.DEFAULT_FIND_TOP_K == 3


# ---------------------------------------------------------------------------
# shelf / worker legs
# ---------------------------------------------------------------------------


def test_shelf_route_lists_library(fake_ov_gateway, fake_ov_seen):
    res = httpx.get(
        f"{fake_ov_gateway}/api/v1/internal/ov/knowledge/shelf",
        params={"uri": "viking://resources/parenting-books/"},
        headers=_headers(),
        timeout=10.0,
        trust_env=False,
    )
    assert res.status_code == 200
    entries = res.json()["result"]["entries"]
    assert entries and entries[0]["isDir"] is True
    call = [s for s in fake_ov_seen["all"] if s["path"].startswith("/api/v1/fs/ls")][-1]
    assert call["api_key"] == "test-root-key"


def test_worker_ingest_leg_goes_through_gateway(fake_ov_gateway, fake_ov_seen):
    """Two-step upload + poll with the service identity, worker-side."""
    from minna.worker import ov_ingest

    outcome = ov_ingest.upload_resource(
        filename="wave8-doc.md",
        content="先连心，再教路。".encode("utf-8"),
        version_id="ver-gateway",
    )
    assert outcome["mode"] == "selfhosted"
    assert outcome["degraded"] is False
    assert outcome["uri"] == "viking://resources/uploads/wave8-doc.md"
    uploads = [s for s in fake_ov_seen["all"] if s["path"].startswith("/api/v1/resources/temp_upload")]
    assert uploads, "two-step ingest must reach the upstream"
    # Only the gateway injects the root key; a key-less Authorization-free
    # upload would mean the worker dialled OpenViking directly.
    assert uploads[-1]["api_key"] == "test-root-key"
    assert uploads[-1]["authorization"] is None
    assert uploads[-1]["account"] == "dr-minna"
    creates = [s for s in fake_ov_seen["all"] if s["path"].startswith("/api/v1/resources")]
    assert any(s["path"].startswith("/api/v1/resources") and s["method"] == "POST" for s in creates)


def test_gateway_commit_forwards_parent_target_no_unknown_field(fake_ov_gateway, fake_ov_seen):
    """OV 0.5.6 ``AddResourceRequest`` sets ``extra="forbid"``.

    The two-step commit must translate the caller's ``target_uri`` into the
    upstream ``parent`` field and request parent creation. Forwarding a
    ``uri`` key would make every real ingest a 422 validation error — the
    fake upstream used elsewhere cannot catch this, only the real instance
    (plan 1.8 drill) and this body assertion can.
    """
    res = httpx.post(
        f"{fake_ov_gateway}/api/v1/internal/ov/resources",
        json={"temp_file_id": "tmp_wave8",
              "target_uri": "viking://resources/parenting-books/iy-ignore/"},
        headers=_headers(),
        timeout=10.0,
        trust_env=False,
    )
    assert res.status_code == 200
    assert res.json()["result"]["task_id"] == "task_wave8"
    commits = [s for s in fake_ov_seen["all"] if s["path"] == "/api/v1/resources"]
    forwarded = json.loads(commits[-1]["body"])
    assert forwarded["parent"] == "viking://resources/parenting-books/iy-ignore"
    assert forwarded["create_parent"] is True
    assert "uri" not in forwarded, "OV 0.5.6 rejects unknown fields (extra=forbid)"


def test_worker_delete_leg_goes_through_gateway(fake_ov_gateway, fake_ov_seen):
    from minna.worker import ov_ingest

    outcome = ov_ingest.remove_resource(
        uri="viking://resources/uploads/wave8-doc.md", version_id="ver-del"
    )
    assert outcome["mode"] == "selfhosted"
    assert outcome["deleted"] is True
    assert fake_ov_seen["webdav"], "gateway must try the WebDAV plane first"


def test_session_delete_treats_upstream_404_as_already_gone(monkeypatch):
    """A withdrawal purge retries deferred jobs, so a 404 whose error body
    names NOT_FOUND for a session that no longer exists (never created, or a
    lost reply after a real delete) must settle the job. A route-level 404
    with no error code is an unknown failure, NOT proof the session is gone —
    it stays retryable, or the purge would silently give up on a wedged
    upstream."""
    from minna.ov_gateway import client, session_manager

    def upstream_not_found(*args, **kwargs):
        raise client.OVUpstreamError("DELETE /api/v1/sessions/x -> 404",
                                     status=404, reason="upstream_404",
                                     upstream_code="NOT_FOUND")

    monkeypatch.setattr(session_manager.client, "request", upstream_not_found)
    result = session_manager.delete_session("ses_gone", "usr_parent")
    assert result == {"deleted": True, "already_gone": True, "session_id": "ses_gone"}

    def upstream_bare_404(*args, **kwargs):
        raise client.OVUpstreamError("DELETE /api/v1/sessions/x -> 404",
                                     status=404, reason="upstream_404")

    monkeypatch.setattr(session_manager.client, "request", upstream_bare_404)
    with pytest.raises(client.OVUpstreamError):
        session_manager.delete_session("ses_gone", "usr_parent")

    def upstream_500(*args, **kwargs):
        raise client.OVUpstreamError("DELETE /api/v1/sessions/x -> 500",
                                     status=500, reason="upstream_500")

    monkeypatch.setattr(session_manager.client, "request", upstream_500)
    with pytest.raises(client.OVUpstreamError):
        session_manager.delete_session("ses_gone", "usr_parent")


# ---------------------------------------------------------------------------
# zero direct connect (static scan)
# ---------------------------------------------------------------------------


def test_ov_gateway_zero_direct_connect():
    """No runtime module may know the OpenViking address, key env names or the
    root-key header name.

    Only ``minna/ov_gateway/config.py`` (address/env names) and
    ``minna/ov_gateway/client.py`` (root-key header injection) hold them;
    everything else goes through the gateway (Spec D-5 anti-corruption
    boundary). Untracked files are scanned too, so a new module cannot dodge
    the scan by simply not being ``git add``-ed yet.
    """
    tracked = subprocess.run(
        ["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z"],
        cwd=REPO_ROOT, capture_output=True, check=True,
    ).stdout.split(b"\0")
    offenders: list[str] = []
    scanned = 0
    for raw in tracked:
        rel = raw.decode("utf-8", "replace")
        if not rel or not rel.startswith(SCAN_ROOTS):
            continue
        if not rel.endswith(".py"):
            continue
        scanned += 1
        if rel in CONFIG_ALLOWLIST:
            continue
        text = (REPO_ROOT / rel).read_text(encoding="utf-8", errors="replace")
        for marker in SCAN_MARKERS:
            if marker in text:
                offenders.append(f"{rel}: {marker}")
    assert scanned > 50, f"scan lost coverage: {scanned} files"
    assert offenders == [], (
        "direct OpenViking references outside the gateway config: "
        + ", ".join(offenders)
    )
