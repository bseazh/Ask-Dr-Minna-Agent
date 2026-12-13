"""Standalone tests for Password Auth, Admin User Management, Real Video Upload + HTTP 206 Range Playback, and Knowledge Search Tester."""
from __future__ import annotations

from pathlib import Path

from tests.conftest import login_and_consent, seed_account

OPS_PHONE = "+8613800139001"


def test_admin_password_login_and_user_management(client):
    # Ops account is seeded by the fixture, then signs in via phone + password.
    seed_account(OPS_PHONE, role="ops")
    login = client.post(
        "/api/v1/auth/password/login",
        json={"account": OPS_PHONE, "password": "OpsTest2026a"},
    )
    assert login.status_code == 200
    ops_h = {"Authorization": f"Bearer {login.json()['access_token']}"}
    assert login.json()["role"] == "ops"

    # Parent logs in with SMS OTP, sets a password, then logs in with phone + password.
    parent_uid, parent_h = login_and_consent(client, phone="+8613912345678", school_id="sz_pilot")
    assert client.post("/api/v1/auth/password/set", json={"new_password": "ParentPass123"}, headers=parent_h).status_code == 200
    p_pw = client.post(
        "/api/v1/auth/password/login",
        json={"account": "+8613912345678", "password": "ParentPass123"},
    )
    assert p_pw.status_code == 200
    assert p_pw.json()["user_id"] == parent_uid

    # Parent cannot access /api/v1/admin/users (RBAC 403).
    assert client.get("/api/v1/admin/users", headers=parent_h).status_code == 403

    # Admin lists users, moves parent to mo_pilot, grants +15 minutes idempotently.
    listing = client.get("/api/v1/admin/users?q=13912345678", headers=ops_h)
    assert listing.status_code == 200
    assert listing.json()["total"] == 1

    upd = client.patch(
        f"/api/v1/admin/users/{parent_uid}",
        json={"school_id": "mo_pilot", "role": "parent", "status": "active"},
        headers=ops_h,
    )
    assert upd.status_code == 200
    assert upd.json()["school_id"] == "mo_pilot"

    adj1 = client.post(
        f"/api/v1/admin/users/{parent_uid}/adjust-minutes",
        json={"delta_minutes": 15, "reason": "pilot_bonus", "idempotency_key": "bonus-1"},
        headers=ops_h,
    ).json()
    adj2 = client.post(
        f"/api/v1/admin/users/{parent_uid}/adjust-minutes",
        json={"delta_minutes": 15, "reason": "pilot_bonus", "idempotency_key": "bonus-1"},
        headers=ops_h,
    ).json()
    assert adj1["balance_after_seconds"] == 1200 + 15 * 60
    assert adj2["balance_after_seconds"] == adj1["balance_after_seconds"]

    # Suspending parent blocks password login.
    client.patch(f"/api/v1/admin/users/{parent_uid}", json={"status": "suspended"}, headers=ops_h)
    assert (
        client.post(
            "/api/v1/auth/password/login",
            json={"account": "+8613912345678", "password": "ParentPass123"},
        ).status_code
        == 403
    )


def test_user_list_masked_by_default_and_reveal_is_ops_only(client):
    """S1 (WP2 step 8)：用户列表默认脱敏，仅运营可展开完整号码。"""
    seed_account(OPS_PHONE, role="ops")
    parent_uid, parent_h = login_and_consent(client, phone="+8613912345678")
    _, ops_h = login_and_consent(client, phone=OPS_PHONE, role="ops")
    _, reviewer_h = login_and_consent(client, phone="+8613911110033", role="reviewer")

    # 运营默认视图：只有掩码，完整号码一个字都不出现。
    listing = client.get("/api/v1/admin/users", headers=ops_h)
    assert listing.status_code == 200
    body = listing.json()
    row = next(u for u in body["users"] if u["id"] == parent_uid)
    assert row["phone_masked"] == "+86****5678"
    assert "phone_e164" not in row
    assert "+8613912345678" not in listing.text

    # 审核员默认视图同样脱敏。
    rv = client.get("/api/v1/admin/users", headers=reviewer_h).json()
    row = next(u for u in rv["users"] if u["id"] == parent_uid)
    assert "phone_e164" not in row

    # 审核员不能 reveal（403 REVEAL_OPS_ONLY），运营可以。
    denied = client.get("/api/v1/admin/users?reveal=true", headers=reviewer_h)
    assert denied.status_code == 403
    assert denied.json()["detail"]["code"] == "REVEAL_OPS_ONLY"
    revealed = client.get("/api/v1/admin/users?reveal=true", headers=ops_h).json()
    row = next(u for u in revealed["users"] if u["id"] == parent_uid)
    assert row["phone_e164"] == "+8613912345678"


def test_admin_video_upload_and_http_206_range_streaming(client, tmp_path, monkeypatch):
    monkeypatch.setenv("MINNA_STORAGE_LOCAL_DIR", str(tmp_path))
    _, ops_h = login_and_consent(client, phone=OPS_PHONE, role="ops")
    _, parent_h = login_and_consent(client, phone="+8613987654321")

    # Upload a synthetic MP4 payload (256 KB) into emotion_behavior category.
    fake_mp4 = b"\x00\x00\x00\x18ftypmp42" + (b"A" * 262144)
    up = client.post(
        "/api/v1/admin/catalog/videos/upload",
        data={
            "category_code": "emotion_behavior",
            "title_zh": "实测育儿示范视频",
            "title_en": "Sample Parenting Video",
            "duration_sec": "185",
        },
        files={"file": ("sample_demo.mp4", fake_mp4, "video/mp4")},
        headers=ops_h,
    )
    assert up.status_code == 200
    item_id = up.json()["item"]["id"]

    # WP3a: approve the pending upload (reviewer != uploader) before playback.
    _, reviewer_h = login_and_consent(client, phone="+8613987654322", role="reviewer")
    approved = client.post(
        f"/api/v1/admin/catalog/items/{item_id}/review",
        json={"decision": "approved"},
        headers=reviewer_h,
    )
    assert approved.status_code == 200, approved.text

    # Parent sees uploaded video on home catalog and gets a signed play URL.
    home = client.get("/api/v1/catalog/home", headers=parent_h).json()
    assert any(v["id"] == item_id for v in home["video_library"])

    play = client.get(f"/api/v1/catalog/items/{item_id}/play-url", headers=parent_h).json()
    # Stream with HTTP Range header to verify browser <video> seeking (206 Partial Content).
    stream = client.get(play["play_url"], headers={"Range": "bytes=0-1023"})
    assert stream.status_code == 206
    assert len(stream.content) == 1024
    assert "bytes 0-1023/" in stream.headers.get("content-range", "")


def test_admin_knowledge_test_search(client):
    _, ops_h = login_and_consent(client, phone=OPS_PHONE, role="ops")
    res = client.post(
        "/api/v1/admin/knowledge/test-search",
        json={"query": "孩子发脾气怎么处理", "limit": 3},
        headers=ops_h,
    )
    assert res.status_code == 200
    body = res.json()
    assert "hits" in body and "latency_ms" in body and "backend" in body
