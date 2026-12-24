"""Password auth & Admin User Management service (PostgreSQL backend).

Uses PBKDF2-HMAC-SHA256 salted password hashes stored in ``user_identities``
(provider='password_hash') so the credential lives next to every other
identity the account owns.
"""
from __future__ import annotations

import hashlib
import hmac
import os
import re
import secrets
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError

from minna.db.models import ConsentRecord, MinuteLedger, SchoolInvite, User, UserIdentity
from minna.db.session import get_session_factory
from minna.domains.admin_users import invites
from minna.domains.auth_consent import service as auth_service
from minna.shared import login_throttle
from minna.shared.contracts import CURRENT_CONSENT_VERSION, UserRole
from minna.shared.ledger import resolve_balance_seconds
from minna.shared.store import StateStore, new_id, utc_now_iso

DEFAULT_ADMIN_USERNAME = "admin"
DEFAULT_ADMIN_PHONE = "+8613800000000"
DEFAULT_SCHOOL_ID = "sz_pilot"

# FR-006 / D-13: the seeded accounts (including the ops admin) are a switch.
# Default stays ON so the pilot keeps working before a real admin password is
# provisioned; production sets ``MINNA_DEFAULT_ACCOUNTS_ENABLED=false`` once a
# real admin exists. The FR-007 redline check verifies the switch in prod.
DEFAULT_ACCOUNTS_ENABLED_ENV = "MINNA_DEFAULT_ACCOUNTS_ENABLED"
_FALSEY = frozenset({"0", "false", "off", "no"})


def default_accounts_enabled() -> bool:
    """WP2 step 7 (A10): production never seeds the pilot accounts.

    The env switch only governs dev/test/staging; in production the first ops
    and reviewer accounts come from ``scripts/bootstrap_staff.py`` instead.
    Accounts that already exist in the database are untouched either way —
    retiring the seeded accounts is the go-live switch (G-10), not this.
    """
    if auth_service.is_production_env():
        return False
    return os.environ.get(DEFAULT_ACCOUNTS_ENABLED_ENV, "").strip().lower() not in _FALSEY

# Spec 14 T1.1: the four open-the-box pilot accounts. Passwords are PBKDF2
# hashed before touching any store and never logged. ``parent`` / ``vip`` are
# reachable by username, bare 11-digit phone and full E.164 alike because every
# login entry point routes through ``normalize_phone_or_account``.
VIP_PLAN_TITLE = "早上起床和孩子玩猜动物叫声小游戏"
VIP_PLAN_DETAIL = (
    "明早先不催洗漱：闹钟响后陪孩子玩 3 分钟猜动物叫声游戏，家长先学一声猫叫或狗叫让孩子猜，"
    "猜对就换孩子出题。目标是让起床从对抗变成一天里第一个游戏时间，坚持一周后回看效果。"
)
VIP_REPORTS: tuple[dict[str, str], ...] = (
    {
        "summary_zh": (
            "上次聊到孩子早上起床磨蹭、一催就发脾气。我们一起试了「先游戏再出门」的做法，"
            "你观察到孩子被猜动物游戏吸引后配合度明显变好，决定这周继续坚持。"
        ),
        "core_concern": "早起拖拉与起床气",
        "empathy_affirmation": "你连续几天顶住迟到压力坚持用游戏叫醒，这份耐心孩子都感受到了。",
        "next_step_try": "明早把闹钟拨早 10 分钟，先玩 3 分钟猜动物游戏再进入洗漱流程。",
        "style_reasons": ["聚焦单一可执行步骤", "先共情再给建议"],
    },
    {
        "summary_zh": (
            "这次回访问候聊到约定时间收平板就大哭摔东西。我们一致同意规矩要温和而坚定，"
            "你决定和孩子一起商量一份屏幕约定，让孩子参与定规矩而不是被动接受。"
        ),
        "core_concern": "电子产品收放冲突",
        "empathy_affirmation": "在孩子的眼泪和哭闹面前你还稳得住底线，这份坚定正是孩子需要的安全感。",
        "next_step_try": "今晚和孩子共签《电子屏幕温和约定卡》贴在客厅，执行一周后回来看看效果。",
        "style_reasons": ["把冲突转成共同约定", "给出可验证的一周练习"],
    },
)


def _default_account_specs() -> tuple[dict[str, str], ...]:
    return (
        {
            "username": "parent",
            "phone": "+8613800138000",
            "password": "Minna2026!",
            "role": UserRole.PARENT.value,
        },
        {
            "username": "vip",
            "phone": "+8613900139000",
            "password": "Minna2026!",
            "role": UserRole.PARENT.value,
        },
        {
            "username": DEFAULT_ADMIN_USERNAME,
            "phone": DEFAULT_ADMIN_PHONE,
            "password": _default_admin_password(),
            "role": UserRole.OPS.value,
        },
        {
            "username": "reviewer",
            "phone": "+8613800000001",
            "password": "MinnaReview2026!",
            "role": UserRole.REVIEWER.value,
        },
    )


def _default_admin_password() -> str:
    return os.environ.get("MINNA_DEFAULT_ADMIN_PASSWORD", "MinnaAdmin2026!").strip()


def _pbkdf2(raw_password: str, salt: str) -> str:
    dk = hashlib.pbkdf2_hmac("sha256", raw_password.encode("utf-8"), salt.encode("utf-8"), 120_000)
    return f"pbkdf2_sha256${salt}${dk.hex()}"


def validate_password_strength(raw_password: str) -> None:
    """WP2 step 5: new passwords need >= 8 chars with a letter and a digit.

    Applies only where a password is *set* (registration, admin reset,
    self-service change). Verification never re-runs this — accounts whose
    legacy password predates the rule keep working (plan 第 7 节).
    """
    if (
        len(raw_password) < 8
        or not re.search(r"[A-Za-z]", raw_password)
        or not re.search(r"\d", raw_password)
    ):
        raise auth_service.ServiceError(400, "PASSWORD_TOO_WEAK", min_length=8)


def hash_password(raw_password: str, salt: str | None = None) -> str:
    """Return ``pbkdf2_sha256$<salt>$<hex>`` salted password digest.

    Policy (WP2 step 5 / G-3 boundary): *setting* a password enforces the
    strength rule; *verifying* one never does — see ``verify_password``.
    """
    validate_password_strength(raw_password)
    return _pbkdf2(raw_password, salt or secrets.token_hex(16))


def verify_password(raw_password: str, stored_hash: str) -> bool:
    parts = stored_hash.split("$")
    if len(parts) != 3 or parts[0] != "pbkdf2_sha256":
        return False
    # G-3: verification applies no length policy, so a short *wrong* guess is
    # just a failed comparison (the caller counts it as an auth failure)
    # instead of a 400 that leaks the policy and skips the counter.
    return hmac.compare_digest(_pbkdf2(raw_password, parts[1]), stored_hash)


def ensure_default_accounts(store: StateStore) -> list[dict[str, Any]]:
    """Idempotently seed the four open-the-box pilot accounts (Spec 14 T1.1).

    Per-account contract:
    - exists *and* holds a password identity -> left completely untouched, so a
      password changed via /admin never gets reset by a restart;
    - exists without a password (e.g. created by an OTP login earlier) -> only
      the missing username alias / default password identity is backfilled;
    - missing -> created fresh with PBKDF2 password, consent pre-accepted for
      parent roles, and the demo balance/plan/report presets applied once.

    Returns all four ensured accounts (as plain dicts).
    """
    if not default_accounts_enabled():
        return []

    fresh: list[tuple[str, str, dict[str, str]]] = []  # (user_id, school_id, spec)
    all_ids: list[tuple[str, str, dict[str, str]]] = []
    with get_session_factory()() as db:
        for spec in _default_account_specs():
            user_id, school_id, created = _ensure_account_pg(db, spec)
            all_ids.append((user_id, school_id, spec))
            if created:
                fresh.append((user_id, school_id, spec))
        db.commit()
    for user_id, school_id, spec in fresh:
        _apply_account_preset(user_id, school_id, spec)
    return [_pg_account_summary(user_id, school_id, spec) for user_id, school_id, spec in all_ids]


def _pg_account_summary(user_id: str, school_id: str, spec: dict[str, str]) -> dict[str, Any]:
    return {
        "id": user_id,
        "school_id": school_id,
        "phone_e164": spec["phone"],
        "role": spec["role"],
        "username": spec["username"],
    }


def bootstrap_staff_from_env() -> list[dict[str, str]]:
    """Create the first ops and first reviewer accounts from env (WP2 step 7).

    ``MINNA_BOOTSTRAP_OPS_PHONE`` / ``MINNA_BOOTSTRAP_OPS_PASSWORD`` and
    ``MINNA_BOOTSTRAP_REVIEWER_PHONE`` / ``MINNA_BOOTSTRAP_REVIEWER_PASSWORD``;
    a missing variable is prompted for interactively. Idempotent: an existing
    phone keeps its role and school untouched and only gets (re-)pinned to the
    submitted password. Output prints ids and roles only — never a password.
    """
    import getpass

    specs = (
        ("ops", "MINNA_BOOTSTRAP_OPS_PHONE", "MINNA_BOOTSTRAP_OPS_PASSWORD", UserRole.OPS),
        ("reviewer", "MINNA_BOOTSTRAP_REVIEWER_PHONE", "MINNA_BOOTSTRAP_REVIEWER_PASSWORD", UserRole.REVIEWER),
    )
    out: list[dict[str, str]] = []
    for label, phone_env, password_env, role in specs:
        phone = os.environ.get(phone_env, "").strip()
        password = os.environ.get(password_env, "")
        if not phone:
            phone = input(f"[bootstrap] {label} 手机号 (E.164, 例如 +8613800000000): ").strip()
        if not password:
            password = getpass.getpass(f"[bootstrap] {label} 密码 (≥8 位，含字母和数字): ")
        validate_password_strength(password)
        uid = _bootstrap_account(phone, password, role)
        out.append({"id": uid, "role": role.value, "phone_e164": phone})
        print(f"[bootstrap] {label}: {uid} ({role.value})")
    return out


def _bootstrap_account(phone: str, password: str, role: UserRole) -> str:
    """Idempotently point the phone's account at ``role`` with the given password."""
    normalized = auth_service.normalize_phone_or_account(phone)
    if not auth_service.is_valid_e164(normalized):
        raise auth_service.ServiceError(400, "INVALID_PHONE_FORMAT", phone=normalized)
    with get_session_factory()() as db:
        u = db.scalar(select(User).where(User.phone_e164 == normalized))
        if u is None:
            uid = new_id("usr")
            school_id = DEFAULT_SCHOOL_ID
            db.add(
                User(
                    id=uid,
                    school_id=school_id,
                    phone_e164=normalized,
                    role=role.value,
                    consent_version=None,
                    status="active",
                )
            )
            db.add(
                UserIdentity(
                    id=new_id("ide"),
                    school_id=school_id,
                    user_id=uid,
                    provider="phone",
                    provider_uid=normalized,
                )
            )
        else:
            uid = u.id
            school_id = u.school_id
            if u.role not in (role.value,):
                u.role = role.value
        ident = db.scalar(
            select(UserIdentity).where(
                UserIdentity.user_id == uid,
                UserIdentity.provider == "password_hash",
            )
        )
        pw_hash = hash_password(password)
        if ident:
            ident.provider_uid = f"{uid}:{pw_hash}"
        else:
            db.add(
                UserIdentity(
                    id=new_id("idn"),
                    school_id=school_id,
                    user_id=uid,
                    provider="password_hash",
                    provider_uid=f"{uid}:{pw_hash}",
                )
            )
        db.commit()
    return uid


def _ensure_account_pg(
    db, spec: dict[str, str]
) -> tuple[str, str, bool]:
    """Single-account seeding inside an open transaction; returns (uid, school_id, created)."""
    username, phone, role = spec["username"], spec["phone"], spec["role"]
    ident = db.scalar(
        select(UserIdentity).where(
            UserIdentity.provider == "username",
            UserIdentity.provider_uid == username,
        )
    )
    if ident:
        u = db.get(User, ident.user_id)
        if u:
            _backfill_password_identity_pg(db, u.id, spec["password"])
            return u.id, u.school_id, False
    u = db.scalar(select(User).where(User.phone_e164 == phone))
    if u:
        _backfill_password_identity_pg(db, u.id, spec["password"])
        has_alias = db.scalar(
            select(UserIdentity.id).where(
                UserIdentity.provider == "username",
                UserIdentity.provider_uid == username,
            )
        )
        if has_alias is None:
            db.add(
                UserIdentity(
                    id=new_id("ide"),
                    school_id=u.school_id,
                    user_id=u.id,
                    provider="username",
                    provider_uid=username,
                )
            )
            db.flush()
        return u.id, u.school_id, False

    uid = new_id("usr")
    is_parent = role == UserRole.PARENT.value
    u = User(
        id=uid,
        school_id=DEFAULT_SCHOOL_ID,
        phone_e164=phone,
        role=role,
        consent_version=CURRENT_CONSENT_VERSION if is_parent else None,
        status="active",
    )
    db.add(u)
    db.flush()
    for provider, provider_uid in (
        ("phone", phone),
        ("username", username),
    ):
        db.add(
            UserIdentity(
                id=new_id("ide"),
                school_id=DEFAULT_SCHOOL_ID,
                user_id=uid,
                provider=provider,
                provider_uid=provider_uid,
            )
        )
    db.add(
        UserIdentity(
            id=new_id("ide"),
            school_id=DEFAULT_SCHOOL_ID,
            user_id=uid,
            provider="password_hash",
            provider_uid=f"{uid}:{hash_password(spec['password'])}",
        )
    )
    if is_parent:
        db.add(
            ConsentRecord(
                id=new_id("cst"),
                school_id=DEFAULT_SCHOOL_ID,
                user_id=uid,
                policy_version=CURRENT_CONSENT_VERSION,
                action="accepted",
            )
        )
    db.flush()
    return uid, DEFAULT_SCHOOL_ID, True


def _backfill_password_identity_pg(db, user_id: str, password: str) -> None:
    """Add the default password identity only when the user has none at all."""
    existing = db.scalar(
        select(UserIdentity).where(
            UserIdentity.user_id == user_id,
            UserIdentity.provider == "password_hash",
        )
    )
    if existing:
        return  # keep whatever password the account already uses
    db.add(
        UserIdentity(
            id=new_id("ide"),
            user_id=user_id,
            provider="password_hash",
            provider_uid=f"{user_id}:{hash_password(password)}",
        )
    )
    db.flush()


def _apply_account_preset(user_id: str, school_id: str, spec: dict[str, str]) -> None:
    """Grant the one-off demo presets of a freshly created pilot account.

    Balances ride the standard ``grant:{uid}:initial`` idempotency key so a
    later OTP login on the same phone can never double-grant. ``vip`` carries
    the returning-parent demo kit: 960s balance, one saved action plan and two
    historical summary reports, all inside the real plan/report data model.
    """
    username = spec.get("username", "")
    if username == "vip":
        _seed_vip_balance(user_id, school_id)
        _seed_vip_history(user_id, school_id)
    elif spec.get("role") == UserRole.PARENT.value:
        _seed_parent_balance(user_id, school_id)


def _seed_parent_balance(user_id: str, school_id: str) -> None:
    """Idempotent 1200s (20 min) welcome grant, identical to the signup grant."""
    from minna.domains.auth_consent.service import _grant_initial_minutes_pg

    with get_session_factory()() as db:
        _grant_initial_minutes_pg(db, user_id, school_id)
        db.commit()


def _seed_vip_balance(user_id: str, school_id: str) -> None:
    """Idempotent 960s (16 min) returning-parent demo balance."""
    delta_seconds = 960
    with get_session_factory()() as db:
        exists = db.scalar(
            select(MinuteLedger.id).where(
                MinuteLedger.idempotency_key == f"grant:{user_id}:initial"
            )
        )
        if exists is not None:
            return
        db.add(
            MinuteLedger(
                id=new_id("ldg"),
                school_id=school_id,
                user_id=user_id,
                delta_seconds=delta_seconds,
                balance_after_seconds=delta_seconds,
                event_type="monthly_grant",
                ref_id="seed_vip_balance",
                idempotency_key=f"grant:{user_id}:initial",
            )
        )
        db.commit()


def _seed_vip_history(user_id: str, school_id: str) -> None:
    """Seed the saved action plan + two summary reports once (real models)."""
    from minna.domains.plans_reports import service as plans_service

    if not plans_service.list_plans(user_id):
        plans_service.create_plan(
            user_id=user_id,
            school_id=school_id,
            session_id=None,
            title=VIP_PLAN_TITLE,
            detail=VIP_PLAN_DETAIL,
        )
    if plans_service.list_reports(user_id):
        return
    for payload in VIP_REPORTS:
        report = plans_service.create_report(
            user_id=user_id,
            school_id=school_id,
            session_id=None,
        )
        plans_service.finish_report(
            report["id"],
            status="ready",
            payload=dict(payload),
            style_check_passed=True,
        )


def _user_to_dict(u: User) -> dict[str, Any]:
    return {
        "id": u.id,
        "school_id": u.school_id,
        "phone_e164": u.phone_e164,
        "role": u.role,
        "status": u.status,
        "consent_version": getattr(u, "consent_version", None),
        "created_at": u.created_at.isoformat() if u.created_at else utc_now_iso(),
    }


def set_user_password(store: StateStore, user_id: str, new_password: str) -> None:
    pw_hash = hash_password(new_password)
    with get_session_factory()() as db:
        u = db.get(User, user_id)
        if not u:
            raise auth_service.ServiceError(404, "USER_NOT_FOUND")
        ident = db.scalar(
            select(UserIdentity).where(
                UserIdentity.user_id == user_id,
                UserIdentity.provider == "password_hash",
            )
        )
        if ident:
            ident.provider_uid = f"{user_id}:{pw_hash}"
        else:
            db.add(
                UserIdentity(
                    id=new_id("idn"),
                    user_id=user_id,
                    provider="password_hash",
                    provider_uid=f"{user_id}:{pw_hash}",
                )
            )
        db.commit()
    # G-4: a password reset (ops reset or parent self-service) releases a
    # locked-out counter so the account holder can sign in immediately.
    login_throttle.reset_attempts(user_id)


def authenticate_password(store: StateStore, account: str, password: str) -> dict[str, Any]:
    """Authenticate by phone_e164 OR pilot username + password (Spec 14 T1.2).

    The account string is normalised first so bare ``13800138000``, ``91234567``
    with ``+852`` selected, spaces/dashes and plain usernames all resolve to the
    same canonical identity as their ``+``-prefixed form.

    WP2 step 3 (G-2): production signs in by phone + password only — a
    non-E.164 account string (a username) is rejected there. Dev and test
    environments keep the username alias for the pilot accounts.

    WP2 step 4 (A9-3): a shared failure counter guards the entry. When the
    submitted account resolves to a user the counter keys by user id (so the
    phone and the username alias hit the same bucket), otherwise by the
    normalised account string. The 5th failure inside the 10-minute window
    locks the account; from the 6th attempt on the answer is ``429
    TOO_MANY_ATTEMPTS`` before the password is even compared. A successful
    login clears the counter.
    """
    acct = auth_service.normalize_phone_or_account(account)
    if auth_service.is_production_env() and not auth_service.is_valid_e164(acct):
        raise auth_service.ServiceError(400, "USERNAME_LOGIN_DISABLED")
    with get_session_factory()() as db:
        u = db.scalar(select(User).where(User.phone_e164 == acct))
        if not u:
            ident = db.scalar(
                select(UserIdentity).where(
                    UserIdentity.provider == "username",
                    UserIdentity.provider_uid == acct,
                )
            )
            if ident:
                u = db.get(User, ident.user_id)
        throttle_key = u.id if u is not None else acct
        if login_throttle.is_locked(throttle_key):
            raise auth_service.ServiceError(429, "TOO_MANY_ATTEMPTS")
        if not u:
            login_throttle.record_failure(throttle_key)
            raise auth_service.ServiceError(401, "INVALID_CREDENTIALS")
        if u.status != "active":
            raise auth_service.ServiceError(403, "ACCOUNT_SUSPENDED")
        pw_row = db.scalar(
            select(UserIdentity).where(
                UserIdentity.user_id == u.id,
                UserIdentity.provider == "password_hash",
            )
        )
        if not pw_row or ":" not in pw_row.provider_uid:
            login_throttle.record_failure(throttle_key)
            raise auth_service.ServiceError(401, "INVALID_CREDENTIALS")
        stored_hash = pw_row.provider_uid.split(":", 1)[1]
        if not verify_password(password, stored_hash):
            login_throttle.record_failure(throttle_key)
            raise auth_service.ServiceError(401, "INVALID_CREDENTIALS")
        login_throttle.reset_attempts(throttle_key)
        return _user_to_dict(u)


def list_users(
    store: StateStore,
    *,
    q: str = "",
    role: str = "",
    school_id: str = "",
    status: str = "",
    reveal: bool = False,
) -> list[dict[str, Any]]:
    """Backoffice user list (S1): masked phones by default.

    ``reveal=True`` adds the full E.164 next to the mask — the router only
    passes it for ops accounts, so reviewers always read masked numbers.
    """
    q_low = q.strip().lower()
    with get_session_factory()() as db:
        rows = [_user_to_dict(u) for u in db.scalars(select(User)).all()]

    out: list[dict[str, Any]] = []
    for u in rows:
        if role and u.get("role") != role:
            continue
        if school_id and u.get("school_id") != school_id:
            continue
        if status and u.get("status") != status:
            continue
        if q_low and q_low not in (u.get("phone_e164") or "").lower() and q_low not in u["id"].lower():
            continue
        item = {
            "id": u["id"],
            "phone_masked": auth_service.mask_phone_e164(u.get("phone_e164")),
            "school_id": u["school_id"],
            "role": u["role"],
            "status": u["status"],
            "balance_seconds": resolve_balance_seconds(u["id"], store),
            "created_at": u.get("created_at", ""),
        }
        if reveal:
            item["phone_e164"] = u.get("phone_e164")
        out.append(item)
    return out


def update_user(
    store: StateStore,
    user_id: str,
    *,
    role: str | None = None,
    school_id: str | None = None,
    status: str | None = None,
) -> dict[str, Any]:
    allowed_roles = {r.value for r in UserRole}
    allowed_status = {"active", "suspended"}
    if role is not None and role not in allowed_roles:
        raise auth_service.ServiceError(400, "INVALID_ROLE")
    if status is not None and status not in allowed_status:
        raise auth_service.ServiceError(400, "INVALID_STATUS")

    with get_session_factory()() as db:
        u = db.get(User, user_id)
        if not u:
            raise auth_service.ServiceError(404, "USER_NOT_FOUND")
        if role is not None:
            u.role = role
        if school_id is not None:
            u.school_id = school_id
        if status is not None:
            u.status = status
        db.commit()
        return {
            "id": u.id,
            "phone_e164": u.phone_e164,
            "school_id": u.school_id,
            "role": u.role,
            "status": u.status,
            "balance_seconds": resolve_balance_seconds(u.id, store),
        }


def adjust_user_minutes(
    store: StateStore,
    *,
    user_id: str,
    delta_minutes: int,
    reason: str,
    actor_id: str,
    idempotency_key: str,
) -> dict[str, Any]:
    if delta_minutes == 0:
        raise auth_service.ServiceError(400, "ZERO_DELTA")
    with get_session_factory()() as db:
        u = db.get(User, user_id)
        if not u:
            raise auth_service.ServiceError(404, "USER_NOT_FOUND")
        school_id = u.school_id

    with get_session_factory()() as db:
        existing = db.scalar(
            select(MinuteLedger).where(MinuteLedger.idempotency_key == idempotency_key)
        )
        if existing:
            return {
                "user_id": user_id,
                "ledger_entry_id": existing.id,
                "delta_seconds": int(existing.delta_seconds),
                "balance_after_seconds": int(existing.balance_after_seconds),
            }
        cur = resolve_balance_seconds(user_id, store)
        delta_sec = delta_minutes * 60
        new_bal = max(0, cur + delta_sec)
        lid = new_id("ldg")
        db.add(
            MinuteLedger(
                id=lid,
                user_id=user_id,
                school_id=school_id,
                delta_seconds=delta_sec,
                balance_after_seconds=new_bal,
                event_type="admin_adjust",
                ref_id=f"admin:{actor_id}:{reason[:40]}",
                idempotency_key=idempotency_key,
            )
        )
        db.commit()
        return {
            "user_id": user_id,
            "ledger_entry_id": lid,
            "delta_seconds": delta_sec,
            "balance_after_seconds": new_bal,
        }


# ---------------------------------------------------------------------------
# Phone registration (WP2 step 6: invite-code registration)
# ---------------------------------------------------------------------------

def _count_school_parents(db: Any, school_id: str) -> int:
    """Live parent-account headcount for the P6 member cap, on the caller's
    transaction (module-level so tests can fence concurrent reads)."""
    return int(
        db.execute(
            text(
                "SELECT count(*) FROM users "
                "WHERE school_id = :sid AND role = 'parent'"
            ),
            {"sid": school_id},
        ).scalar_one()
    )


def register_phone_account(
    store: StateStore,
    *,
    phone: str,
    country_code: str = "+86",
    password: str,
    invite_code: str,
) -> dict[str, Any]:
    """Register a NEW parent through a school invite (WP2 step 6 / A9-4).

    - malformed number -> 400 ``INVALID_PHONE_FORMAT``; weak password (< 8
      chars or missing a letter/digit) -> 400 ``PASSWORD_TOO_WEAK``;
    - already registered -> 409 ``PHONE_ALREADY_REGISTERED``. Registration
      only ever creates accounts: the old password-backfill-on-existing-phone
      path is gone (plan 第 7 节).
    - unknown / expired / exhausted or disabled invite -> 400
      ``INVALID_INVITE_CODE`` / ``INVITE_EXPIRED`` / ``INVITE_EXHAUSTED``;
    - success -> a parent in the INVITE's school (the code carries the
      school, the request no longer does), PBKDF2 password identity,
      ``users.invite_id``, the idempotent 1200s welcome grant.

    The invite redeem and the user creation share one transaction: a
    registration that fails for any reason never burns a quota slot.
    """
    normalized = auth_service.normalize_phone_or_account(phone, country_code)
    if not auth_service.is_valid_e164(normalized):
        raise auth_service.ServiceError(400, "INVALID_PHONE_FORMAT", phone=normalized)
    validate_password_strength(password)
    if _find_user_by_phone(store, normalized) is not None:
        raise auth_service.ServiceError(
            409,
            "PHONE_ALREADY_REGISTERED",
            hint="already registered, sign in with your password",
        )

    with get_session_factory()() as db:
        try:
            # N3: serialise registrations per school behind a
            # transaction-scoped advisory lock (the queue-admit /
            # memory-switch precedent), taken as the first statement of the
            # redeem transaction — before the invite quota increment and the
            # member-cap count. The key needs the invite's school, so the row
            # is resolved read-only first; an unknown code skips the lock and
            # re-enters redeem_invite's classification below. Lock order is
            # cap lock → count → insert: two concurrent registrations at the
            # cap can no longer both read parents < cap and both insert —
            # the second necessarily re-reads the first one's committed row.
            invite_row = db.scalar(
                select(SchoolInvite).where(
                    SchoolInvite.code == invites.normalize_code(invite_code)
                )
            )
            if invite_row is not None:
                db.execute(
                    text("SELECT pg_advisory_xact_lock(hashtext(:key))"),
                    {"key": f"member_cap:{invite_row.school_id}"},
                )
            invite = invites.redeem_invite(db, invite_code)
            # WP6.2b (P6/Q-5): the pilot member cap counts parent accounts per
            # school; registration is the only door that creates them. Checked
            # inside the redeem transaction so a full school never burns a
            # quota slot on a rejected signup.
            cap_row = db.execute(
                text("SELECT member_cap FROM schools WHERE id = :sid"),
                {"sid": invite.school_id},
            ).first()
            if cap_row is not None and cap_row[0] is not None:
                parents = _count_school_parents(db, invite.school_id)
                if parents >= int(cap_row[0]):
                    raise auth_service.ServiceError(
                        403,
                        "PILOT_MEMBER_CAP_REACHED",
                        hint="school pilot member cap reached",
                    )
            uid = new_id("usr")
            db.add(
                User(
                    id=uid,
                    school_id=invite.school_id,
                    phone_e164=normalized,
                    role=UserRole.PARENT.value,
                    consent_version=None,
                    status="active",
                    invite_id=invite.id,
                )
            )
            db.add(
                UserIdentity(
                    id=new_id("ide"),
                    school_id=invite.school_id,
                    user_id=uid,
                    provider="phone",
                    provider_uid=normalized,
                )
            )
            db.add(
                UserIdentity(
                    id=new_id("idn"),
                    school_id=invite.school_id,
                    user_id=uid,
                    provider="password_hash",
                    provider_uid=f"{uid}:{hash_password(password)}",
                )
            )
            db.flush()
        except IntegrityError:
            # A concurrent registration won the unique phone_e164 key.
            db.rollback()
            raise auth_service.ServiceError(
                409, "PHONE_ALREADY_REGISTERED"
            ) from None
        # Same 1200s welcome grant the OTP path uses, same idempotency key —
        # never a second implementation of the grant.
        auth_service._grant_initial_minutes_pg(db, uid, invite.school_id)
        db.commit()
        user = _user_to_dict(db.get(User, uid))

    balance_seconds = resolve_balance_seconds(user["id"], store)
    return {
        "user": user,
        "created": True,
        "balance_seconds": balance_seconds,
    }


def _find_user_by_phone(store: StateStore, phone_e164: str) -> dict[str, Any] | None:
    """Resolve an existing active user row by canonical phone."""
    with get_session_factory()() as db:
        u = db.scalar(select(User).where(User.phone_e164 == phone_e164))
        return _user_to_dict(u) if u else None


def get_display_account(store: StateStore, user_id: str, fallback_label: str = "") -> str:
    """Best-effort friendly label for ``GET /auth/me`` (Spec 16 M-A1).

    Pilot accounts (``parent`` / ``vip`` / ``admin`` / ``reviewer``) resolve to
    their username alias; everyone else shows the caller-provided fallback
    (the caller passes an already-masked phone, never the raw E.164).
    """
    with get_session_factory()() as db:
        username = db.scalar(
            select(UserIdentity.provider_uid).where(
                UserIdentity.user_id == user_id,
                UserIdentity.provider == "username",
            )
        )
    if username:
        return str(username)
    return fallback_label or user_id
