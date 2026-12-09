"""Password auth & Admin User Management service (dual-mode: memory / postgres).

Uses PBKDF2-HMAC-SHA256 salted password hashes stored in ``user_identities``
(provider='password_hash') so it works across both PostgreSQL and in-memory
StateStore without requiring an extra schema migration.
"""
from __future__ import annotations

import hashlib
import hmac
import os
import secrets
from typing import Any

from sqlalchemy import select

from minna.db.models import ConsentRecord, MinuteLedger, User, UserIdentity
from minna.db.session import get_session_factory, is_pg_enabled
from minna.domains.auth_consent import service as auth_service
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


def hash_password(raw_password: str, salt: str | None = None) -> str:
    """Return ``pbkdf2_sha256$<salt>$<hex>`` salted password digest."""
    if len(raw_password) < 6:
        raise auth_service.ServiceError(400, "PASSWORD_TOO_SHORT", min_length=6)
    s = salt or secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", raw_password.encode("utf-8"), s.encode("utf-8"), 120_000)
    return f"pbkdf2_sha256${s}${dk.hex()}"


def verify_password(raw_password: str, stored_hash: str) -> bool:
    parts = stored_hash.split("$")
    if len(parts) != 3 or parts[0] != "pbkdf2_sha256":
        return False
    expected = hash_password(raw_password, salt=parts[1])
    return hmac.compare_digest(expected, stored_hash)


def ensure_default_accounts(store: StateStore) -> list[dict[str, Any]]:
    """Idempotently seed the four open-the-box pilot accounts (Spec 14 T1.1).

    Per-account contract:
    - exists *and* holds a password identity -> left completely untouched, so a
      password changed via /admin never gets reset by a restart;
    - exists without a password (e.g. created by an OTP login earlier) -> only
      the missing username alias / default password identity is backfilled;
    - missing -> created fresh with PBKDF2 password, consent pre-accepted for
      parent roles, and the demo balance/plan/report presets applied once.

    Returns all four ensured accounts (as plain dicts) on both backends.
    """
    if not default_accounts_enabled():
        return []
    if not is_pg_enabled():
        return [_ensure_account_memory(store, spec) for spec in _default_account_specs()]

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


def ensure_default_admin(store: StateStore) -> dict[str, Any]:
    """Legacy seam kept for Wave 8 callers: now seeds all four pilot accounts."""
    accounts = ensure_default_accounts(store)
    for account in accounts:
        if account.get("role") == UserRole.OPS.value:
            return account
    return {}


def _ensure_account_memory(store: StateStore, spec: dict[str, str]) -> dict[str, Any]:
    """Single-account seeding on the in-memory store (idempotent)."""
    username, phone, role = spec["username"], spec["phone"], spec["role"]
    uid = store.identity_index.get(("username", username))
    if uid and uid in store.users:
        user = store.users[uid]
        if not user.get("_password_hash"):
            # Backfill only; an existing password is never overwritten here.
            user["_password_hash"] = hash_password(spec["password"])
        return user
    uid = store.phone_index.get(phone)
    if uid and uid in store.users:
        user = store.users[uid]
        if not user.get("_password_hash"):
            user["_password_hash"] = hash_password(spec["password"])
        store.identity_index[("username", username)] = uid
        return user

    uid = new_id("usr")
    is_parent = role == UserRole.PARENT.value
    store.users[uid] = {
        "id": uid,
        "school_id": DEFAULT_SCHOOL_ID,
        "phone_e164": phone,
        "role": role,
        "consent_version": CURRENT_CONSENT_VERSION if is_parent else None,
        "status": "active",
        "created_at": utc_now_iso(),
        "_password_hash": hash_password(spec["password"]),
    }
    store.phone_index[phone] = uid
    store.identity_index[("phone", phone)] = uid
    store.identity_index[("username", username)] = uid
    if is_parent:
        store.consent_records.append(
            {
                "id": new_id("cst"),
                "user_id": uid,
                "school_id": DEFAULT_SCHOOL_ID,
                "policy_version": CURRENT_CONSENT_VERSION,
                "action": "accepted",
                "created_at": utc_now_iso(),
            }
        )
    _apply_account_preset(uid, DEFAULT_SCHOOL_ID, spec)
    return store.users[uid]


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
    if is_pg_enabled():
        from minna.domains.auth_consent.service import _grant_initial_minutes_pg

        with get_session_factory()() as db:
            _grant_initial_minutes_pg(db, user_id, school_id)
            db.commit()
        return
    store = _default_store()
    store.grant_initial_minutes(user_id, school_id)


def _seed_vip_balance(user_id: str, school_id: str) -> None:
    """Idempotent 960s (16 min) returning-parent demo balance."""
    delta_seconds = 960
    if is_pg_enabled():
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
        return
    store = _default_store()
    if store.get_balance_seconds(user_id) == 0:
        store.append_ledger(
            user_id=user_id,
            school_id=school_id,
            delta_seconds=delta_seconds,
            event_type="monthly_grant",
            ref_id="seed_vip_balance",
            idempotency_key=f"grant:{user_id}:initial",
        )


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


def _default_store() -> StateStore:
    from minna.shared.store import default_store

    return default_store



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
    if not is_pg_enabled():
        if user_id not in store.users:
            raise auth_service.ServiceError(404, "USER_NOT_FOUND")
        store.users[user_id]["_password_hash"] = pw_hash
        return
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


def authenticate_password(store: StateStore, account: str, password: str) -> dict[str, Any]:
    """Authenticate by phone_e164 OR pilot username + password (Spec 14 T1.2).

    The account string is normalised first so bare ``13800138000``, ``91234567``
    with ``+852`` selected, spaces/dashes and plain usernames all resolve to the
    same canonical identity as their ``+``-prefixed form.
    """
    ensure_default_admin(store)
    acct = auth_service.normalize_phone_or_account(account)
    if not is_pg_enabled():
        uid = store.phone_index.get(acct) or store.identity_index.get(("username", acct))
        if not uid or uid not in store.users:
            raise auth_service.ServiceError(401, "INVALID_CREDENTIALS")
        user = store.users[uid]
        if user.get("status") != "active":
            raise auth_service.ServiceError(403, "ACCOUNT_SUSPENDED")
        stored_hash = user.get("_password_hash", "")
        if not stored_hash or not verify_password(password, stored_hash):
            raise auth_service.ServiceError(401, "INVALID_CREDENTIALS")
        return user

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
        if not u:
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
            raise auth_service.ServiceError(401, "INVALID_CREDENTIALS")
        stored_hash = pw_row.provider_uid.split(":", 1)[1]
        if not verify_password(password, stored_hash):
            raise auth_service.ServiceError(401, "INVALID_CREDENTIALS")
        return _user_to_dict(u)


def list_users(
    store: StateStore,
    *,
    q: str = "",
    role: str = "",
    school_id: str = "",
    status: str = "",
) -> list[dict[str, Any]]:
    ensure_default_admin(store)
    q_low = q.strip().lower()
    if not is_pg_enabled():
        rows = list(store.users.values())
    else:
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
        out.append(
            {
                "id": u["id"],
                "phone_e164": u.get("phone_e164"),
                "school_id": u["school_id"],
                "role": u["role"],
                "status": u["status"],
                "balance_seconds": resolve_balance_seconds(u["id"], store),
                "created_at": u.get("created_at", ""),
            }
        )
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

    if not is_pg_enabled():
        u = store.users.get(user_id)
        if not u:
            raise auth_service.ServiceError(404, "USER_NOT_FOUND")
        if role is not None:
            u["role"] = role
        if school_id is not None:
            u["school_id"] = school_id
        if status is not None:
            u["status"] = status
        return {
            "id": u["id"],
            "phone_e164": u.get("phone_e164"),
            "school_id": u["school_id"],
            "role": u["role"],
            "status": u["status"],
            "balance_seconds": resolve_balance_seconds(u["id"], store),
        }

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
    if not is_pg_enabled():
        u = store.users.get(user_id)
        if not u:
            raise auth_service.ServiceError(404, "USER_NOT_FOUND")
        school_id = u["school_id"]
    else:
        with get_session_factory()() as db:
            u = db.get(User, user_id)
            if not u:
                raise auth_service.ServiceError(404, "USER_NOT_FOUND")
            school_id = u.school_id

    if not is_pg_enabled():
        row = store.append_ledger(
            user_id=user_id,
            school_id=school_id,
            delta_seconds=delta_minutes * 60,
            event_type="admin_adjust",
            ref_id=f"admin:{actor_id}:{reason[:40]}",
            idempotency_key=idempotency_key,
        )
        return {
            "user_id": user_id,
            "ledger_entry_id": row["id"],
            "delta_seconds": row["delta_seconds"],
            "balance_after_seconds": row["balance_after_seconds"],
        }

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
# Phone registration (Spec 14 T1.2)
# ---------------------------------------------------------------------------

def register_phone_account(
    store: StateStore,
    *,
    phone: str,
    country_code: str = "+86",
    password: str,
    otp_code: str = "123456",
    school_id: str = DEFAULT_SCHOOL_ID,
    display_name: str = "",
) -> dict[str, Any]:
    """Register (or password-enable) a parent account by phone (Spec 14 T1.2).

    - malformed number -> 400 ``INVALID_PHONE_FORMAT``; password < 6 -> 400
      ``PASSWORD_TOO_SHORT``; wrong dev OTP -> 400 ``INVALID_OTP``;
    - already registered with a password -> 409 ``PHONE_ALREADY_REGISTERED``;
    - OTP-only account -> the password is set on the existing account and the
      same user id is returned (no balance or history is ever duplicated);
    - success -> new parent user, PBKDF2 password identity, the idempotent
      1200s welcome grant and an immediate access token.

    ``display_name`` is accepted for the FE contract but stays out of the
    schema: the users table has no display-name column (Spec 02 redline).
    """
    normalized = auth_service.normalize_phone_or_account(phone, country_code)
    if not auth_service.is_valid_e164(normalized):
        raise auth_service.ServiceError(400, "INVALID_PHONE_FORMAT", phone=normalized)
    # Length gate only: set_user_password derives the stored digest itself.
    hash_password(password)
    auth_service.verify_otp_code(otp_code)

    user = _find_user_by_phone(store, normalized)
    if user is None:
        user = auth_service.login_with_phone(
            store, normalized, school_id, UserRole.PARENT
        )
        created = True
    else:
        created = False
        if _user_has_password(store, user["id"]):
            raise auth_service.ServiceError(
                409,
                "PHONE_ALREADY_REGISTERED",
                hint="already registered, sign in with your password",
            )

    set_user_password(store, user["id"], password)
    balance_seconds = resolve_balance_seconds(user["id"], store)
    return {
        "user": user,
        "created": created,
        "balance_seconds": balance_seconds,
    }


def _find_user_by_phone(store: StateStore, phone_e164: str) -> dict[str, Any] | None:
    """Resolve an existing active user row by canonical phone, dual-mode."""
    if is_pg_enabled():
        with get_session_factory()() as db:
            u = db.scalar(select(User).where(User.phone_e164 == phone_e164))
            return _user_to_dict(u) if u else None
    uid = store.phone_index.get(phone_e164)
    if uid and uid in store.users:
        return store.users[uid]
    return None


def _user_has_password(store: StateStore, user_id: str) -> bool:
    """True when the user already holds a password identity (dual-mode)."""
    if is_pg_enabled():
        with get_session_factory()() as db:
            row = db.scalar(
                select(UserIdentity).where(
                    UserIdentity.user_id == user_id,
                    UserIdentity.provider == "password_hash",
                )
            )
            return row is not None
    user = store.users.get(user_id)
    return bool(user and user.get("_password_hash"))


def get_display_account(store: StateStore, user_id: str, fallback_label: str = "") -> str:
    """Best-effort friendly label for ``GET /auth/me`` (Spec 16 M-A1).

    Pilot accounts (``parent`` / ``vip`` / ``admin`` / ``reviewer``) resolve to
    their username alias; everyone else shows the caller-provided fallback
    (the caller passes an already-masked phone, never the raw E.164).
    """
    if is_pg_enabled():
        with get_session_factory()() as db:
            username = db.scalar(
                select(UserIdentity.provider_uid).where(
                    UserIdentity.user_id == user_id,
                    UserIdentity.provider == "username",
                )
            )
        if username:
            return str(username)
    else:
        for (provider, provider_uid), uid in store.identity_index.items():
            if provider == "username" and uid == user_id:
                return provider_uid
    return fallback_label or user_id
