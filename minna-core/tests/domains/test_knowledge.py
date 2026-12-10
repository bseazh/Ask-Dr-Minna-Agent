"""Domain 3 standalone tests: Knowledge upload, license check, reviewer!=uploader, whitelist.

Wave 1 adds: multipart ingest pipeline (storage + transcribe + OV fallback),
internal published-only search, queue idempotency and the postgres-mode
lifecycle (upload -> PG rows -> whitelist -> unpublish -> whitelist gone).
"""
from __future__ import annotations

import uuid

import pytest
from sqlalchemy import delete

from minna.db.models import AuditLog, JobQueue, KnowledgeAsset, KnowledgeReview, KnowledgeVersion, User
from minna.db.session import get_session_factory, ping_database
from minna.shared.contracts import hash_text
from minna.shared.store import default_store, new_id
from minna.worker import queue as job_queue
from minna.worker import transcribe as transcriber
from tests.conftest import login_and_consent

GUIDE_TEXT = (
    "Morning routine guide. When the child refuses to wake up, use a visual schedule "
    "and give one instruction at a time. Praise the first finished step immediately."
)


def _isolate_storage(monkeypatch, tmp_path) -> None:
    """Point the cached storage adapter at a temp dir for this test only."""
    monkeypatch.setenv("MINNA_STORAGE_LOCAL_DIR", str(tmp_path / "storage"))
    monkeypatch.setattr("minna.db.adapters._storage", None)


def _block_openviking(monkeypatch) -> None:
    """Remove provider credentials so the ingest legs take the deterministic local path."""
    for key in (
        "OPENVIKING_CLOUD_API_BASE",
        "OPENVIKING_CLOUD_SPACE_API_KEY",
        "OPENVIKING_SELFHOST_BASE",
        "OPENVIKING_SELFHOST_KEY",
        "DASHSCOPE_API_KEY",
        "DASHSCOPE_BASE_URL",
        "TRANSCRIBE_BACKEND",
        "KB_FALLBACK_MODE",
    ):
        monkeypatch.delenv(key, raising=False)


def _upload_multipart(client, headers, *, title, license_source="Dr Minna Official Teaching Pack 2026", filename="guide.txt", content=GUIDE_TEXT.encode("utf-8"), asset_type="text"):
    return client.post(
        "/api/v1/admin/knowledge/upload",
        files={"file": (filename, content, "text/plain")},
        data={"title": title, "asset_type": asset_type, "license_source": license_source},
        headers=headers,
    )




def test_knowledge_review_separation_and_whitelist_lifecycle(client):
    _, uploader_h = login_and_consent(client, phone="+8613800000001", role="uploader")
    _, reviewer_h = login_and_consent(client, phone="+8613800000002", role="reviewer")

    # Missing license must be rejected.
    bad = client.post(
        "/api/v1/admin/knowledge/upload",
        json={
            "title": "Unlicensed doc",
            "asset_type": "pdf",
            "license_source": "   ",
            "ov_resource_uri": "viking://user/default/resources/unlicensed.md",
        },
        headers=uploader_h,
    )
    assert bad.status_code == 400

    up = client.post(
        "/api/v1/admin/knowledge/upload",
        json={
            "title": "Dr Minna Morning Routine Guide",
            "asset_type": "pdf",
            "license_source": "Dr Minna Official Teaching Pack 2026",
            "ov_resource_uri": "viking://user/default/resources/morning_guide.md",
        },
        headers=uploader_h,
    )
    assert up.status_code == 200
    ver_id = up.json()["version_id"]
    assert up.json()["in_brain_whitelist"] is False

    # Uploader cannot approve own upload (even if role were ops).
    _, ops_h = login_and_consent(client, phone="+8613800000003", role="ops")
    self_up = client.post(
        "/api/v1/admin/knowledge/upload",
        json={
            "title": "Self test",
            "asset_type": "pdf",
            "license_source": "Official",
            "ov_resource_uri": "viking://user/default/resources/self.md",
        },
        headers=ops_h,
    )
    self_rev = client.post(
        f"/api/v1/admin/knowledge/versions/{self_up.json()['version_id']}/review",
        json={"decision": "approved"},
        headers=ops_h,
    )
    assert self_rev.status_code == 403
    assert self_rev.json()["detail"]["code"] == "SELF_APPROVAL_FORBIDDEN"

    # Independent reviewer approves -> enters brain whitelist.
    rev = client.post(
        f"/api/v1/admin/knowledge/versions/{ver_id}/review",
        json={"decision": "approved", "comment": "Verified"},
        headers=reviewer_h,
    )
    assert rev.status_code == 200
    assert rev.json()["in_brain_whitelist"] is True
    wl = client.get("/api/v1/internal/knowledge/whitelist").json()["published_uris"]
    assert "viking://user/default/resources/morning_guide.md" in wl

    # Unpublish removes from whitelist immediately (<= 60s SLA).
    unpub = client.post(
        f"/api/v1/admin/knowledge/versions/{ver_id}/review",
        json={"decision": "unpublished"},
        headers=reviewer_h,
    )
    assert unpub.status_code == 200
    assert unpub.json()["in_brain_whitelist"] is False


def test_takedown_exits_brain_whitelist_within_60s_sla(client):
    """红线4: publish -> takedown -> whitelist exit must fit the 60s SLA.

    The takedown path is synchronous (the review transaction rewrites the
    whitelist before responding), so the wall-clock bound is asserted directly
    instead of being inferred from a code comment."""
    import time

    _, uploader_h = login_and_consent(client, phone="+8613800000201", role="uploader")
    _, reviewer_h = login_and_consent(client, phone="+8613800000202", role="reviewer")

    up = client.post(
        "/api/v1/admin/knowledge/upload",
        json={
            "title": "SLA timing doc",
            "asset_type": "pdf",
            "license_source": "Dr Minna Official Teaching Pack 2026",
            "ov_resource_uri": "viking://user/default/resources/sla_timing.md",
        },
        headers=uploader_h,
    )
    assert up.status_code == 200
    ver_id = up.json()["version_id"]
    assert (
        client.post(
            f"/api/v1/admin/knowledge/versions/{ver_id}/review",
            json={"decision": "approved"},
            headers=reviewer_h,
        ).status_code
        == 200
    )
    assert "viking://user/default/resources/sla_timing.md" in client.get(
        "/api/v1/internal/knowledge/whitelist"
    ).json()["published_uris"]

    started = time.monotonic()
    unpub = client.post(
        f"/api/v1/admin/knowledge/versions/{ver_id}/review",
        json={"decision": "unpublished"},
        headers=reviewer_h,
    )
    elapsed = time.monotonic() - started
    assert unpub.status_code == 200
    assert unpub.json()["in_brain_whitelist"] is False
    wl = client.get("/api/v1/internal/knowledge/whitelist").json()["published_uris"]
    assert "viking://user/default/resources/sla_timing.md" not in wl
    assert elapsed < 60


# ---------------------------------------------------------------------------
# Wave 1: multipart ingest pipeline (storage -> transcribe -> OV fallback)
# ---------------------------------------------------------------------------


def test_multipart_upload_pipeline_whitelist_and_search(client, monkeypatch, tmp_path):
    """T-03-03/T-03-04 memory path: file upload -> worker tick -> publish -> search -> unpublish."""
    _isolate_storage(monkeypatch, tmp_path)
    _block_openviking(monkeypatch)
    _, uploader_h = login_and_consent(client, phone="+8613800000011", role="uploader")
    _, reviewer_h = login_and_consent(client, phone="+8613800000012", role="reviewer")

    up = _upload_multipart(client, uploader_h, title="Morning Routine Guide")
    assert up.status_code == 200
    body = up.json()
    assert body["parse_status"] == "parsing"
    assert body["publish_status"] == "draft"
    assert body["queued"] is True
    assert body["storage"]["checksum_sha256"]
    assert body["in_brain_whitelist"] is False

    # Draft must never be reachable by brain, even before the worker ran.
    assert client.get("/api/v1/internal/knowledge/whitelist").json()["published_uris"] == []

    # License source is mandatory on the multipart transport too.
    bad = _upload_multipart(client, uploader_h, title="Unlicensed", license_source="   ")
    assert bad.status_code == 400
    assert bad.json()["detail"]["code"] == "LICENSE_REQUIRED"

    # A version that never finished parsing cannot be approved (no URI yet).
    early = client.post(
        f"/api/v1/admin/knowledge/versions/{body['version_id']}/review",
        json={"decision": "approved"},
        headers=reviewer_h,
    )
    assert early.status_code == 400
    assert early.json()["detail"]["code"] == "VERSION_NOT_READY"

    run = job_queue.process_pending_once("test-worker")
    assert run is not None and run["status"] == "done"
    result = run["result"]
    assert result["ov_mode"] == "local"  # no credentials -> local fallback, pipeline green
    assert result["ov_resource_uri"] == f"local://kb/{body['version_id']}"

    listing = client.get("/api/v1/admin/knowledge/versions", headers=uploader_h).json()
    assert listing["count"] == 1
    assert listing["versions"][0]["parse_status"] == "ready"
    assert listing["versions"][0]["publish_status"] == "pending_review"
    assert listing["versions"][0]["title"] == "Morning Routine Guide"

    preview = client.get(
        f"/api/v1/admin/knowledge/versions/{body['version_id']}/preview", headers=reviewer_h
    ).json()
    assert "visual schedule" in preview["extracted_preview"]
    assert preview["reviews"] == []

    # Ops who uploaded a version cannot approve it themselves (D-3, even as ops).
    _, ops_h = login_and_consent(client, phone="+8613800000013", role="ops")
    ops_up = _upload_multipart(client, ops_h, title="Ops Self Check")
    ops_run = job_queue.process_pending_once("test-worker")
    assert ops_run["status"] == "done"
    self_rev = client.post(
        f"/api/v1/admin/knowledge/versions/{ops_up.json()['version_id']}/review",
        json={"decision": "approved"},
        headers=ops_h,
    )
    assert self_rev.status_code == 403
    assert self_rev.json()["detail"]["code"] == "SELF_APPROVAL_FORBIDDEN"

    rev = client.post(
        f"/api/v1/admin/knowledge/versions/{body['version_id']}/review",
        json={"decision": "approved", "comment": "Verified"},
        headers=reviewer_h,
    )
    assert rev.status_code == 200
    assert rev.json()["in_brain_whitelist"] is True

    uris = client.get("/api/v1/internal/knowledge/whitelist").json()["published_uris"]
    assert result["ov_resource_uri"] in uris

    search = client.post(
        "/api/v1/internal/knowledge/search", json={"query": "visual schedule", "limit": 3}
    ).json()
    assert search["count"] == 1
    assert search["hits"][0]["version_id"] == body["version_id"]
    assert len(search["hits"][0]["snippet"]) <= 300
    assert "visual schedule" in search["hits"][0]["snippet"].lower()

    # Unpublish leaves the whitelist synchronously and queues the remote delete.
    unpub = client.post(
        f"/api/v1/admin/knowledge/versions/{body['version_id']}/review",
        json={"decision": "unpublished"},
        headers=reviewer_h,
    )
    assert unpub.status_code == 200
    assert unpub.json()["in_brain_whitelist"] is False
    assert unpub.json()["ov_delete_queued"] is True
    assert client.get("/api/v1/internal/knowledge/whitelist").json()["published_uris"] == []
    assert client.post(
        "/api/v1/internal/knowledge/search", json={"query": "visual schedule"}
    ).json()["hits"] == []

    history = client.get(
        f"/api/v1/admin/knowledge/versions/{body['version_id']}/preview", headers=reviewer_h
    ).json()["reviews"]
    assert [h["decision"] for h in history] == ["approved", "unpublished"]


def test_audio_transcribe_mock_then_dashscope_degrades(client, monkeypatch, tmp_path):
    """T-03-04: media assets go through the transcribe worker, degraded provider falls back."""
    _isolate_storage(monkeypatch, tmp_path)
    _block_openviking(monkeypatch)
    _, uploader_h = login_and_consent(client, phone="+8613800000021", role="uploader")
    _, reviewer_h = login_and_consent(client, phone="+8613800000022", role="reviewer")

    up = _upload_multipart(
        client,
        uploader_h,
        title="Calm Audio Story",
        filename="calm.mp3",
        content=b"\x00\x01fake-mp3-bytes",
        asset_type="audio",
    )
    assert up.status_code == 200
    assert up.json()["parse_status"] == "transcribing"

    run = job_queue.process_pending_once("test-worker")
    assert run["status"] == "done"
    assert run["result"]["transcribe_backend"] == "mock"
    assert run["result"]["transcribe_degraded"] is False
    ver_id = up.json()["version_id"]
    preview = client.get(f"/api/v1/admin/knowledge/versions/{ver_id}/preview", headers=reviewer_h).json()
    assert preview["parse_status"] == "ready"
    assert preview["publish_status"] == "pending_review"
    assert preview["extracted_preview"].startswith("# Calm Audio Story")

    # Spec 15: no key -> silent mock fallback (a missing key is not an incident).
    monkeypatch.setenv("TRANSCRIBE_BACKEND", "dashscope")
    monkeypatch.delenv("DASHSCOPE_API_KEY", raising=False)
    up2 = _upload_multipart(
        client, uploader_h, title="Second Audio", filename="second.mp3", content=b"\x09audio", asset_type="audio"
    )
    assert up2.status_code == 200
    run2 = job_queue.process_pending_once("test-worker")
    assert run2["status"] == "done"
    assert run2["result"]["transcribe_backend"] == "mock"
    assert run2["result"]["transcribe_degraded"] is False

    # dashscope selected but the provider leg fails -> degraded mock, pipeline finishes.
    monkeypatch.setenv("DASHSCOPE_API_KEY", "sk-unusable")

    def _explode(content, filename, title):
        raise RuntimeError("asr upstream 500")

    monkeypatch.setattr(transcriber, "_dashscope_pipeline", _explode)
    up3 = _upload_multipart(
        client, uploader_h, title="Third Audio", filename="third.mp3", content=b"\x0aaudio", asset_type="audio"
    )
    assert up3.status_code == 200
    run3 = job_queue.process_pending_once("test-worker")
    assert run3["status"] == "done"
    assert run3["result"]["transcribe_backend"] == "mock"
    assert run3["result"]["transcribe_degraded"] is True
    assert run3["result"]["degraded_reason"]


def test_ov_strict_mode_marks_version_failed(client, monkeypatch, tmp_path):
    """KB_FALLBACK_MODE=strict: no credentials means the version fails visibly."""
    _isolate_storage(monkeypatch, tmp_path)
    _block_openviking(monkeypatch)
    monkeypatch.setenv("KB_FALLBACK_MODE", "strict")
    _, uploader_h = login_and_consent(client, phone="+8613800000031", role="uploader")

    up = _upload_multipart(client, uploader_h, title="Strict Doc")
    ver_id = up.json()["version_id"]
    job_id = up.json()["job_id"]
    for _ in range(5):
        job_queue.process_pending_once("test-worker")
    job = job_queue.get_job(job_id)
    assert job["status"] == "failed"
    preview = client.get(f"/api/v1/admin/knowledge/versions/{ver_id}/preview", headers=uploader_h).json()
    assert preview["parse_status"] == "failed"
    assert preview["publish_status"] == "draft"


def test_queue_run_key_is_idempotent(client, monkeypatch, tmp_path):
    _isolate_storage(monkeypatch, tmp_path)
    _block_openviking(monkeypatch)
    _, uploader_h = login_and_consent(client, phone="+8613800000041", role="uploader")
    up = _upload_multipart(client, uploader_h, title="Idempotent Doc")
    job_id = up.json()["job_id"]
    replay = job_queue.enqueue(
        job_queue.JOB_INGEST, {"version_id": up.json()["version_id"]}, run_key=f"ingest:{up.json()['version_id']}"
    )
    assert replay == job_id
    assert job_queue.pending_count() == 1
    run = job_queue.process_pending_once("test-worker")
    assert run["status"] == "done"
    assert job_queue.pending_count() == 0
    # Re-running the pipeline on a ready version is a no-op skip.
    second = job_queue.process_pending_once("test-worker")
    assert second is None


def test_internal_search_blank_and_unknown_queries(client):
    _, uploader_h = login_and_consent(client, phone="+8613800000051", role="uploader")
    _, reviewer_h = login_and_consent(client, phone="+8613800000052", role="reviewer")
    up = client.post(
        "/api/v1/admin/knowledge/upload",
        json={
            "title": "Praise Script",
            "asset_type": "pdf",
            "license_source": "Official",
            "ov_resource_uri": "viking://user/default/resources/praise.md",
            "extracted_preview": "# Praise Script\n\n描述性表扬比评价性表扬更有效。",
        },
        headers=uploader_h,
    )
    ver_id = up.json()["version_id"]
    assert up.json()["parse_status"] == "ready"
    client.post(
        f"/api/v1/admin/knowledge/versions/{ver_id}/review", json={"decision": "approved"}, headers=reviewer_h
    )

    blank = client.post("/api/v1/internal/knowledge/search", json={"query": "   "}).json()
    assert blank["hits"] == []
    unknown = client.post("/api/v1/internal/knowledge/search", json={"query": "quantum nappies"}).json()
    assert unknown["hits"] == []
    cjk = client.post("/api/v1/internal/knowledge/search", json={"query": "描述性表扬"}).json()
    assert cjk["count"] == 1
    assert "描述性表扬" in cjk["hits"][0]["snippet"]
    # Unpublished versions must stay invisible to search.
    client.post(
        f"/api/v1/admin/knowledge/versions/{ver_id}/review", json={"decision": "unpublished"}, headers=reviewer_h
    )
    assert client.post("/api/v1/internal/knowledge/search", json={"query": "描述性表扬"}).json()["hits"] == []


# ---------------------------------------------------------------------------
# Postgres mode (MINNA_STORE_BACKEND=postgres): real persistence lifecycle
# ---------------------------------------------------------------------------


def _pg_skip_unless_available() -> None:
    if not ping_database():
        pytest.skip("postgres unavailable on 127.0.0.1:5432/minna_dev")


def _pg_create_user(role: str) -> tuple[str, str]:
    """Insert a user row directly; auth dependency reads users from PG in this mode."""
    user_id = new_id("usr")
    phone = f"+8613{uuid.uuid4().hex[:9]}"
    with get_session_factory()() as session:
        session.add(User(id=user_id, school_id="sz_pilot", phone_e164=phone, role=role, status="active"))
        session.commit()
    token = f"tok_{new_id('x')}"
    default_store.tokens[token] = user_id  # opaque token registry works in both modes
    return user_id, {"Authorization": f"Bearer {token}"}


def _pg_cleanup(
    user_ids: list[str],
    version_ids: list[str],
    asset_ids: list[str],
    job_ids: list[str],
    worker_ids: list[str],
) -> None:
    """Delete every row this test created, parents before children (FK order)."""
    version_fps = [hash_text(v) for v in version_ids]
    audit_actors = user_ids + worker_ids
    with get_session_factory()() as session:
        if job_ids:
            session.execute(delete(JobQueue).where(JobQueue.id.in_(job_ids)))
        session.execute(delete(KnowledgeReview).where(KnowledgeReview.version_id.in_(version_ids)))
        session.execute(delete(KnowledgeVersion).where(KnowledgeVersion.id.in_(version_ids)))
        session.execute(delete(KnowledgeAsset).where(KnowledgeAsset.id.in_(asset_ids)))
        if version_fps:
            session.execute(delete(AuditLog).where(AuditLog.target_id.in_(version_fps)))
        session.execute(delete(AuditLog).where(AuditLog.actor_id.in_(audit_actors)))
        session.execute(delete(User).where(User.id.in_(user_ids)))
        session.commit()


def test_pg_upload_whitelist_unpublish_lifecycle(client, monkeypatch, tmp_path):
    """PG acceptance: upload -> knowledge_versions row -> whitelist -> unpublish -> gone."""
    _pg_skip_unless_available()
    monkeypatch.setenv("MINNA_STORE_BACKEND", "postgres")
    _isolate_storage(monkeypatch, tmp_path)
    _block_openviking(monkeypatch)

    uploader_id, uploader_h = _pg_create_user("uploader")
    reviewer_id, reviewer_h = _pg_create_user("reviewer")
    user_ids = [uploader_id, reviewer_id]
    version_ids: list[str] = []
    asset_ids: list[str] = []
    job_ids: list[str] = []
    worker_ids = ["pg-worker"]
    try:
        up = _upload_multipart(client, uploader_h, title=f"PG Lifecycle Guide {uploader_id[-6:]}")
        assert up.status_code == 200, up.text
        body = up.json()
        ver_id = body["version_id"]
        version_ids.append(ver_id)
        asset_ids.append(body["asset_id"])
        job_ids.append(body["job_id"])

        # The version is really persisted in knowledge_versions.
        with get_session_factory()() as session:
            row = session.get(KnowledgeVersion, ver_id)
            assert row is not None
            assert row.publish_status == "draft"
            assert row.parse_status == "parsing"
            assert row.checksum_sha256 == body["storage"]["checksum_sha256"]
            assert row.storage_key == body["storage"]["key"]

        # Whitelist query goes to PG and must not include drafts.
        assert client.get("/api/v1/internal/knowledge/whitelist").json()["published_uris"] == []

        run = job_queue.process_pending_once("pg-worker")
        assert run is not None and run["status"] == "done"
        assert run["result"]["ov_mode"] == "local"
        with get_session_factory()() as session:
            row = session.get(KnowledgeVersion, ver_id)
            assert row.parse_status == "ready"
            assert row.publish_status == "pending_review"
            assert row.ov_resource_uri == f"local://kb/{ver_id}"

        # Independent reviewer approves -> PG whitelist picks it up immediately.
        rev = client.post(
            f"/api/v1/admin/knowledge/versions/{ver_id}/review",
            json={"decision": "approved"},
            headers=reviewer_h,
        )
        assert rev.status_code == 200, rev.text
        assert rev.json()["in_brain_whitelist"] is True
        assert f"local://kb/{ver_id}" in client.get("/api/v1/internal/knowledge/whitelist").json()["published_uris"]

        search = client.post(
            "/api/v1/internal/knowledge/search", json={"query": "visual schedule", "limit": 3}
        ).json()
        assert search["count"] == 1
        assert search["hits"][0]["version_id"] == ver_id

        # Unpublish is synchronous in PG: the whitelist drops the URI right away.
        unpub = client.post(
            f"/api/v1/admin/knowledge/versions/{ver_id}/review",
            json={"decision": "unpublished"},
            headers=reviewer_h,
        )
        assert unpub.status_code == 200
        assert unpub.json()["in_brain_whitelist"] is False
        job_ids.append(unpub.json()["ov_delete_job_id"])
        assert client.get("/api/v1/internal/knowledge/whitelist").json()["published_uris"] == []

        # Review history and my-versions listing both read from PG.
        history = client.get(f"/api/v1/admin/knowledge/versions/{ver_id}/preview", headers=reviewer_h).json()
        assert [h["decision"] for h in history["reviews"]] == ["approved", "unpublished"]
        mine = client.get("/api/v1/admin/knowledge/versions", headers=uploader_h).json()
        assert mine["count"] == 1 and mine["versions"][0]["publish_status"] == "unpublished"

        # Review rows live in knowledge_reviews (audit trail, D-3 separation kept).
        with get_session_factory()() as session:
            reviews = session.query(KnowledgeReview).filter(KnowledgeReview.version_id == ver_id).all()
            assert {r.decision for r in reviews} == {"approved", "unpublished"}
            assert all(r.reviewer_id == reviewer_id for r in reviews)
    finally:
        _pg_cleanup(user_ids, version_ids, asset_ids, job_ids, worker_ids)

    with get_session_factory()() as session:
        assert session.get(KnowledgeVersion, ver_id) is None
        assert session.get(User, uploader_id) is None


def test_admin_tick_endpoint_moves_pipeline(client, monkeypatch, tmp_path):
    """The backoffice tick endpoint runs one queue entry without a worker process."""
    _isolate_storage(monkeypatch, tmp_path)
    _block_openviking(monkeypatch)
    _, uploader_h = login_and_consent(client, phone="+8613800000061", role="uploader")
    _, reviewer_h = login_and_consent(client, phone="+8613800000062", role="reviewer")

    up = _upload_multipart(client, uploader_h, title="Tick Driven Guide")
    ver_id = up.json()["version_id"]

    # Not ready yet -> approval is blocked with an explicit code.
    early = client.post(
        f"/api/v1/admin/knowledge/versions/{ver_id}/review",
        json={"decision": "approved"},
        headers=reviewer_h,
    )
    assert early.status_code == 400
    assert early.json()["detail"]["code"] == "VERSION_NOT_READY"

    tick = client.post("/api/v1/admin/knowledge/jobs/tick", headers=uploader_h)
    assert tick.status_code == 200
    assert tick.json()["job"]["status"] == "done"
    assert tick.json()["pending"] == 0

    listing = client.get("/api/v1/admin/knowledge/versions", headers=uploader_h).json()
    assert listing["versions"][0]["parse_status"] == "ready"
    assert listing["versions"][0]["publish_status"] == "pending_review"

    # Reviewers see it in the pending queue and can publish it.
    queue = client.get("/api/v1/admin/knowledge/versions?scope=all&publish_status=pending_review", headers=reviewer_h).json()
    assert queue["count"] == 1
    rev = client.post(
        f"/api/v1/admin/knowledge/versions/{ver_id}/review",
        json={"decision": "approved"},
        headers=reviewer_h,
    )
    assert rev.status_code == 200
    assert rev.json()["in_brain_whitelist"] is True


# ---------------------------------------------------------------------------
# Spec 13 T1.1: inline ingest on /assets/upload + real preview extraction
# ---------------------------------------------------------------------------


def _make_docx(paragraphs: list[str]) -> bytes:
    """Build a minimal .docx (word/document.xml only) in memory."""
    import io
    import zipfile

    body = "".join(
        f"<w:p><w:r><w:t xml:space=\"preserve\">{p}</w:t></w:r></w:p>" for p in paragraphs
    )
    document = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f"<w:body>{body}</w:body></w:document>"
    )
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("word/document.xml", document)
    return buffer.getvalue()


def test_build_preview_docx_extracts_real_text():
    """Spec 13 T1.1 #3: .docx previews carry real paragraph text, zero deps."""
    from minna.worker import ov_ingest

    version = {"asset_type": "docx", "source_filename": "guide.docx", "title": "Docx Guide", "id": "ver_docx"}
    preview = ov_ingest._build_preview(
        version, _make_docx(["先连心，再教路。", "描述性表扬比评价性表扬更有效。"])
    )
    assert preview["backend"] == "docx"
    assert preview["degraded"] is False
    assert "描述性表扬比评价性表扬更有效" in preview["markdown"]
    assert "provider-side parse pending" not in preview["markdown"]


def test_build_preview_pdf_without_text_layer_notes_openviking():
    """PDFs with no extractable text layer say so explicitly (OpenViking owns it)."""
    from minna.worker import ov_ingest

    version = {"asset_type": "pdf", "source_filename": "scan.pdf", "title": "Scanned PDF", "id": "ver_pdf"}
    preview = ov_ingest._build_preview(version, b"%PDF-1.4 not-a-real-pdf-body")
    assert preview["backend"] == "pdf_deferred"
    assert "OpenViking" in preview["markdown"]
    assert "provider-side parse pending" not in preview["markdown"]


def test_assets_upload_inline_ingest_real_viking_uri(client, monkeypatch, tmp_path, fake_selfhost_ov):
    """Spec 13 T1.1 #4: the upload response already carries ready + the real viking:// URI."""
    _isolate_storage(monkeypatch, tmp_path)
    _, uploader_h = login_and_consent(client, phone="+8613800000071", role="uploader")
    _, reviewer_h = login_and_consent(client, phone="+8613800000072", role="reviewer")

    up = client.post(
        "/api/v1/admin/knowledge/assets/upload",
        files={"file": ("wave8_guide.txt", GUIDE_TEXT.encode("utf-8"), "text/plain")},
        data={"title": "Wave8 Inline Doc", "license_source": "Dr Minna Official Teaching Pack 2026"},
        headers=uploader_h,
    )
    assert up.status_code == 200, up.text
    body = up.json()
    assert body["inline_ingest"] == "done"
    assert body["parse_status"] == "ready"
    assert body["publish_status"] == "pending_review"
    assert body["ov_mode"] == "selfhosted"
    assert body["ov_degraded"] is False
    assert body["ov_resource_uri"].startswith("viking://")
    assert body["ov_resource_uri"] != f"local://kb/{body['version_id']}"

    # Red line 4 unchanged: an ops who uploads can never approve their own upload.
    _, ops_h = login_and_consent(client, phone="+8613800000075", role="ops")
    ops_up = client.post(
        "/api/v1/admin/knowledge/assets/upload",
        files={"file": ("ops_self.txt", GUIDE_TEXT.encode("utf-8"), "text/plain")},
        data={"title": "Ops Self Check", "license_source": "Dr Minna Official Teaching Pack 2026"},
        headers=ops_h,
    )
    assert ops_up.status_code == 200
    self_rev = client.post(
        f"/api/v1/admin/knowledge/versions/{ops_up.json()['version_id']}/review",
        json={"decision": "approved"},
        headers=ops_h,
    )
    assert self_rev.status_code == 403
    assert self_rev.json()["detail"]["code"] == "SELF_APPROVAL_FORBIDDEN"

    # Independent approval -> whitelist + published search pick the doc up at once.
    rev = client.post(
        f"/api/v1/admin/knowledge/versions/{body['version_id']}/review",
        json={"decision": "approved"},
        headers=reviewer_h,
    )
    assert rev.status_code == 200
    assert rev.json()["in_brain_whitelist"] is True
    assert body["ov_resource_uri"] in client.get(
        "/api/v1/internal/knowledge/whitelist"
    ).json()["published_uris"]
    search = client.post(
        "/api/v1/internal/knowledge/search", json={"query": "visual schedule", "limit": 3}
    ).json()
    assert search["count"] == 1
    assert search["hits"][0]["uri"] == body["ov_resource_uri"]


def test_assets_upload_degraded_keeps_explicit_local_marker(client, monkeypatch, tmp_path):
    """Gateway unreachable -> local:// stays, but degraded is loudly flagged."""
    _isolate_storage(monkeypatch, tmp_path)
    for key in (
        "OPENVIKING_CLOUD_API_BASE",
        "OPENVIKING_CLOUD_SPACE_API_KEY",
        "OPENVIKING_SELFHOST_BASE",
        "OPENVIKING_SELFHOST_KEY",
    ):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("KB_FALLBACK_MODE", "selfhosted")
    # Phase 1: the worker reaches OpenViking only through the gateway, so a
    # closed GATEWAY port (not the OV upstream port) forces the degradation.
    monkeypatch.setenv("MINNA_OV_GATEWAY_BASE", "http://127.0.0.1:1")  # closed port
    monkeypatch.setenv("OPENVIKING_SELFHOST_API_BASE", "http://127.0.0.1:1")
    _, uploader_h = login_and_consent(client, phone="+8613800000073", role="uploader")

    up = client.post(
        "/api/v1/admin/knowledge/assets/upload",
        files={"file": ("degraded.txt", GUIDE_TEXT.encode("utf-8"), "text/plain")},
        data={"title": "Degraded Doc", "license_source": "Dr Minna Official Teaching Pack 2026"},
        headers=uploader_h,
    )
    assert up.status_code == 200, up.text
    body = up.json()
    assert body["inline_ingest"] == "done"
    assert body["ov_mode"] == "local"
    assert body["ov_degraded"] is True
    assert body["ov_resource_uri"].startswith("local://kb/")
    assert body["parse_status"] == "ready"  # pipeline stays green, never fakes viking://


def test_assets_upload_docx_inline_ingest_real_preview(client, monkeypatch, tmp_path, fake_selfhost_ov):
    """A .docx uploaded through assets/upload ends ready with a real docx preview."""
    _isolate_storage(monkeypatch, tmp_path)
    _, uploader_h = login_and_consent(client, phone="+8613800000074", role="uploader")

    up = client.post(
        "/api/v1/admin/knowledge/assets/upload",
        files={"file": ("guide.docx", _make_docx(["视觉时间表能减少早晨的对抗。"]), "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
        data={"title": "Wave8 Docx Guide", "license_source": "Dr Minna Official Teaching Pack 2026"},
        headers=uploader_h,
    )
    assert up.status_code == 200, up.text
    body = up.json()
    assert body["inline_ingest"] == "done"
    assert body["ov_resource_uri"].startswith("viking://")
    preview = client.get(
        f"/api/v1/admin/knowledge/versions/{body['version_id']}/preview", headers=uploader_h
    ).json()
    assert "视觉时间表能减少早晨的对抗" in preview["extracted_preview"]


# ---------------------------------------------------------------------------
# Admin shelf (server-side fs/ls): the gateway no longer exposes OpenViking
# ---------------------------------------------------------------------------

_OV_FS_LS_PAYLOAD = {
    "status": "ok",
    "result": [
        {
            "uri": "viking://resources/parenting-books/positive_discipline_0a1b2c3d/",
            "isDir": True,
            "abstract": "Positive discipline basics.",
            "modTime": "2026-12-01T10:00:00Z",
        },
        {
            "uri": "viking://resources/parenting-books/README.md",
            "isDir": False,
            "abstract": "not a book",
            "modTime": "2026-12-01T10:00:00Z",
        },
    ],
}


def test_ov_books_requires_admin_role(client):
    assert client.get("/api/v1/admin/knowledge/ov-books").status_code == 401
    _, parent_h = login_and_consent(client, phone="+8613800000081", role="parent")
    assert client.get("/api/v1/admin/knowledge/ov-books", headers=parent_h).status_code == 403


def test_ov_books_lists_only_directories_from_selfhost_ov(client, monkeypatch, fake_ov_seen):
    """Phase 1: the shelf listing goes through the trusted gateway functions
    in-process; the fake upstream behind it answers the OV 0.5.x fs/ls shape."""
    fake_ov_seen["handler"].shelf_entries = _OV_FS_LS_PAYLOAD["result"]
    _, ops_h = login_and_consent(client, phone="+8613800000082", role="ops")

    res = client.get("/api/v1/admin/knowledge/ov-books", headers=ops_h)

    assert res.status_code == 200, res.text
    body = res.json()
    assert body["uri"] == "viking://resources/parenting-books/"
    assert body["count"] == 1
    assert body["entries"] == [
        {
            "uri": "viking://resources/parenting-books/positive_discipline_0a1b2c3d/",
            "abstract": "Positive discipline basics.",
            "updated_at": "2026-12-01T10:00:00Z",
        }
    ]
    # Exactly one server-side fs/ls call, with the shelf URI as a query param,
    # carrying the trusted identity (root key injected by the gateway client).
    from urllib.parse import parse_qs, urlparse

    assert len(fake_ov_seen["all"]) == 1
    shelf_call = fake_ov_seen["all"][0]
    assert shelf_call["method"] == "GET"
    parsed = urlparse(shelf_call["path"])
    assert parsed.path == "/api/v1/fs/ls"
    assert parse_qs(parsed.query).get("uri") == ["viking://resources/parenting-books/"]
    assert shelf_call["api_key"] == "test-root-key"
    assert shelf_call["account"] == "dr-minna"
    assert shelf_call["authorization"] is None  # no cloud bearer leaks to self-host


def test_ov_books_rejects_uri_outside_the_resources_namespace(client, monkeypatch, fake_ov_seen):
    _, ops_h = login_and_consent(client, phone="+8613800000083", role="ops")

    for bad in ("http://169.254.169.254/latest/meta-data/", "viking://kb/secret", "viking://resources/../../etc"):
        res = client.get("/api/v1/admin/knowledge/ov-books", params={"uri": bad}, headers=ops_h)
        assert res.status_code == 400, bad
        assert res.json()["detail"]["code"] == "INVALID_URI"

    assert fake_ov_seen["all"] == []


def test_ov_books_returns_502_when_selfhost_ov_is_down(client, monkeypatch):
    # Closed port -> the gateway's outbound fs/ls fails -> loud 502, no leak.
    monkeypatch.setenv("OPENVIKING_SELFHOST_API_BASE", "http://127.0.0.1:1")
    _, ops_h = login_and_consent(client, phone="+8613800000084", role="ops")

    res = client.get("/api/v1/admin/knowledge/ov-books", headers=ops_h)

    assert res.status_code == 502
    assert res.json()["detail"] == {"code": "OV_UNAVAILABLE"}
