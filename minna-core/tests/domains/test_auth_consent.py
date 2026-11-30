"""Domain 1 standalone tests: Auth merge + Consent 403 gate + Withdraw cascade delete.

Covers Spec 02 Test Plan T-02-01 .. T-02-03 plus Wave-1 additions (JWT tokens,
dual-mode SMS/WeChat degradation, merge data survival, grant idempotency).
"""
from __future__ import annotations

import jwt as pyjwt
import pytest

from minna.domains.auth_consent.security import issue_token, ttl_seconds, verify_token
from tests.conftest import login_and_consent


# ── T-02-01: hard 403 gate until latest consent is accepted ──────────────────

def test_unconsented_parent_blocked_with_403(client):
    _, headers = login_and_consent(client, accept_consent=False)
    res = client.get("/api/v1/catalog/home", headers=headers)
    assert res.status_code == 403
    assert res.json()["detail"]["code"] == "CONSENT_REQUIRED"


def test_unconsented_parent_also_blocked_on_play_url(client):
    _, headers = login_and_consent(client, accept_consent=False)
    res = client.get("/api/v1/catalog/items/vid_01/play-url", headers=headers)
    assert res.status_code == 403
    assert res.json()["detail"]["code"] == "CONSENT_REQUIRED"


def test_consent_exempt_endpoints_stay_open(client):
    """/auth/*, /consent/latest and /health must answer without consent."""
    assert client.get("/api/v1/consent/latest").status_code == 200
    assert client.get("/api/v1/health").status_code == 200
    assert client.post("/api/v1/auth/sms/send", json={"phone_e164": "+8613600009999"}).status_code == 200


# ── T-02-02: WeChat merges into the phone-primary account ────────────────────

def test_wechat_merges_into_phone_primary_account(client):
    phone_uid, _ = login_and_consent(client, phone="+8613900001111")
    wx = client.post("/api/v1/auth/wechat/callback", json={"openid": "wx_anon_001"})
    assert wx.status_code == 200
    assert wx.json()["needs_phone_bind"] is True
    wx_headers = {"Authorization": f"Bearer {wx.json()['access_token']}"}
    merged = client.post(
        "/api/v1/auth/merge-phone",
        json={"phone_e164": "+8613900001111", "otp_code": "123456"},
        headers=wx_headers,
    )
    assert merged.status_code == 200
    assert merged.json()["canonical_user_id"] == phone_uid
    assert merged.json()["balance_seconds"] == 1200


def test_merge_carries_plans_and_chat_into_canonical_account(client):
    """Red line: plans/messages must not be lost when accounts merge (M1)."""
    wx = client.post("/api/v1/auth/wechat/callback", json={"openid": "wx_anon_merge"})
    wx_headers = {"Authorization": f"Bearer {wx.json()['access_token']}"}
    assert client.post("/api/v1/consent/accept", json={}, headers=wx_headers).status_code == 200
    client.post(
        "/api/v1/plans",
        json={"session_id": "ses_wx", "title": "睡前呼吸练习", "detail": "每晚3分钟", "opt_in_confirmed": True},
        headers=wx_headers,
    )
    phone_uid, _ = login_and_consent(client, phone="+8613900003333")
    merged = client.post(
        "/api/v1/auth/merge-phone",
        json={"phone_e164": "+8613900003333", "otp_code": "123456"},
        headers=wx_headers,
    )
    assert merged.status_code == 200
    assert merged.json()["canonical_user_id"] == phone_uid
    # Old WeChat token now resolves to the canonical phone account.
    plans = client.get("/api/v1/plans", headers=wx_headers)
    assert plans.status_code == 200
    titles = [p["title"] for p in plans.json()["plans"]]
    assert "睡前呼吸练习" in titles
    # The merged-away token stays valid for consent mutations (JWT verified,
    # registry re-pointed to the canonical account).
    accept = client.post("/api/v1/consent/accept", json={}, headers=wx_headers)
    assert accept.status_code == 200


def test_initial_grant_is_idempotent_across_relogins(client):
    phone = "+8613900004444"
    first = client.post("/api/v1/auth/sms/verify", json={"phone_e164": phone, "otp_code": "123456"})
    assert first.json()["balance_seconds"] == 1200
    second = client.post("/api/v1/auth/sms/verify", json={"phone_e164": phone, "otp_code": "123456"})
    assert second.json()["balance_seconds"] == 1200


# ── T-02-03: withdraw cascades deletion and revokes tokens ───────────────────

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
    # Plans are really gone, not just hidden behind the revoked token.
    relogin = client.post("/api/v1/auth/sms/verify", json={"phone_e164": "+8613900002222", "otp_code": "123456"})
    assert relogin.json()["needs_consent"] is True
    fresh_headers = {"Authorization": f"Bearer {relogin.json()['access_token']}"}
    assert client.post("/api/v1/consent/accept", json={}, headers=fresh_headers).status_code == 200
    assert client.get("/api/v1/plans", headers=fresh_headers).json()["plans"] == []


# ── Wave 1: JWT tokens + dual-mode providers ─────────────────────────────────

def test_access_tokens_are_signed_jwt(client):
    res = client.post("/api/v1/auth/sms/verify", json={"phone_e164": "+8613900005555", "otp_code": "123456"})
    token = res.json()["access_token"]
    assert token.count(".") == 2  # header.payload.signature
    claims = verify_token(token)
    assert claims.user_id == res.json()["user_id"]


def test_tampered_jwt_is_rejected(client):
    res = client.post("/api/v1/auth/sms/verify", json={"phone_e164": "+8613900006666", "otp_code": "123456"})
    token = res.json()["access_token"]
    header, payload, _sig = token.split(".")
    tampered = f"{header}.{payload}0.{_sig}"
    rejected = client.post("/api/v1/consent/withdraw", headers={"Authorization": f"Bearer {tampered}"})
    assert rejected.status_code == 401


def test_expired_jwt_fails_verification():
    ttl = ttl_seconds()
    token, _ = issue_token("usr_expiry", now=1000.0)
    with pytest.raises(pyjwt.ExpiredSignatureError):
        verify_token(token, now=1000.0 + ttl + 1)


def test_stale_policy_version_rejected_with_400(client):
    _, headers = login_and_consent(client, accept_consent=False)
    res = client.post("/api/v1/consent/accept", json={"policy_version": "2020.01-v1"}, headers=headers)
    assert res.status_code == 400
    assert res.json()["detail"]["code"] == "STALE_POLICY_VERSION"


def test_sms_send_dev_mode_returns_usable_code(client):
    sent = client.post("/api/v1/auth/sms/send", json={"phone_e164": "+8613900007777"})
    assert sent.status_code == 200
    body = sent.json()
    assert body["sent"] is True and body["degraded"] is True
    verify = client.post(
        "/api/v1/auth/sms/verify",
        json={"phone_e164": "+8613900007777", "otp_code": body["dev_code"]},
    )
    assert verify.status_code == 200
    assert verify.json()["needs_consent"] is True


def test_sms_verify_rejects_wrong_otp(client):
    res = client.post("/api/v1/auth/sms/verify", json={"phone_e164": "+8613900008888", "otp_code": "000000"})
    assert res.status_code == 400
    assert res.json()["detail"]["code"] == "INVALID_OTP"


def test_wechat_oauth_mode_degrades_to_local_adapter(client, monkeypatch):
    monkeypatch.setenv("WECHAT_BACKEND", "oauth")
    res = client.post("/api/v1/auth/wechat/callback", json={"code": "wx_oauth_code_001"})
    assert res.status_code == 200
    body = res.json()
    assert body["degraded"] is True  # cloud unreachable -> local adapter kept the flow alive
    assert body["needs_phone_bind"] is True
