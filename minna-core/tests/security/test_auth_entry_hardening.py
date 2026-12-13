"""A9 regression suite: the five auth-entry hardening behaviours (WP2 step 2).

Spec A9 (``intent/milestone-1-alignment/spec.md``): 自选角色被拒、非家长走验证码
被拒、连错 5 次后被拒、无效/过期/用完的邀请码被拒、并发核销不超用。故意去掉
修复时这些测试必须失败。

Written *before* the fixes (plan step 2), so on the step-1 baseline every case
here is red:

- role/school bypass and OTP-parent-only cases fail because the endpoints
  still trust the request;
- failure-counter cases fail because ``shared/login_throttle`` has no counting
  logic yet (step 4);
- invite-code cases fail because ``school_invites`` and the invite-driven
  registration do not exist yet (step 6).
"""
from __future__ import annotations

import asyncio

import httpx
from fastapi.testclient import TestClient
from sqlalchemy import select

from minna.db.models import UserIdentity
from minna.db.session import get_session_factory
from tests.conftest import fixture_password, login_and_consent, seed_account
from tests.db_helpers import db_rows

FIXED_OTP = "123456"

# Phones are unique to this file so a failure never bleeds into other suites.
PHONE_ROLE = "+8619910000001"
PHONE_SCHOOL = "+8619910000002"
PHONE_OTP_STAFF = "+8619910000003"
PHONE_LOCK = "+8619910000004"
PHONE_SHORT_PW = "+8619910000005"
PHONE_RESET = "+8619910000006"
PHONE_LEGACY_PW = "+8619910000007"
PHONE_STRENGTH = "+8619910000008"
PHONE_INV_INVALID = "+8619910000011"
PHONE_INV_EXPIRED = "+8619910000012"
PHONE_INV_EXHAUSTED = "+8619910000013"
PHONE_INV_CONCURRENT = "+8619910000014"


def _password_login(client: TestClient, account: str, password: str):
    return client.post(
        "/api/v1/auth/password/login",
        json={"account": account, "password": password},
    )


def _sms_verify(client: TestClient, phone: str, **extra):
    payload = {"phone_e164": phone, "otp_code": FIXED_OTP}
    payload.update(extra)
    return client.post("/api/v1/auth/sms/verify", json=payload)


def _register(client: TestClient, phone: str, invite_code: str):
    """Target-shape registration (step 6): phone + password + invite code.

    No OTP field on purpose — the invite code replaces the fixed dev code as
    the proof-of-school, and the old request shape must stop working.
    """
    return client.post(
        "/api/v1/auth/register",
        json={"phone": phone, "password": "Invitee2026a", "invite_code": invite_code},
    )


def _mk_invite(code: str, *, school_id: str = "sz_pilot", max_uses: int = 5,
               used: int = 0, status: str = "active", expires_in_days: int | None = 30) -> None:
    """Insert a school_invites row straight into the DB (step-6 schema).

    ``expires_in_days`` may be negative (already expired) or ``None`` (never
    expires) so the rejection cases can shape their fixtures precisely.
    """
    from datetime import datetime, timedelta, timezone

    from minna.db.models import SchoolInvite
    from minna.db.session import get_session_factory

    expires_at = (
        datetime.now(timezone.utc) + timedelta(days=expires_in_days)
        if expires_in_days is not None
        else None
    )
    with get_session_factory()() as db:
        db.add(
            SchoolInvite(
                id=f"inv-test-{code}",
                school_id=school_id,
                code=code,
                max_uses=max_uses,
                used_count=used,
                expires_at=expires_at,
                status=status,
            )
        )
        db.commit()


# ---------------------------------------------------------------------------
# A9-1 自选角色被拒：请求里的 role / school_id 不再生效
# ---------------------------------------------------------------------------


def test_sms_verify_cannot_pick_a_role(client):
    """A fresh phone always lands as parent; role in the request is dead."""
    res = _sms_verify(client, PHONE_ROLE, role="ops")
    assert res.status_code == 200, res.text
    assert res.json()["role"] == "parent"
    rows = db_rows("users", where="phone_e164 = :p", params={"p": PHONE_ROLE})
    assert rows and rows[0]["role"] == "parent", "库里的角色必须还是 parent"


def test_sms_verify_cannot_pick_school_id(client):
    """A fresh phone lands in the default pilot school, not a chosen one."""
    res = _sms_verify(client, PHONE_SCHOOL, school_id="mo_pilot")
    assert res.status_code == 200, res.text
    assert res.json()["school_id"] == "sz_pilot"
    rows = db_rows("users", where="phone_e164 = :p", params={"p": PHONE_SCHOOL})
    assert rows and rows[0]["school_id"] == "sz_pilot"


def test_sms_verify_rejects_existing_non_parent_account(client):
    """验证码只对家长有效：已有员工角色账号用验证码登录必须被拒。"""
    seed_account(PHONE_OTP_STAFF, role="ops")
    res = _sms_verify(client, PHONE_OTP_STAFF)
    assert res.status_code == 403, f"非家长走验证码必须 403，实际 {res.status_code}"
    assert res.json()["detail"]["code"] == "OTP_PARENT_ONLY"


# ---------------------------------------------------------------------------
# A9-3 连错 5 次后被拒（失败计数，第 4 步落地）
# ---------------------------------------------------------------------------


def test_five_wrong_passwords_lock_then_429(client):
    """10 分钟窗口内第 5 次失败后锁定，第 6 次起 429 TOO_MANY_ATTEMPTS。"""
    seed_account(PHONE_LOCK, role="ops")
    for _ in range(5):
        res = _password_login(client, PHONE_LOCK, "TotallyWrong1")
        assert res.status_code == 401, "锁定前失败一律 401"
    res6 = _password_login(client, PHONE_LOCK, fixture_password("ops"))
    assert res6.status_code == 429, f"第 6 次必须 429，实际 {res6.status_code} {res6.text}"
    assert res6.json()["detail"]["code"] == "TOO_MANY_ATTEMPTS"


def test_short_wrong_passwords_count_as_auth_failures(client):
    """G-3：不足最低位数的错密码也按认证失败处理并计数，不回 PASSWORD_TOO_SHORT。"""
    seed_account(PHONE_SHORT_PW, role="ops")
    for i in range(5):
        res = _password_login(client, PHONE_SHORT_PW, f"ab{i}")  # 3 位，低于任何规则
        assert res.status_code == 401
        assert res.json()["detail"]["code"] == "INVALID_CREDENTIALS", res.text
    res6 = _password_login(client, PHONE_SHORT_PW, fixture_password("ops"))
    assert res6.status_code == 429, "短密码连击同样要把账号打进锁定"


def test_successful_login_resets_the_counter(client):
    """成功登录清零失败计数（G-4 同款钩子；锁定计数器的模块契约）。

    黑盒上「无计数器」与「有计数器且清零」同输出，所以这里直接锁定
    ``login_throttle`` 的可观察状态：失败在记、成功归零、新一轮重新累计。
    计数键是账号解析出的用户编号（plan 第 7 节：手机号/用户名同桶）。
    """
    from minna.shared import login_throttle

    uid = seed_account(PHONE_RESET, role="ops")
    for _ in range(3):
        assert _password_login(client, PHONE_RESET, "TotallyWrong1").status_code == 401
    assert login_throttle.failure_count(uid) == 3
    assert _password_login(client, PHONE_RESET, fixture_password("ops")).status_code == 200
    assert login_throttle.failure_count(uid) == 0, "成功登录必须清零"
    for _ in range(5):
        assert _password_login(client, PHONE_RESET, "TotallyWrong1").status_code == 401
    assert login_throttle.failure_count(uid) == 5, "清零后重新累计，不得继承旧计数"


# ---------------------------------------------------------------------------
# 第 5 步（G-3 另一半）：密码规则只管新密码，验证侧永不套规则
# ---------------------------------------------------------------------------


def test_registration_rejects_weak_new_passwords(client):
    """< 8 位、纯字母、纯数字一律 400 PASSWORD_TOO_WEAK，强度门在核销邀请码之前。"""
    cases = ["Short1a", "allletters", "12345678", "abc123"]
    for i, password in enumerate(cases):
        res = client.post(
            "/api/v1/auth/register",
            json={"phone": f"+86199100000{i}", "password": password, "invite_code": "ZZZZZZZZ"},
        )
        assert res.status_code == 400, (password, res.text)
        assert res.json()["detail"]["code"] == "PASSWORD_TOO_WEAK"
        assert "min_length" in res.json()["detail"]


def test_legacy_short_password_still_logs_in(client):
    """规则只管新密码：规则生效前设置的短密码照常通过验证登录。"""
    from minna.domains.admin_users import service as admin_service

    uid = seed_account(PHONE_LEGACY_PW, role="parent")
    legacy = "ab1"  # 3 位，达不到任何新规则
    digest = admin_service._pbkdf2(legacy, "legacy-salt")
    with get_session_factory()() as db:
        ident = db.scalar(
            select(UserIdentity).where(
                UserIdentity.user_id == uid,
                UserIdentity.provider == "password_hash",
            )
        )
        assert ident is not None
        ident.provider_uid = f"{uid}:{digest}"
        db.commit()
    res = _password_login(client, PHONE_LEGACY_PW, legacy)
    assert res.status_code == 200, f"旧短密码必须还能登录，实际 {res.status_code} {res.text}"


def test_admin_reset_enforces_strength_and_clears_lockout(client):
    """运营重置密码走同一条强度规则；重置成功顺手清掉失败计数（G-4）。"""
    from minna.shared import login_throttle

    uid, ops_headers = login_and_consent(client, phone="+8613800139099", role="ops")
    target = seed_account(PHONE_STRENGTH, role="parent")
    for _ in range(3):
        assert _password_login(client, PHONE_STRENGTH, "TotallyWrong1").status_code == 401
    assert login_throttle.failure_count(target) == 3

    weak = client.post(
        f"/api/v1/admin/users/{target}/reset-password",
        json={"new_password": "weakpass"},
        headers=ops_headers,
    )
    assert weak.status_code == 400, weak.text
    assert weak.json()["detail"]["code"] == "PASSWORD_TOO_WEAK"
    assert login_throttle.failure_count(target) == 3, "被拒绝的重置不清计数"

    ok = client.post(
        f"/api/v1/admin/users/{target}/reset-password",
        json={"new_password": "FreshPass2026"},
        headers=ops_headers,
    )
    assert ok.status_code == 200, ok.text
    assert login_throttle.failure_count(target) == 0, "重置成功必须清零（G-4）"
    res = _password_login(client, PHONE_STRENGTH, "FreshPass2026")
    assert res.status_code == 200, res.text


# ---------------------------------------------------------------------------
# A9-4 无效/过期/用完的邀请码被拒（第 6 步落地）
# ---------------------------------------------------------------------------


def test_invalid_invite_code_rejected(client):
    res = _register(client, PHONE_INV_INVALID, "ZZZZZZZZ")
    assert res.status_code == 400, f"无效码必须 400，实际 {res.status_code} {res.text}"
    assert res.json()["detail"]["code"] == "INVALID_INVITE_CODE"


def test_expired_invite_code_rejected(client):
    _mk_invite("EXPIRED1", expires_in_days=-1)
    res = _register(client, PHONE_INV_EXPIRED, "EXPIRED1")
    assert res.status_code == 400, f"过期码必须 400，实际 {res.status_code} {res.text}"
    assert res.json()["detail"]["code"] == "INVITE_EXPIRED"


def test_exhausted_invite_code_rejected(client):
    _mk_invite("USEDUP01", max_uses=5, used=5)
    res = _register(client, PHONE_INV_EXHAUSTED, "USEDUP01")
    assert res.status_code == 400, f"用完的码必须 400，实际 {res.status_code} {res.text}"
    assert res.json()["detail"]["code"] == "INVITE_EXHAUSTED"


# ---------------------------------------------------------------------------
# A9-5 并发核销不超用（第 6 步落地；口径同 plan：20 并发抢最后 1 个名额恰 1 个成功）
# ---------------------------------------------------------------------------


def test_concurrent_redeem_never_oversubscribes(client):
    from minna.api.app import create_app

    _mk_invite("LASTUSE1", max_uses=5, used=4)  # 只剩 1 个名额

    async def _scenario():
        transport = httpx.ASGITransport(app=create_app())
        codes: list[int] = []
        bodies: list[dict] = []
        async with httpx.AsyncClient(transport=transport, base_url="http://asgi-test") as ac:
            responses = await asyncio.gather(
                *[
                    ac.post(
                        "/api/v1/auth/register",
                        json={
                            "phone": f"+86199100002{i:02d}",
                            "password": "Invitee2026a",
                            "invite_code": "LASTUSE1",
                        },
                    )
                    for i in range(20)
                ]
            )
            for r in responses:
                codes.append(r.status_code)
                try:
                    bodies.append(r.json())
                except ValueError:  # pragma: no cover - shape guard
                    bodies.append({})
        return codes, bodies

    codes, bodies = asyncio.run(_scenario())
    ok = [i for i, c in enumerate(codes) if c == 200]
    assert len(ok) == 1, f"恰 1 个注册成功，实际 {codes}"
    exhausted = [b for b in bodies if b.get("detail", {}).get("code") == "INVITE_EXHAUSTED"]
    assert len(exhausted) == 19, f"其余 19 个必须 INVITE_EXHAUSTED，实际 {bodies}"
    row = db_rows("school_invites", where="code = :c", params={"c": "LASTUSE1"})
    assert row and int(row[0]["used_count"]) == 5, "已用计数必须停在可用人次上"
