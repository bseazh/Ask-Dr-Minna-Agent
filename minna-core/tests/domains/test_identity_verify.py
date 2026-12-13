"""FR-003/005/006 behaviour tests: spoken copy, identity verify, login switches.

Each test documents a behaviour the refactor spec pins down:

- the internal spoken-copy endpoint serves the confirmed welcome verbatim
  (FR-003) and stays closed without the internal token;
- the internal identity-verify endpoint resolves a bearer token to the ONLY
  identity the engine may bind (FR-005);
- the fixed dev OTP and the seeded default accounts are switches (FR-006):
  production turns them off, and the JWT secret refuses its dev fallback in
  production.
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from minna.api.app import create_app
from minna.domains.auth_consent import service as auth_service
from minna.domains.admin_users import service as admin_users_service
from minna.shared import security
from minna.shared.spoken_copy import welcome_text
from minna.shared.store import default_store

from tests.conftest import login_and_consent


@pytest.fixture()
def client() -> TestClient:
    return TestClient(create_app())


@pytest.fixture()
def internal_headers(monkeypatch) -> dict[str, str]:
    monkeypatch.setenv("MINNA_CORE_INTERNAL_TOKEN", "test-internal-token")
    return {"X-Internal-Token": "test-internal-token"}


# ---------------------------------------------------------------------------
# FR-003: fixed welcome copy served read-only to the engine
# ---------------------------------------------------------------------------


class TestInternalSpokenCopy:
    def test_serves_the_confirmed_welcome_verbatim(self, client, internal_headers):
        """The endpoint returns the same text the engine will speak."""
        res = client.get("/api/v1/internal/spoken-copy", headers=internal_headers)
        assert res.status_code == 200
        assert res.json()["welcome_text"] == welcome_text()
        assert res.json()["welcome_text"]  # never empty

    def test_env_override_wins(self, client, internal_headers, monkeypatch):
        """MINNA_WELCOME_TEXT is the ops escape hatch, byte for byte."""
        monkeypatch.setenv("MINNA_WELCOME_TEXT", "确认稿覆盖文本")
        res = client.get("/api/v1/internal/spoken-copy", headers=internal_headers)
        assert res.json()["welcome_text"] == "确认稿覆盖文本"

    def test_closed_without_internal_token(self, client, monkeypatch):
        """Unset MINNA_CORE_INTERNAL_TOKEN keeps the surface closed (503)."""
        monkeypatch.delenv("MINNA_CORE_INTERNAL_TOKEN", raising=False)
        res = client.get("/api/v1/internal/spoken-copy")
        assert res.status_code == 503

    def test_rejects_a_wrong_internal_token(self, client, internal_headers):
        res = client.get(
            "/api/v1/internal/spoken-copy",
            headers={"X-Internal-Token": "wrong-token"},
        )
        assert res.status_code == 401


# ---------------------------------------------------------------------------
# FR-005: engine-facing identity verification
# ---------------------------------------------------------------------------


class TestInternalIdentityVerify:
    def test_resolves_a_valid_parent_token(self, client, internal_headers):
        """A real login token maps back to the account it was issued for."""
        user_id, headers = login_and_consent(client)
        token = headers["Authorization"].removeprefix("Bearer ")
        res = client.post(
            "/api/v1/internal/identity/verify",
            json={"token": token},
            headers=internal_headers,
        )
        assert res.status_code == 200
        body = res.json()
        assert body["user_id"] == user_id
        assert body["role"] == "parent"

    def test_rejects_a_forged_token(self, client, internal_headers):
        res = client.post(
            "/api/v1/internal/identity/verify",
            json={"token": "not.a.jwt"},
            headers=internal_headers,
        )
        assert res.status_code == 401
        assert res.json()["detail"]["code"] == "INVALID_TOKEN"

    def test_rejects_an_empty_token(self, client, internal_headers):
        res = client.post(
            "/api/v1/internal/identity/verify",
            json={"token": "   "},
            headers=internal_headers,
        )
        assert res.status_code == 401

    def test_closed_without_internal_token(self, client, monkeypatch):
        monkeypatch.delenv("MINNA_CORE_INTERNAL_TOKEN", raising=False)
        res = client.post("/api/v1/internal/identity/verify", json={"token": "x"})
        assert res.status_code == 503

    def test_revoked_token_is_rejected(self, client, internal_headers):
        """A token issued before a withdraw must not verify (watermark)."""
        user_id, headers = login_and_consent(client)
        token = headers["Authorization"].removeprefix("Bearer ")
        wd = client.post("/api/v1/consent/withdraw", json={}, headers=headers)
        assert wd.status_code == 200
        res = client.post(
            "/api/v1/internal/identity/verify",
            json={"token": token},
            headers=internal_headers,
        )
        assert res.status_code == 401


# ---------------------------------------------------------------------------
# FR-006: fixed OTP switch, default-account switch, JWT secret guard
# ---------------------------------------------------------------------------


class TestFixedOtpSwitch:
    def test_dev_codes_still_work_by_default(self, client):
        """Until real SMS lands, the switch defaults ON (login keeps working)."""
        res = client.post(
            "/api/v1/auth/sms/verify",
            json={"phone_e164": "+8613800139999", "otp_code": "123456"},
        )
        assert res.status_code == 200

    def test_switch_off_rejects_fixed_codes(self, client, monkeypatch):
        """Production sets MINNA_FIXED_OTP_ENABLED=false; login fails 403."""
        monkeypatch.setenv("MINNA_FIXED_OTP_ENABLED", "false")
        res = client.post(
            "/api/v1/auth/sms/verify",
            json={"phone_e164": "+8613800139999", "otp_code": "123456"},
        )
        assert res.status_code == 403
        assert res.json()["detail"]["code"] == "FIXED_OTP_DISABLED"

    def test_service_guard_matches(self, monkeypatch):
        monkeypatch.setenv("MINNA_FIXED_OTP_ENABLED", "0")
        with pytest.raises(auth_service.ServiceError) as exc:
            auth_service.verify_otp_code("123456")
        assert exc.value.status_code == 403

    def test_production_forces_fixed_codes_off(self, monkeypatch):
        """WP2 第 3 步（A2）：生产环境固定验证码强制关闭，开关开也不行。"""
        monkeypatch.setenv("MINNA_ENV", "production")
        monkeypatch.delenv("MINNA_FIXED_OTP_ENABLED", raising=False)
        assert auth_service.fixed_otp_enabled() is False
        monkeypatch.setenv("MINNA_FIXED_OTP_ENABLED", "true")
        assert auth_service.fixed_otp_enabled() is False

    def test_production_rejects_username_login(self, client, monkeypatch):
        """WP2 第 3 步（G-2）：正式环境用户名登录关闭，只收手机号。"""
        monkeypatch.setenv("MINNA_ENV", "production")
        admin_users_service.ensure_default_accounts(default_store)
        res = client.post(
            "/api/v1/auth/password/login",
            json={"account": "admin", "password": "MinnaAdmin2026!"},
        )
        assert res.status_code == 400
        assert res.json()["detail"]["code"] == "USERNAME_LOGIN_DISABLED"


class TestDefaultAccountsSwitch:
    def test_switch_off_seeds_nothing_and_admin_cannot_login(self, client, monkeypatch):
        """MINNA_DEFAULT_ACCOUNTS_ENABLED=false: no seeded accounts at all."""
        monkeypatch.setenv("MINNA_DEFAULT_ACCOUNTS_ENABLED", "false")
        seeded = admin_users_service.ensure_default_accounts(default_store)
        assert seeded == []
        res = client.post(
            "/api/v1/auth/password/login",
            json={"account": "admin", "password": "MinnaAdmin2026!"},
        )
        assert res.status_code == 401

    def test_switch_on_keeps_pilot_accounts(self, monkeypatch):
        monkeypatch.delenv("MINNA_DEFAULT_ACCOUNTS_ENABLED", raising=False)
        seeded = admin_users_service.ensure_default_accounts(default_store)
        assert len(seeded) == 4

    def test_production_never_seeds_default_accounts(self, monkeypatch):
        """WP2 第 7 步（A10）：生产环境播种恒关，开关开也不行。"""
        monkeypatch.setenv("MINNA_ENV", "production")
        monkeypatch.delenv("MINNA_DEFAULT_ACCOUNTS_ENABLED", raising=False)
        assert admin_users_service.default_accounts_enabled() is False
        monkeypatch.setenv("MINNA_DEFAULT_ACCOUNTS_ENABLED", "true")
        assert admin_users_service.default_accounts_enabled() is False, "生产恒假"

    def test_login_and_user_list_no_longer_seed_lazily(self):
        """WP2 第 7 步：登录与用户列表不再顺手播种——查询后库不得多出账号。"""
        from tests.db_helpers import db_rows

        with pytest.raises(auth_service.ServiceError) as exc:
            admin_users_service.authenticate_password(
                default_store, "+8613800139001", "NoSuchAccount1"
            )
        assert exc.value.status_code == 401
        assert db_rows("users") == [], "登录失败后不得顺手播种默认账号"
        assert admin_users_service.list_users(default_store) == []
        assert db_rows("users") == [], "用户列表查询不得顺手播种默认账号"


class TestJwtSecretGuard:
    def test_production_refuses_the_dev_fallback(self, monkeypatch):
        monkeypatch.setenv("MINNA_ENV", "production")
        monkeypatch.delenv("MINNA_JWT_SECRET", raising=False)
        with pytest.raises(RuntimeError):
            security.jwt_secret()

    def test_production_with_a_real_secret_works(self, monkeypatch):
        monkeypatch.setenv("MINNA_ENV", "production")
        monkeypatch.setenv("MINNA_JWT_SECRET", "x" * 40)
        assert security.jwt_secret() == "x" * 40

    def test_dev_keeps_the_fallback(self, monkeypatch):
        monkeypatch.delenv("MINNA_ENV", raising=False)
        monkeypatch.delenv("MINNA_JWT_SECRET", raising=False)
        assert security.jwt_secret() == security._DEV_JWT_SECRET
