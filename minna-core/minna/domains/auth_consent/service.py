"""Dual-mode (memory / postgres) implementation of the auth & consent domain.

Spec 02 Step 2/3. Every public function branches exactly once on
``minna.db.session.is_pg_enabled()`` so the router stays transport-only:

- postgres -> SQLAlchemy against ``users`` / ``user_identities`` /
  ``consent_records`` / ``deletion_requests`` / ``minute_ledger`` (append-only,
  INSERT only) / ``chat_messages`` / ``action_plans``
- memory   -> the legacy in-process ``StateStore`` behaviour, kept byte-for-byte
  compatible with the Wave 0 unit tests

Business rules (Spec 02 redlines):
- ``users.phone_e164`` is the canonical unique primary key; merging re-points
  every identity of the anonymous account onto the phone-primary account and
  never loses balance or action plans.
- Withdrawing consent cascades into message/plan deletion and revocation of
  every active token; the ``deletion_requests`` row starts ``pending`` so the
  data-purge worker finishes ``chat_sessions`` / ``session_reports`` /
  ``payment_proofs`` (+ stored files) and flips it to ``purged``.
"""
from __future__ import annotations

import os
import re
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError

from minna.db.adapters import get_otp_provider, get_wechat_adapter
from minna.db.models import (
    ActionPlan,
    ChatMessage,
    ConsentRecord,
    DeletionRequest,
    MinuteLedger,
    User,
    UserIdentity,
)
from minna.db.session import get_session_factory, is_pg_enabled
from minna.shared.contracts import (
    CURRENT_CONSENT_VERSION,
    MONTHLY_DEFAULT_SECONDS,
    UserRole,
)
from minna.shared.identity import (
    lookup_user,
    register_token_jti,
    revoke_all_user_tokens,
    token_is_revoked,
    utcnow,
)
from minna.shared.security import create_access_token, decode_access_token
from minna.shared.store import StateStore, new_id, utc_now_iso

# Fixed dev OTPs produced by ``DevOtpProvider`` (Wave 4 wires Tencent SMS).
DEV_OTP_CODES = frozenset({"123456", "000000"})
INITIAL_GRANT_EVENT = "monthly_grant"
INITIAL_GRANT_REF = "initial_grant"

# Spec 14 T1.2: smart account normalisation. Mainland users type bare
# ``13800138000``, Hong Kong / Macau users type 8 digits, pilot accounts may
# sign in by plain username — all of them must reach the same login path.
_NOISE_CHARS_RE = re.compile(r"[\s\-\(\)（）\[\]]")
_CN_MOBILE_RE = re.compile(r"^1[3-9]\d{9}$")
_E164_RE = re.compile(r"^\+[1-9]\d{6,14}$")
_HKMO_DIGITS_RE = re.compile(r"^\d{8}$")
_REGION_CODES = ("+852", "+853", "+86")


def normalize_phone_or_account(raw: str, country_code: str = "+86") -> str:
    """Normalise a login/register account string (Spec 14 T1.2).

    Order of the rules (first match wins):

    - strip spaces, dashes and (full/half width) brackets;
    - already ``+``-prefixed and E.164-shaped -> kept verbatim;
    - bare 11-digit mainland mobile (``1[3-9]\\d{9}``) -> prefixed with ``+86``;
    - ``country_code`` ``+852``/``+853`` (or ``+86``) plus 8 pure digits for
      HK/MO -> concatenated into ``+852...`` / ``+853...``;
    - anything else is returned cleaned so callers may resolve it as a pilot
      username (``parent`` / ``vip`` / ``admin`` / ``reviewer``).
    """
    cleaned = _NOISE_CHARS_RE.sub("", str(raw or "")).strip()
    if not cleaned:
        return ""
    if cleaned.startswith("+"):
        # Verbatim when well-formed; still returned as-is so the caller's
        # validity check can reject malformed ``+`` input explicitly.
        return cleaned
    cc = (country_code or "").strip()
    if cc and not cc.startswith("+"):
        cc = f"+{cc}"
    if cc not in _REGION_CODES:
        cc = "+86"
    if _CN_MOBILE_RE.match(cleaned):
        return f"+86{cleaned}"
    if cc in ("+852", "+853") and _HKMO_DIGITS_RE.match(cleaned):
        return f"{cc}{cleaned}"
    # Anything else (usernames, unqualified digit runs) comes back cleaned so
    # callers can resolve it as a pilot username lookup.
    return cleaned


def is_valid_e164(value: str) -> bool:
    """True when ``value`` is a well-formed ``+``-prefixed E.164 phone."""
    return bool(_E164_RE.match(value or ""))


class ServiceError(Exception):
    """Domain error translated to an HTTP status/detail payload by the router."""

    def __init__(self, status_code: int, code: str, **extra: Any) -> None:
        super().__init__(code)
        self.status_code = status_code
        self.payload: dict[str, Any] = {"code": code, **extra}


# ---------------------------------------------------------------------------
# Token issuance (JWT, Spec 02 Step 2)
# ---------------------------------------------------------------------------


def issue_access_token(store: StateStore, user: dict[str, Any]) -> str:
    """Sign a JWT and register it so revocation stays effective.

    Memory mode additionally keeps the legacy opaque-style registry entry so
    older clients / unit tests that poke ``store.tokens`` keep working.
    """
    token = create_access_token(user)
    claims = decode_access_token(token) or {}
    jti = claims.get("jti")
    if jti:
        register_token_jti(str(jti), user["id"])
    if not is_pg_enabled():
        store.tokens[token] = user["id"]
    return token


# ---------------------------------------------------------------------------
# OTP provider (SMS_BACKEND=dev|tencent)
# ---------------------------------------------------------------------------


def otp_backend() -> str:
    return os.environ.get("SMS_BACKEND", "dev").strip().lower() or "dev"


# FR-006 / D-13: the fixed dev codes are a switch, not a permanent feature.
# Default stays ON until real SMS is connected (otherwise parents cannot log
# in); production sets ``MINNA_FIXED_OTP_ENABLED=false`` once SMS works. The
# FR-007 redline check verifies that switch before any release.
FIXED_OTP_ENABLED_ENV = "MINNA_FIXED_OTP_ENABLED"
_FALSEY = frozenset({"0", "false", "off", "no"})


def fixed_otp_enabled() -> bool:
    return os.environ.get(FIXED_OTP_ENABLED_ENV, "").strip().lower() not in _FALSEY


def _ready_otp_provider():
    """Return the dev provider or report the cloud backend as unavailable.

    Tencent SMS needs ``TENCENT_SMS_*`` env plus the vendor SDK (Wave 4); until
    then the honest answer is 503 SMS_BACKEND_UNAVAILABLE, never a fake code.
    """
    backend = otp_backend()
    if backend != "dev":
        raise ServiceError(503, "SMS_BACKEND_UNAVAILABLE", backend=backend)
    try:
        return get_otp_provider()
    except RuntimeError as exc:  # provider misconfigured
        raise ServiceError(503, "SMS_BACKEND_UNAVAILABLE", reason=str(exc)) from exc


def send_sms_otp(phone_e164: str) -> dict[str, Any]:
    """Deliver an OTP through the configured adapter without echoing the code."""
    provider = _ready_otp_provider()
    try:
        provider.send_otp(phone_e164)
    except NotImplementedError as exc:  # cloud wiring lands in Wave 4
        raise ServiceError(503, "SMS_BACKEND_UNAVAILABLE", reason=str(exc)) from exc
    return {
        "sent": True,
        "backend": otp_backend(),
        "expires_in_seconds": 300,
        "message_zh": "验证码已发送，10 分钟内有效。",
        "message_en": "Verification code sent, valid for 10 minutes.",
    }


def verify_otp_code(otp_code: str) -> None:
    """Validate an OTP against the fixed dev codes; other backends 503 for now."""
    if not fixed_otp_enabled():
        raise ServiceError(403, "FIXED_OTP_DISABLED")
    if otp_backend() != "dev":
        raise ServiceError(503, "SMS_BACKEND_UNAVAILABLE", backend=otp_backend())
    if otp_code not in DEV_OTP_CODES:
        raise ServiceError(400, "INVALID_OTP")


# ---------------------------------------------------------------------------
# FR-005 / D-18: server-side token verification for the engine session funnel.
# The engine forwards the parent's bearer token here; the identity it returns
# is the ONLY one trusted — request-body identity fields are never accepted.
# ---------------------------------------------------------------------------


def verify_parent_token(token: str) -> dict[str, Any]:
    """Resolve a bearer token to the parent identity it belongs to.

    Raises ``ServiceError(401, ...)`` when the token is missing, malformed,
    revoked, or the account is inactive. Mirrors ``get_current_actor`` without
    the FastAPI dependency wiring so the engine-facing internal endpoint can
    reuse the exact same rules.
    """
    token = (token or "").strip()
    if not token:
        raise ServiceError(401, "AUTH_REQUIRED")
    claims = decode_access_token(token)
    if claims is None:
        raise ServiceError(401, "INVALID_TOKEN")
    user = lookup_user(claims["sub"])
    if not user:
        raise ServiceError(401, "INVALID_TOKEN")
    if user.get("status") != "active":
        raise ServiceError(401, "ACCOUNT_INACTIVE")
    if token_is_revoked(claims, user):
        raise ServiceError(401, "TOKEN_REVOKED")
    return {
        "user_id": user["id"],
        "school_id": user.get("school_id"),
        "role": user.get("role"),
    }


# ---------------------------------------------------------------------------
# Balance / initial grant (append-only minute_ledger)
# ---------------------------------------------------------------------------


def get_balance_seconds(user_id: str) -> int:
    if is_pg_enabled():
        with get_session_factory()() as session:
            row = session.execute(
                select(MinuteLedger)
                .where(MinuteLedger.user_id == user_id)
                .order_by(MinuteLedger.created_at.desc(), MinuteLedger.id.desc())
                .limit(1)
            ).scalar_one_or_none()
            return int(row.balance_after_seconds) if row is not None else 0
    from minna.shared.store import default_store

    return default_store.get_balance_seconds(user_id)


def _grant_initial_minutes_pg(session, user_id: str, school_id: str) -> None:
    """Idempotently INSERT the 1200s welcome grant (minute_ledger is INSERT-only)."""
    key = f"grant:{user_id}:initial"
    exists = session.execute(
        select(MinuteLedger.id).where(MinuteLedger.idempotency_key == key)
    ).scalar_one_or_none()
    if exists is not None:
        return
    current = session.execute(
        select(MinuteLedger.balance_after_seconds)
        .where(MinuteLedger.user_id == user_id)
        .order_by(MinuteLedger.created_at.desc(), MinuteLedger.id.desc())
        .limit(1)
    ).scalar_one_or_none()
    base = int(current) if current is not None else 0
    session.add(
        MinuteLedger(
            id=new_id("ldg"),
            school_id=school_id,
            user_id=user_id,
            delta_seconds=MONTHLY_DEFAULT_SECONDS,
            balance_after_seconds=base + MONTHLY_DEFAULT_SECONDS,
            event_type=INITIAL_GRANT_EVENT,
            ref_id=INITIAL_GRANT_REF,
            idempotency_key=key,
        )
    )


# ---------------------------------------------------------------------------
# Users & identities
# ---------------------------------------------------------------------------


def _user_dict(row: User) -> dict[str, Any]:
    return {
        "id": row.id,
        "school_id": row.school_id,
        "phone_e164": row.phone_e164,
        "role": row.role,
        "consent_version": row.consent_version,
        "status": row.status,
    }


def get_user_by_id(store: StateStore, user_id: str) -> dict[str, Any] | None:
    """Fetch one user record regardless of backend; ``None`` when missing."""
    if not is_pg_enabled():
        return store.users.get(user_id)
    with get_session_factory()() as session:
        row = session.get(User, user_id)
        return _user_dict(row) if row is not None else None


def mask_phone_e164(phone_e164: str | None) -> str | None:
    """``+8613800138000`` -> ``+86****8000``；短号/缺失按长度整体打星。

    ``/auth/me`` 的脱敏出口：顶栏只展示掩码号码，完整 E.164 永不出 API。
    """
    if not phone_e164:
        return None
    clean = str(phone_e164).strip()
    if len(clean) < 8:
        return "*" * len(clean)
    return f"{clean[:3]}****{clean[-4:]}"


def _pg_user_by_phone(session, phone_e164: str) -> User | None:
    return session.execute(
        select(User).where(User.phone_e164 == phone_e164)
    ).scalar_one_or_none()


def login_with_phone(
    store: StateStore,
    phone_e164: str,
    school_id: str,
    role: UserRole,
) -> dict[str, Any]:
    """Phone number is the canonical unique business primary key (M1)."""
    if not is_pg_enabled():
        user_id = store.phone_index.get(phone_e164)
        if not user_id:
            user_id = new_id("usr")
            store.users[user_id] = {
                "id": user_id,
                "school_id": school_id,
                "phone_e164": phone_e164,
                "role": role.value,
                "consent_version": None,
                "status": "active",
                "created_at": utc_now_iso(),
            }
            store.phone_index[phone_e164] = user_id
            store.identity_index[("phone", phone_e164)] = user_id
            if role == UserRole.PARENT:
                store.grant_initial_minutes(user_id, school_id)
        return store.users[user_id]

    factory = get_session_factory()
    with factory() as session:
        row = _pg_user_by_phone(session, phone_e164)
        if row is None:
            uid = new_id("usr")
            row = User(
                id=uid,
                school_id=school_id,
                phone_e164=phone_e164,
                role=role.value,
                consent_version=None,
                status="active",
            )
            session.add(row)
            session.add(
                UserIdentity(
                    id=new_id("ide"),
                    school_id=school_id,
                    user_id=uid,
                    provider="phone",
                    provider_uid=phone_e164,
                )
            )
            try:
                session.flush()
            except IntegrityError:
                # Concurrent first login on the same phone: the unique
                # phone_e164 key wins, so the existing row is the account.
                session.rollback()
                row = _pg_user_by_phone(session, phone_e164)
                if row is None:
                    raise ServiceError(500, "USER_CREATE_FAILED") from None
                return _user_dict(row)
            if role == UserRole.PARENT:
                _grant_initial_minutes_pg(session, uid, school_id)
            session.commit()
        return _user_dict(row)


def login_with_wechat(
    store: StateStore,
    openid: str,
    school_id: str,
) -> dict[str, Any]:
    """Anonymous WeChat sign-in; prompts phone binding for billing/recovery."""
    if not is_pg_enabled():
        user_id = store.identity_index.get(("wechat", openid))
        if not user_id:
            user_id = new_id("usr")
            store.users[user_id] = {
                "id": user_id,
                "school_id": school_id,
                "phone_e164": None,
                "role": UserRole.PARENT.value,
                "consent_version": None,
                "status": "active",
                "created_at": utc_now_iso(),
            }
            store.identity_index[("wechat", openid)] = user_id
        return store.users[user_id]

    factory = get_session_factory()
    with factory() as session:
        identity = session.execute(
            select(UserIdentity).where(
                UserIdentity.provider == "wechat",
                UserIdentity.provider_uid == openid,
            )
        ).scalar_one_or_none()
        if identity is not None:
            row = session.get(User, identity.user_id)
            if row is not None:
                return _user_dict(row)
        uid = new_id("usr")
        session.add(
            User(
                id=uid,
                school_id=school_id,
                phone_e164=None,
                role=UserRole.PARENT.value,
                consent_version=None,
                status="active",
            )
        )
        session.add(
            UserIdentity(
                id=new_id("ide"),
                school_id=school_id,
                user_id=uid,
                provider="wechat",
                provider_uid=openid,
            )
        )
        session.commit()
        return _user_dict(session.get(User, uid))


def exchange_wechat_openid(code: str) -> str:
    """Resolve the anonymous openid through WECHAT_BACKEND=mock|oauth."""
    backend = os.environ.get("WECHAT_BACKEND", "mock").strip().lower() or "mock"
    try:
        return get_wechat_adapter().exchange(code)
    except (RuntimeError, NotImplementedError) as exc:
        raise ServiceError(503, "WECHAT_BACKEND_UNAVAILABLE", reason=str(exc)) from exc


def merge_phone_identity(
    store: StateStore,
    actor_user_id: str,
    actor_school_id: str,
    phone_e164: str,
) -> dict[str, Any]:
    """Merge current anonymous/WeChat account into the phone-primary account (M1)."""
    if not is_pg_enabled():
        existing_uid = store.phone_index.get(phone_e164)
        if existing_uid and existing_uid != actor_user_id:
            # Re-point identities and active tokens to canonical phone-primary user.
            for key, uid in list(store.identity_index.items()):
                if uid == actor_user_id:
                    store.identity_index[key] = existing_uid
            for tok, uid in list(store.tokens.items()):
                if uid == actor_user_id:
                    store.tokens[tok] = existing_uid
            store.users[actor_user_id]["status"] = "merged"
            target_uid = existing_uid
        else:
            store.users[actor_user_id]["phone_e164"] = phone_e164
            store.phone_index[phone_e164] = actor_user_id
            if store.get_balance_seconds(actor_user_id) == 0:
                store.grant_initial_minutes(actor_user_id, actor_school_id)
            target_uid = actor_user_id
        return {
            "canonical_user_id": target_uid,
            "phone_e164": phone_e164,
            "balance_seconds": store.get_balance_seconds(target_uid),
        }

    factory = get_session_factory()
    with factory() as session:
        current = session.get(User, actor_user_id)
        if current is None or current.status != "active":
            raise ServiceError(401, "INVALID_TOKEN")
        canonical = _pg_user_by_phone(session, phone_e164)
        if canonical is not None and canonical.id != current.id:
            # Move every identity of the anonymous account onto the canonical
            # user; a colliding (provider, provider_uid) row is dropped first so
            # the unique constraint never blocks the merge.
            for ide in session.execute(
                select(UserIdentity).where(UserIdentity.user_id == current.id)
            ).scalars():
                duplicate = session.execute(
                    select(UserIdentity.id).where(
                        UserIdentity.provider == ide.provider,
                        UserIdentity.provider_uid == ide.provider_uid,
                        UserIdentity.user_id == canonical.id,
                    )
                ).scalar_one_or_none()
                if duplicate is not None:
                    session.delete(ide)
                else:
                    ide.user_id = canonical.id
            current.status = "merged"
            target_uid = canonical.id
            session.commit()
            # The merged account is inactive from now on: kill its tokens.
            revoke_all_user_tokens(current.id)
        else:
            current.phone_e164 = phone_e164
            has_phone_identity = session.execute(
                select(UserIdentity.id).where(
                    UserIdentity.user_id == current.id,
                    UserIdentity.provider == "phone",
                    UserIdentity.provider_uid == phone_e164,
                )
            ).scalar_one_or_none()
            if has_phone_identity is None:
                session.add(
                    UserIdentity(
                        id=new_id("ide"),
                        school_id=current.school_id,
                        user_id=current.id,
                        provider="phone",
                        provider_uid=phone_e164,
                    )
                )
            _grant_initial_minutes_pg(session, current.id, current.school_id)
            target_uid = current.id
            session.commit()
        balance = get_balance_seconds(target_uid)
    return {
        "canonical_user_id": target_uid,
        "phone_e164": phone_e164,
        "balance_seconds": balance,
    }


# ---------------------------------------------------------------------------
# Consent (M2)
# ---------------------------------------------------------------------------


def accept_consent(
    store: StateStore,
    actor_user_id: str,
    actor_school_id: str,
    policy_version: str,
) -> dict[str, Any]:
    """Record an append-only consent acceptance for the current policy version."""
    if policy_version != CURRENT_CONSENT_VERSION:
        raise ServiceError(400, "STALE_POLICY_VERSION")
    if not is_pg_enabled():
        store.users[actor_user_id]["consent_version"] = policy_version
        rec = {
            "id": new_id("cst"),
            "user_id": actor_user_id,
            "school_id": actor_school_id,
            "policy_version": policy_version,
            "action": "accepted",
            "created_at": utc_now_iso(),
        }
        store.consent_records.append(rec)
        return {"record_id": rec["id"], "policy_version": policy_version}

    factory = get_session_factory()
    with factory() as session:
        user = session.get(User, actor_user_id)
        if user is None:
            raise ServiceError(401, "INVALID_TOKEN")
        rec_id = new_id("cst")
        session.add(
            ConsentRecord(
                id=rec_id,
                school_id=actor_school_id,
                user_id=actor_user_id,
                policy_version=policy_version,
                action="accepted",
            )
        )
        user.consent_version = policy_version
        session.commit()
    return {"record_id": rec_id, "policy_version": policy_version}


def withdraw_consent(
    store: StateStore,
    actor_user_id: str,
    actor_school_id: str,
) -> dict[str, Any]:
    """Withdraw consent -> delete messages/plans now, revoke tokens, and leave
    a ``pending`` deletion request for the async purge worker (sessions,
    reports, proof rows + files)."""
    if not is_pg_enabled():
        store.users[actor_user_id]["consent_version"] = None
        store.consent_records.append(
            {
                "id": new_id("cst"),
                "user_id": actor_user_id,
                "school_id": actor_school_id,
                "policy_version": CURRENT_CONSENT_VERSION,
                "action": "withdrawn",
                "created_at": utc_now_iso(),
            }
        )
        # Cascade purge personal conversation & plan records.
        store.chat_messages = [
            m for m in store.chat_messages if m["user_id"] != actor_user_id
        ]
        for pid in [
            k for k, v in store.action_plans.items() if v["user_id"] == actor_user_id
        ]:
            del store.action_plans[pid]
        # ``pending`` keeps the async purge worker in charge of the remaining
        # buckets (sessions / reports / proofs + files) and the final audit.
        del_req = {
            "id": new_id("del"),
            "user_id": actor_user_id,
            "school_id": actor_school_id,
            "trigger": "withdraw_consent",
            "status": "pending",
        }
        store.deletion_requests.append(del_req)
        revoke_all_user_tokens(actor_user_id)
        # Memory mode mirrors the PG ``token_invalid_before`` watermark so the
        # shared revocation check kills outstanding JWTs even when every other
        # jti entry was already cleaned up.
        store.users[actor_user_id]["token_invalid_before"] = utcnow()
        return {"deletion_request_id": del_req["id"]}

    factory = get_session_factory()
    with factory() as session:
        user = session.get(User, actor_user_id)
        if user is None:
            raise ServiceError(401, "INVALID_TOKEN")
        del_id = new_id("del")
        session.add(
            ConsentRecord(
                id=new_id("cst"),
                school_id=actor_school_id,
                user_id=actor_user_id,
                policy_version=CURRENT_CONSENT_VERSION,
                action="withdrawn",
            )
        )
        session.execute(delete(ChatMessage).where(ChatMessage.user_id == actor_user_id))
        session.execute(delete(ActionPlan).where(ActionPlan.user_id == actor_user_id))
        # ``pending``: the data-purge worker finishes chat_sessions /
        # session_reports / payment_proofs (+ files) and flips this to purged.
        session.add(
            DeletionRequest(
                id=del_id,
                school_id=actor_school_id,
                user_id=actor_user_id,
                trigger="withdraw_consent",
                status="pending",
            )
        )
        user.consent_version = None
        session.commit()
    # Move the token watermark past every outstanding JWT (users.token_invalid_before).
    revoke_all_user_tokens(actor_user_id)
    return {"deletion_request_id": del_id}
