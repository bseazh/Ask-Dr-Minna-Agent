"""Domain 3 standalone tests (Spec 03 / M11).

Covers the mandatory test plan T-03-01..T-03-04 plus dual-mode degradation,
state-machine guards, and storage checksum provenance. Everything runs on the
mock/local adapters so the suite stays offline and fast.
"""
from __future__ import annotations

import hashlib

from minna.worker import ov_ingest
from tests.conftest import login_and_consent


def _upload(client, headers, *, filename="guide.pdf", title="Dr Minna Morning Routine Guide",
            license_source="Dr Minna Official Teaching Pack 2026", content=b"%PDF-1.7 fake bytes",
            asset_type=None):
    files = {"file": (filename, content)}
    data = {"title": title, "license_source": license_source}
    if asset_type:
        data["asset_type"] = asset_type
    return client.post("/api/v1/admin/knowledge/upload", files=files, data=data, headers=headers)


def test_knowledge_review_separation_and_whitelist_lifecycle(client):
    """T-03-01 / T-03-02 / T-03-03: license gate, self-approval gate, whitelist."""
    _, uploader_h = login_and_consent(client, phone="+8613800000001", role="uploader")
    _, reviewer_h = login_and_consent(client, phone="+8613800000002", role="reviewer")

    # T-03-01: missing license must be rejected.
    bad = _upload(client, uploader_h, license_source="   ")
    assert bad.status_code == 400
    assert bad.json()["detail"]["code"] == "LICENSE_REQUIRED"

    up = _upload(client, uploader_h)
    assert up.status_code == 200
    ver_id = up.json()["version_id"]
    assert up.json()["in_brain_whitelist"] is False
    # Inline pipeline must land on pending_review, never publish itself.
    assert up.json()["publish_status"] == "pending_review"
    assert up.json()["storage_backend"] == "local"
    assert hashlib.sha256(b"%PDF-1.7 fake bytes").hexdigest() == up.json()["checksum_sha256"]

    # T-03-02: uploader cannot approve own upload (even if role were ops).
    _, ops_h = login_and_consent(client, phone="+8613800000003", role="ops")
    self_up = _upload(client, ops_h, filename="self.pdf", title="Self test",
                      license_source="Official")
    self_rev = client.post(
        f"/api/v1/admin/knowledge/versions/{self_up.json()['version_id']}/review",
        json={"decision": "approved"},
        headers=ops_h,
    )
    assert self_rev.status_code == 403
    assert self_rev.json()["detail"]["code"] == "SELF_APPROVAL_FORBIDDEN"

    # T-03-03: independent reviewer approves -> enters brain whitelist.
    wl_before = client.get("/api/v1/internal/knowledge/whitelist").json()["published_uris"]
    assert wl_before == []  # 0 exposure before approval

    rev = client.post(
        f"/api/v1/admin/knowledge/versions/{ver_id}/review",
        json={"decision": "approved", "comment": "Verified"},
        headers=reviewer_h,
    )
    assert rev.status_code == 200
    assert rev.json()["in_brain_whitelist"] is True
    wl = client.get("/api/v1/internal/knowledge/whitelist").json()
    assert "viking://user/default/resources/" + ver_id in " ".join(wl["published_uris"]) or (
        up.json()["ov_resource_uri"] in wl["published_uris"]
    )
    assert up.json()["ov_resource_uri"] in wl["published_uris"]
    # Sources metadata rides along for Brain citation labels.
    assert up.json()["ov_resource_uri"] in wl["sources"]

    # Unpublish removes from whitelist immediately (<= 60s SLA: synchronous
    # state change) and queues the OpenViking deletion.
    unpub = client.post(
        f"/api/v1/admin/knowledge/versions/{ver_id}/review",
        json={"decision": "unpublished"},
        headers=reviewer_h,
    )
    assert unpub.status_code == 200
    assert unpub.json()["in_brain_whitelist"] is False
    assert unpub.json()["ov_deletion_queued"] is True
    wl_after = client.get("/api/v1/internal/knowledge/whitelist").json()["published_uris"]
    assert up.json()["ov_resource_uri"] not in wl_after


def test_knowledge_upload_rejects_unknown_and_empty_files(client):
    _, uploader_h = login_and_consent(client, phone="+8613800000021", role="uploader")
    missing = _upload(client, uploader_h, license_source="", filename="x.pdf")
    assert missing.status_code == 400

    unknown = _upload(client, uploader_h, filename="virus.exe", license_source="Official")
    assert unknown.status_code == 400
    assert unknown.json()["detail"]["code"] == "UNSUPPORTED_ASSET_TYPE"

    empty = _upload(client, uploader_h, filename="empty.pdf", content=b"")
    assert empty.status_code == 400
    assert empty.json()["detail"]["code"] == "EMPTY_FILE"


def test_knowledge_versions_listing_and_preview(client):
    """Spec 03 core interface: versions list + per-version preview."""
    _, uploader_h = login_and_consent(client, phone="+8613800000005", role="uploader")
    up = _upload(client, uploader_h)
    ver_id = up.json()["version_id"]

    listing = client.get("/api/v1/admin/knowledge/versions", headers=uploader_h)
    assert listing.status_code == 200
    rows = listing.json()["versions"]
    assert listing.json()["total"] >= 1
    assert any(r["version_id"] == ver_id for r in rows)
    row = next(r for r in rows if r["version_id"] == ver_id)
    assert row["parse_status"] == "ready"
    assert row["publish_status"] == "pending_review"
    assert row["license_source"] == "Dr Minna Official Teaching Pack 2026"
    assert row["checksum_sha256"]

    preview = client.get(f"/api/v1/admin/knowledge/versions/{ver_id}/preview", headers=uploader_h)
    assert preview.status_code == 200
    body = preview.json()
    assert "Dr Minna Morning Routine Guide" in body["extracted_preview"]
    assert body["reviews"] == []

    missing = client.get("/api/v1/admin/knowledge/versions/ver_missing/preview", headers=uploader_h)
    assert missing.status_code == 404

    # Role gate: parents cannot browse the admin listing.
    _, parent_h = login_and_consent(client, phone="+8613800000006", role="parent")
    forbidden = client.get("/api/v1/admin/knowledge/versions", headers=parent_h)
    assert forbidden.status_code == 403


def test_knowledge_review_state_machine_guards(client):
    _, uploader_h = login_and_consent(client, phone="+8613800000007", role="uploader")
    _, reviewer_h = login_and_consent(client, phone="+8613800000008", role="reviewer")
    up = _upload(client, uploader_h)
    ver_id = up.json()["version_id"]

    # Invalid decision verb.
    bad_verb = client.post(
        f"/api/v1/admin/knowledge/versions/{ver_id}/review",
        json={"decision": "maybe"},
        headers=reviewer_h,
    )
    assert bad_verb.status_code == 400
    assert bad_verb.json()["detail"]["code"] == "INVALID_DECISION"

    # Unpublish before publish is an invalid transition.
    early_unpub = client.post(
        f"/api/v1/admin/knowledge/versions/{ver_id}/review",
        json={"decision": "unpublished"},
        headers=reviewer_h,
    )
    assert early_unpub.status_code == 400
    assert early_unpub.json()["detail"]["code"] == "INVALID_STATE"

    approved = client.post(
        f"/api/v1/admin/knowledge/versions/{ver_id}/review",
        json={"decision": "approved"},
        headers=reviewer_h,
    )
    assert approved.status_code == 200

    # Double approval is invalid: only pending_review can transition.
    double = client.post(
        f"/api/v1/admin/knowledge/versions/{ver_id}/review",
        json={"decision": "approved"},
        headers=reviewer_h,
    )
    assert double.status_code == 400
    assert double.json()["detail"]["code"] == "INVALID_STATE"

    # Rejected review history is recorded and visible in preview.
    client.post(
        f"/api/v1/admin/knowledge/versions/{ver_id}/review",
        json={"decision": "unpublished", "comment": "needs rework"},
        headers=reviewer_h,
    )
    preview = client.get(f"/api/v1/admin/knowledge/versions/{ver_id}/preview", headers=reviewer_h)
    decisions = [r["decision"] for r in preview.json()["reviews"]]
    assert decisions == ["approved", "unpublished"]


def test_knowledge_audio_transcription_pipeline(client):
    """T-03-04 (Wave 1, domain scope): MP3 -> mock transcript -> pending_review
    -> publish -> whitelist -> unpublish -> 0 exposure. Brain retrieval itself
    consumes the same whitelist endpoint."""
    _, uploader_h = login_and_consent(client, phone="+8613800000009", role="uploader")
    _, reviewer_h = login_and_consent(client, phone="+8613800000010", role="reviewer")

    up = _upload(client, uploader_h, filename="morning_guide.mp3", title="晨间流程语音课",
                 license_source="Dr Minna Studio Recording 2026", content=b"ID3 fake mp3 audio")
    assert up.status_code == 200
    body = up.json()
    assert body["publish_status"] == "pending_review"  # mock transcription is inline
    ver_id = body["version_id"]
    mock_uri = body["ov_resource_uri"]
    assert mock_uri.startswith("viking://user/default/resources/")
    assert mock_uri not in client.get("/api/v1/internal/knowledge/whitelist").json()["published_uris"]

    preview = client.get(f"/api/v1/admin/knowledge/versions/{ver_id}/preview", headers=reviewer_h)
    assert preview.status_code == 200
    assert "晨间流程语音课" in preview.json()["extracted_preview"]
    assert preview.json()["parse_status"] == "ready"

    approved = client.post(
        f"/api/v1/admin/knowledge/versions/{ver_id}/review",
        json={"decision": "approved"},
        headers=reviewer_h,
    )
    assert approved.status_code == 200
    wl = client.get("/api/v1/internal/knowledge/whitelist").json()
    assert mock_uri in wl["published_uris"]
    assert wl["sources"][mock_uri]["title"] == "晨间流程语音课"

    unpub = client.post(
        f"/api/v1/admin/knowledge/versions/{ver_id}/review",
        json={"decision": "unpublished"},
        headers=reviewer_h,
    )
    assert unpub.status_code == 200
    assert mock_uri not in client.get("/api/v1/internal/knowledge/whitelist").json()["published_uris"]


def test_knowledge_text_tool_upload_keeps_content_preview(client):
    _, uploader_h = login_and_consent(client, phone="+8613800000011", role="uploader")
    content = "# 视觉时间表\n\n早上七点起床，七点半刷牙。".encode("utf-8")
    up = _upload(client, uploader_h, filename="visual_schedule.md", title="视觉时间表",
                 license_source="Dr Minna Toolbox CC-BY", content=content)
    assert up.status_code == 200
    ver_id = up.json()["version_id"]
    preview = client.get(f"/api/v1/admin/knowledge/versions/{ver_id}/preview", headers=uploader_h)
    assert "早上七点起床" in preview.json()["extracted_preview"]


def test_knowledge_queued_pipeline_enqueues_without_running(client):
    """KNOWLEDGE_PIPELINE_MODE=queued defers work to the local job queue."""
    import os

    _, uploader_h = login_and_consent(client, phone="+8613800000012", role="uploader")
    ov_ingest.default_queue._items.clear()  # detach from earlier tests' jobs
    old = os.getenv("KNOWLEDGE_PIPELINE_MODE")
    os.environ["KNOWLEDGE_PIPELINE_MODE"] = "queued"
    try:
        up = _upload(client, uploader_h)
        assert up.status_code == 200
        assert up.json()["publish_status"] in ("transcribing", "parsing")
        assert up.json()["ov_resource_uri"] is None
        assert up.json()["in_brain_whitelist"] is False
        pending = [j.kind for j in ov_ingest.default_queue.pending()]
        assert pending == ["ov_ingest"]
    finally:
        if old is None:
            os.environ.pop("KNOWLEDGE_PIPELINE_MODE", None)
        else:
            os.environ["KNOWLEDGE_PIPELINE_MODE"] = old
        ov_ingest.default_queue._items.clear()


def test_worker_transcribe_and_ov_dual_mode_degradation(client, monkeypatch):
    """Remote backends degrade to mock with warnings instead of failing."""
    from minna.worker import ov_ingest, transcribe

    monkeypatch.setenv("TRANSCRIBE_BACKEND", "dashscope")
    monkeypatch.delenv("DASHSCOPE_API_KEY", raising=False)
    result = transcribe.transcribe(b"audio", filename="a.mp3", title="T")
    assert result.backend == "mock"
    assert any("degraded" in w for w in result.warnings)

    monkeypatch.setenv("OV_BACKEND", "cloud")
    monkeypatch.delenv("OPENVIKING_CLOUD_API_BASE", raising=False)
    monkeypatch.delenv("OPENVIKING_CLOUD_SPACE_API_KEY", raising=False)
    ingest = ov_ingest.ingest_markdown(title="T", markdown="# T", slug="abc/v1-t")
    assert ingest.backend == "mock"
    assert ingest.uri == "viking://user/default/resources/abc/v1-t.md"
    assert any("degraded" in w for w in ingest.warnings)

    # Mock delete stays deterministic.
    assert ov_ingest.delete_resource("viking://user/default/resources/x.md")["status"] == "deleted"


def test_knowledge_storage_checksum_and_local_roundtrip(client):
    """Local adapter stores originals under the git-ignored data dir."""
    from minna.domains.knowledge import storage

    payload = b"original bytes for provenance"
    stored = storage.save_object("ast_x/ver_x/original.md", payload)
    assert stored.backend == "local"
    assert stored.checksum_sha256 == hashlib.sha256(payload).hexdigest()
    assert storage.load_object(stored.key) == payload
    assert "data/knowledge_storage" in str(storage._local_root())
