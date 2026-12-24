"""WP2 step 6: school invite codes — generation, lifecycle, redemption.

plan.md 的文件映射行指定本文件：邀请码的生成、停用、三种拒绝、并发核销。
并发核销的黑盒形态（20 并发抢 1 个名额恰 1 个成功）锁在
``tests/security/test_auth_entry_hardening.py``；这里锁服务层的原子条件
UPDATE、生命周期（每校一个在用码、停用即拒）、注册落校与失败不烧名额。
"""
from __future__ import annotations

import threading

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from db_helpers import db_execute, db_scalar
from minna.db.models import SchoolInvite, User, UserIdentity
from minna.db.session import get_session_factory
from minna.domains.admin_users import invites
from minna.domains.auth_consent.service import ServiceError
from minna.shared.store import default_store

from tests.conftest import login_and_consent

# Phones are unique to this file so a failure never bleeds into other suites.
PHONE_BASE = "+86136990000"


def _register(client: TestClient, suffix: str, invite_code: str, password: str = "Parent2026a"):
    return client.post(
        "/api/v1/auth/register",
        json={"phone": f"{PHONE_BASE}{suffix}", "password": password, "invite_code": invite_code},
    )


def _invite_row(code: str) -> SchoolInvite:
    with get_session_factory()() as db:
        return db.scalar(select(SchoolInvite).where(SchoolInvite.code == code))


def _mk_invite_row(code: str, *, school_id: str = "sz_pilot", max_uses: int = 5,
                   used: int = 0, expires_in_days: int | None = 30) -> None:
    from datetime import datetime, timedelta, timezone

    expires_at = (
        datetime.now(timezone.utc) + timedelta(days=expires_in_days)
        if expires_in_days is not None
        else None
    )
    with get_session_factory()() as db:
        db.add(
            SchoolInvite(
                id=f"inv-{code}",
                school_id=school_id,
                code=code,
                max_uses=max_uses,
                used_count=used,
                expires_at=expires_at,
                status="active",
            )
        )
        db.commit()


# ---------------------------------------------------------------------------
# 生成
# ---------------------------------------------------------------------------


class TestGeneration:
    def test_generated_codes_are_8_unambiguous_secret_chars(self):
        seen: set[str] = set()
        for _ in range(50):
            code = invites.generate_invite_code()
            assert len(code) == 8
            assert all(ch in invites.CODE_ALPHABET for ch in code), code
            seen.add(code)
        assert len(seen) == 50, "secrets 生成的码必须不可预测"

    def test_new_code_is_active_and_retires_the_schools_previous_one(self):
        first = invites.create_invite(default_store, school_id="sz_pilot", max_uses=5)
        second = invites.create_invite(default_store, school_id="sz_pilot", max_uses=5)
        assert second["status"] == "active"
        assert _invite_row(first["code"]).status == "disabled", "旧码停用但留作记录"
        active = invites.get_active_invite("sz_pilot")
        assert active is not None and active["code"] == second["code"]
        # 另一所学校的在用码互不影响
        mo = invites.create_invite(default_store, school_id="mo_pilot", max_uses=5)
        assert invites.get_active_invite("sz_pilot")["code"] == second["code"]
        assert invites.get_active_invite("mo_pilot")["code"] == mo["code"]

    def test_create_rejects_a_non_positive_quota(self):
        with pytest.raises(ServiceError) as exc:
            invites.create_invite(default_store, school_id="sz_pilot", max_uses=0)
        assert exc.value.payload["code"] == "INVALID_INVITE_QUOTA"

    def test_ttl_zero_means_never_expires(self):
        inv = invites.create_invite(default_store, school_id="sz_pilot", max_uses=5, ttl_days=0)
        assert inv["expires_at"] is None
        assert invites.list_invites("sz_pilot")[0]["code"] == inv["code"]


# ---------------------------------------------------------------------------
# 停用与查询
# ---------------------------------------------------------------------------


class TestDisableAndList:
    def test_disabled_code_stops_redemption(self, client):
        inv = invites.create_invite(default_store, school_id="sz_pilot", max_uses=5)
        out = invites.disable_invite(default_store, inv["code"])
        assert out["status"] == "disabled"
        res = _register(client, "01", inv["code"])
        assert res.status_code == 400, res.text
        assert res.json()["detail"]["code"] == "INVITE_EXHAUSTED"
        assert _invite_row(inv["code"]).used_count == 0

    def test_disable_reports_unknown_codes(self):
        with pytest.raises(ServiceError) as exc:
            invites.disable_invite(default_store, "ZZZZZZZZ")
        assert exc.value.payload["code"] == "INVITE_NOT_FOUND"

    def test_codes_match_case_insensitively(self, client):
        inv = invites.create_invite(default_store, school_id="sz_pilot", max_uses=1)
        res = _register(client, "02", inv["code"].lower())
        assert res.status_code == 200, res.text
        assert _invite_row(inv["code"]).used_count == 1


# ---------------------------------------------------------------------------
# 三种拒绝（服务层；黑盒形态在 test_auth_entry_hardening.py）
# ---------------------------------------------------------------------------


class TestRedeemRejections:
    def test_unknown_code_is_invalid(self):
        with get_session_factory()() as db:
            with pytest.raises(ServiceError) as exc:
                invites.redeem_invite(db, "ZZZZZZZZ")
        assert exc.value.payload["code"] == "INVALID_INVITE_CODE"

    def test_expired_code_is_expired(self):
        _mk_invite_row("TSTEXPI1", expires_in_days=-1)
        with get_session_factory()() as db:
            with pytest.raises(ServiceError) as exc:
                invites.redeem_invite(db, "tstexpi1")  # 大小写不敏感
        assert exc.value.payload["code"] == "INVITE_EXPIRED"

    def test_used_up_code_is_exhausted(self):
        _mk_invite_row("TSTUSED1", max_uses=3, used=3)
        with get_session_factory()() as db:
            with pytest.raises(ServiceError) as exc:
                invites.redeem_invite(db, "TSTUSED1")
        assert exc.value.payload["code"] == "INVITE_EXHAUSTED"


# ---------------------------------------------------------------------------
# 注册消费邀请码：落校、留痕、失败不烧名额
# ---------------------------------------------------------------------------


class TestRegistrationConsumesTheInvite:
    def test_user_lands_in_the_invites_school_with_invite_id(self, client):
        inv = invites.create_invite(default_store, school_id="mo_pilot", max_uses=3)
        res = _register(client, "03", inv["code"])
        assert res.status_code == 200, res.text
        assert res.json()["school_id"] == "mo_pilot", "学校来自邀请码，不来自请求"
        assert res.json()["role"] == "parent"
        assert res.json()["balance_seconds"] == 1200
        with get_session_factory()() as db:
            u = db.get(User, res.json()["user_id"])
            assert u.invite_id == inv["id"]
        assert _invite_row(inv["code"]).used_count == 1

    def test_failed_registration_never_burns_a_quota_slot(self, client):
        inv = invites.create_invite(default_store, school_id="sz_pilot", max_uses=2)
        assert _register(client, "04", inv["code"]).status_code == 200
        assert _invite_row(inv["code"]).used_count == 1

        dup = _register(client, "04", inv["code"], password="Other2026b")
        assert dup.status_code == 409
        assert dup.json()["detail"]["code"] == "PHONE_ALREADY_REGISTERED"
        assert _invite_row(inv["code"]).used_count == 1, "409 在核销前，不烧名额"

        weak = _register(client, "05", inv["code"], password="short1")
        assert weak.status_code == 400
        assert weak.json()["detail"]["code"] == "PASSWORD_TOO_WEAK"
        assert _invite_row(inv["code"]).used_count == 1, "弱密码不烧名额"

        second = _register(client, "05", inv["code"])  # 换号后名额 2 仍可用
        assert second.status_code == 200
        assert _invite_row(inv["code"]).used_count == 2

    def test_registration_never_backfills_passwords_onto_old_accounts(self, client):
        """注册只建新账号：OTP-only 老账号借注册补设密码的旧路径必须消失。"""
        otp_login = client.post(
            "/api/v1/auth/sms/verify",
            json={"phone_e164": f"{PHONE_BASE}06", "otp_code": "123456"},
        )
        assert otp_login.status_code == 200
        inv = invites.create_invite(default_store, school_id="sz_pilot", max_uses=5)
        res = _register(client, "06", inv["code"])
        assert res.status_code == 409
        assert res.json()["detail"]["code"] == "PHONE_ALREADY_REGISTERED"
        with get_session_factory()() as db:
            pw = db.scalar(
                select(UserIdentity).where(
                    UserIdentity.user_id == otp_login.json()["user_id"],
                    UserIdentity.provider == "password_hash",
                )
            )
            assert pw is None, "老账号不得被补设密码身份"
        assert _invite_row(inv["code"]).used_count == 0


# ---------------------------------------------------------------------------
# 第 8 步：后台邀请管理端点（仅运营）——生成、停用、列表（剩余/已用/谁用了）
# ---------------------------------------------------------------------------


class TestAdminInviteEndpoints:
    def test_ops_generates_lists_and_disables_via_api(self, client):
        """运营全流程：生成（带 created_by）→ 家长核销 → 列表看剩余/已用/谁用了 → 停用。"""
        _, ops_h = login_and_consent(client, phone="+861369900070", role="ops")
        created = client.post(
            "/api/v1/admin/invites",
            json={"school_id": "sz_pilot", "max_uses": 2, "ttl_days": 7},
            headers=ops_h,
        )
        assert created.status_code == 200, created.text
        invite = created.json()
        assert len(invite["code"]) == 8
        assert invite["status"] == "active"
        assert invite["created_by"], "生成人必须是当前运营的编号"

        reg = _register(client, "71", invite["code"])
        assert reg.status_code == 200, reg.text

        listing = client.get("/api/v1/admin/invites", headers=ops_h).json()
        row = next(i for i in listing["invites"] if i["code"] == invite["code"])
        assert row["used_count"] == 1
        assert row["remaining"] == 1
        assert row["redeemed_by"][0]["phone_masked"] == "+86****0071"
        assert "phone_e164" not in row["redeemed_by"][0], "谁用了也只给脱敏号码（S1）"

        disabled = client.post(f"/api/v1/admin/invites/{invite['code']}/disable", headers=ops_h)
        assert disabled.status_code == 200, disabled.text
        assert disabled.json()["status"] == "disabled"
        # 停用后该码不能再核销
        blocked = _register(client, "72", invite["code"])
        assert blocked.status_code == 400
        assert blocked.json()["detail"]["code"] == "INVITE_EXHAUSTED"

    def test_parent_cannot_manage_invites(self, client):
        _, parent_h = login_and_consent(client, phone="+861369900073")
        assert client.get("/api/v1/admin/invites", headers=parent_h).status_code == 403
        assert client.post("/api/v1/admin/invites", json={"school_id": "sz_pilot"}, headers=parent_h).status_code == 403
        assert client.post("/api/v1/admin/invites/X/disable", headers=parent_h).status_code == 403


# ---------------------------------------------------------------------------
# N3 (audit-day4): the member-cap check was an unlocked count-then-insert
# inside the redeem transaction — two registrations hitting the cap at the
# same moment could both read ``parents < cap`` and both insert. The fix
# fences the count behind a transaction-scoped advisory lock
# (``member_cap:{school_id}``), so the second registration necessarily
# re-reads the first one's committed row. This test makes the race visible
# deterministically with a Barrier seam: both registrations READ before
# either INSERTS, so the unlocked code must oversubscribe.
# ---------------------------------------------------------------------------


class TestMemberCapConcurrency:
    def test_member_cap_concurrent_registrations_yield_one(self, client, monkeypatch):
        from concurrent.futures import ThreadPoolExecutor

        from minna.domains.admin_users import service as admin_users_service

        # Two ACTIVE codes for the same school (create_invite would retire
        # the first, so the rows are minted directly).
        _mk_invite_row("CAPCONA01", school_id="sz_pilot", max_uses=1)
        _mk_invite_row("CAPCONB01", school_id="sz_pilot", max_uses=1)
        db_execute("UPDATE schools SET member_cap = 1 WHERE id = 'sz_pilot'")
        try:
            real_count = admin_users_service._count_school_parents
            both_counted = threading.Barrier(2)

            def counted_together(db, school_id):
                parents = real_count(db, school_id)  # both read the OLD count first
                try:
                    both_counted.wait(timeout=10)  # neither inserts before both have looked
                except threading.BrokenBarrierError:
                    # Post-fix, the loser serialises behind the winner on the
                    # advisory lock and never reaches the fence — expected.
                    pass
                return parents

            monkeypatch.setattr(
                admin_users_service, "_count_school_parents", counted_together
            )

            def register(suffix: str, code: str):
                return _register(client, suffix, code)

            with ThreadPoolExecutor(max_workers=2) as pool:
                futures = [
                    pool.submit(register, "81", "CAPCONA01"),
                    pool.submit(register, "82", "CAPCONB01"),
                ]
                responses = [f.result(timeout=30) for f in futures]

            statuses = sorted(r.status_code for r in responses)
            assert statuses == [200, 403], [r.text for r in responses]
            refused = next(r for r in responses if r.status_code == 403)
            assert refused.json()["detail"]["code"] == "PILOT_MEMBER_CAP_REACHED"
        finally:
            db_execute("UPDATE schools SET member_cap = NULL WHERE id = 'sz_pilot'")

        # Exactly one parent landed at the cap ...
        assert (
            db_scalar(
                "SELECT count(*) FROM users "
                "WHERE school_id = 'sz_pilot' AND role = 'parent'"
            )
            == 1
        )
        # ... and the blocked registration did not burn its code: exactly one
        # invite shows used_count 1 (the winner), the other stayed at 0 (the
        # rejected transaction rolled its redeem back), both still active
        # with their full remaining quota — the state stays consistent no
        # matter which thread won the race.
        row_a, row_b = _invite_row("CAPCONA01"), _invite_row("CAPCONB01")
        assert sorted([row_a.used_count, row_b.used_count]) == [0, 1]
        assert row_a.status == "active" and row_b.status == "active"
