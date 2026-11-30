"""Domain 3 standalone tests: Knowledge upload, license check, reviewer!=uploader, whitelist."""
from __future__ import annotations

from tests.conftest import login_and_consent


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
