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

from minna.db.models import MinuteLedger, User, UserIdentity
from minna.db.session import get_session_factory, is_pg_enabled
from minna.domains.auth_consent import service as auth_service
from minna.shared.contracts import CURRENT_CONSENT_VERSION, UserRole
from minna.shared.ledger import resolve_balance_seconds
from minna.shared.store import StateStore, new_id, utc_now_iso

DEFAULT_ADMIN_USERNAME = "admin"
DEFAULT_ADMIN_PHONE = "+8613800000000"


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


def ensure_default_admin(store: StateStore) -> dict[str, Any]:
    """Ensure a ready-to-use ops admin account exists for /admin/login."""
    pw_hash = hash_password(_default_admin_password())
    if not is_pg_enabled():
        uid = store.identity_index.get(("username", DEFAULT_ADMIN_USERNAME))
        if uid and uid in store.users:
            return store.users[uid]
        uid = store.phone_index.get(DEFAULT_ADMIN_PHONE) or new_id("usr")
        if uid not in store.users:
            store.users[uid] = {
                "id": uid,
                "school_id": "sz_pilot",
                "phone_e164": DEFAULT_ADMIN_PHONE,
                "role": UserRole.OPS.value,
                "consent_version": CURRENT_CONSENT_VERSION,
                "status": "active",
                "created_at": utc_now_iso(),
            }
            store.phone_index[DEFAULT_ADMIN_PHONE] = uid
        store.identity_index[("username", DEFAULT_ADMIN_USERNAME)] = uid
        store.users[uid]["_password_hash"] = pw_hash
        return store.users[uid]

    with get_session_factory()() as db:
        ident = db.scalar(
            select(UserIdentity).where(
                UserIdentity.provider == "username",
                UserIdentity.provider_uid == DEFAULT_ADMIN_USERNAME,
            )
        )
        if ident:
            u = db.get(User, ident.user_id)
            if u:
                return _user_to_dict(u)
        u = db.scalar(select(User).where(User.phone_e164 == DEFAULT_ADMIN_PHONE))
        if not u:
            u = User(
                id=new_id("usr"),
                school_id="sz_pilot",
                phone_e164=DEFAULT_ADMIN_PHONE,
                role=UserRole.OPS.value,
                status="active",
            )
            db.add(u)
            db.flush()
        db.add(
            UserIdentity(
                id=new_id("idn"),
                user_id=u.id,
                provider="username",
                provider_uid=DEFAULT_ADMIN_USERNAME,
            )
        )
        db.add(
            UserIdentity(
                id=new_id("idn"),
                user_id=u.id,
                provider="password_hash",
                provider_uid=f"{u.id}:{pw_hash}",
            )
        )
        db.commit()
        return _user_to_dict(u)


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
    """Authenticate by phone_e164 OR admin username + password."""
    ensure_default_admin(store)
    acct = account.strip()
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
