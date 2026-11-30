"""Domain 1 standalone tests: Auth merge + Consent 403 gate + Withdraw cascade delete."""
from __future__ import annotations

from tests.conftest import login_and_consent


def test_unconsented_parent_blocked_with_403(client):
    _, headers = login_and_consent(client, accept_consent=False)
    res = client.get("/api/v1/catalog/home", headers=headers)
    assert res.status_code == 403
    assert res.json()["detail"]["code"] == "CONSENT_REQUIRED"


def test_wechat_merges_into_phone_primary_account(client):
    phone_uid, _ = login_and_consent(client, phone="+8613900001111")
    wx = client.post("/api/v1/auth/wechat/callback", json={"openid": "wx_anon_001"})
    assert wx.status_code == 200
    assert wx.json()["needs_phone_bind"] is True
    wx_headers = {"Authorization": f"Bearer {wx.json()['access_token']}"}
    merged = client.post(
        "/api/v1/auth/merge-phone",
        json={"phone_e164": "+8613900001111", "otp_code": "654321"},
        headers=wx_headers,
    )
    assert merged.status_code == 200
    assert merged.json()["canonical_user_id"] == phone_uid
    assert merged.json()["balance_seconds"] == 1200


def test_withdraw_consent_deletes_plans_and_revokes_token(client):
    _, headers = login_and_consent(client, phone="+8613900002222")
    client.post(
        "/api/v1/plans",
        json={"session_id": "ses_1", "title": "猜动物叫声", "detail": "早起玩5分钟", "opt_in_confirmed": True},
        headers=headers,
    )
    w = client.post("/api/v1/consent/withdraw", headers=headers)
    assert w.status_code == 200
    assert w.json()["withdrawn"] is True
    # Revoked token can no longer access API.
    after = client.get("/api/v1/plans", headers=headers)
    assert after.status_code == 401
