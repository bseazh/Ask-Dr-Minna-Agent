"""PostgreSQL persistence for the auth & consent domain.

Spec 02 Step 2/3. Every public function writes and reads straight through
SQLAlchemy against ``users`` / ``user_identities`` / ``consent_records`` /
``deletion_requests`` / ``minute_ledger`` (append-only, INSERT only) /
``chat_messages`` / ``action_plans``; the router stays transport-only.

Business rules (Spec 02 redlines):
- ``users.phone_e164`` is the canonical unique primary key; merging re-points
  every identity of the anonymous account onto the phone-primary account and
  never loses balance or action plans.
- 访客账号（AC-AU-09）是上一条的唯一例外：``phone_e164`` 为 NULL，靠
  ``provider='guest'`` 身份行标记，之后也无法再登录。
- Withdrawing consent cascades into message/plan deletion and revocation of
  every active token; the ``deletion_requests`` row starts ``pending`` so the
  data-purge worker finishes ``chat_sessions`` / ``session_reports`` /
  ``payment_proofs`` (+ stored files) and flips it to ``purged``.
"""
from __future__ import annotations

import logging
import os
import re
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import delete, func, select, text
from sqlalchemy.exc import IntegrityError

from minna.db.adapters import get_otp_provider
from minna.db.models import (
    ActionPlan,
    ChatMessage,
    ConsentRecord,
    DeletionRequest,
    MinuteLedger,
    User,
    UserIdentity,
)
from minna.db.session import get_session_factory
from minna.shared.contracts import (
    CURRENT_CONSENT_VERSION,
    MONTHLY_DEFAULT_SECONDS,
    UserRole,
)
from minna.shared.identity import (
    deletion_block_reason,
    lookup_user,
    register_token_jti,
    revoke_all_user_tokens,
    token_is_revoked,
)
from minna.shared.security import create_access_token, decode_access_token, is_production_env
from minna.shared.store import StateStore, new_id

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

logger = logging.getLogger("minna.auth_consent")

# WP2 step 3: a phone-created account always lands in the default pilot
# school; the request can no longer pick one (school comes from the invite
# code at registration instead).
DEFAULT_PILOT_SCHOOL_ID = "sz_pilot"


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
    if _HKMO_DIGITS_RE.match(cleaned):
        # Spec 14 T1.2: with the mainland default a bare 8-digit number is a
        # Hong Kong / Macao number the user typed without a country code.
        return f"+852{cleaned}"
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
    """Sign a JWT and register its jti so revocation stays effective."""
    token = create_access_token(user)
    claims = decode_access_token(token) or {}
    jti = claims.get("jti")
    if jti:
        register_token_jti(str(jti), user["id"])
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
    """WP2 step 3 (A2): production never accepts the fixed dev codes.

    The env switch still governs dev/test/staging, but a production
    environment is forced off regardless of what the env says — the fixed
    codes are guessable and would otherwise hand out parent tokens.
    """
    if is_production_env():
        return False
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
    revoked, blocked by an accepted delete request (D-F14-2:
    ``ACCOUNT_DELETING`` / ``ACCOUNT_DELETED``), or the account is inactive.
    Mirrors ``get_current_actor`` without the FastAPI dependency wiring so the
    engine-facing internal endpoint can reuse the exact same rules.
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
    # D-F14-2: same gate and same position as get_current_actor — after the
    # account is resolved, before the plain status check.
    reason = deletion_block_reason(user["id"])
    if reason:
        raise ServiceError(401, reason)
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
    with get_session_factory()() as session:
        row = session.execute(
            select(MinuteLedger)
            .where(MinuteLedger.user_id == user_id)
            .order_by(MinuteLedger.created_at.desc(), MinuteLedger.id.desc())
            .limit(1)
        ).scalar_one_or_none()
        return int(row.balance_after_seconds) if row is not None else 0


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
        "nickname": row.nickname,
        "status": row.status,
    }


def get_user_by_id(store: StateStore, user_id: str) -> dict[str, Any] | None:
    """Fetch one user record; ``None`` when missing."""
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


def resolve_user_id_by_phone(phone_e164: str) -> str | None:
    """Existing account's user id for a phone, else ``None`` (WP2 step 4).

    The login failure counter keys by user id whenever the phone resolves to
    an account, so the OTP path and the password path share one bucket per
    account even though they receive differently shaped payloads.
    """
    with get_session_factory()() as session:
        row = _pg_user_by_phone(session, phone_e164)
        return row.id if row is not None else None


def login_with_phone(
    store: StateStore,
    phone_e164: str,
    school_id: str,
    role: UserRole,
) -> dict[str, Any]:
    """Phone number is the canonical unique business primary key (M1).

    WP2 step 3 closes the A9 bypass (spec A9-1/A9-2): the request no longer
    picks the role or the school. A fresh phone always lands as a parent in
    the default pilot school; an existing staff account cannot sign in via
    OTP at all — password login is the only staff path. ``school_id`` /
    ``role`` stay in the signature so router call sites keep compiling, but
    they are ignored beyond the parent default.

    The number is validated *before* it reaches ``users.phone_e164``
    (VARCHAR(20)): a hostile or oversized string must be a 400, never a
    database-level truncation error.
    """
    if not is_valid_e164(phone_e164):
        raise ServiceError(400, "INVALID_PHONE_FORMAT", phone=str(phone_e164)[:20])
    factory = get_session_factory()
    with factory() as session:
        row = _pg_user_by_phone(session, phone_e164)
        if row is not None and row.role != UserRole.PARENT.value:
            raise ServiceError(403, "OTP_PARENT_ONLY")
        if row is not None:
            # D-F14-2: an existing account with an accepted delete request (or
            # the executed tombstone) cannot sign in again — a fresh OTP must
            # never hand out a new token for an account being deleted.
            reason = deletion_block_reason(row.id)
            if reason:
                raise ServiceError(403, reason)
        if row is None:
            uid = new_id("usr")
            school_id = DEFAULT_PILOT_SCHOOL_ID
            role = UserRole.PARENT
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
            _grant_initial_minutes_pg(session, uid, school_id)
            session.commit()
        return _user_dict(row)


# ---------------------------------------------------------------------------
# 访客入口（AC-AU-09）：点链接即入，不需要手机号 / 密码 / 邀请码
# ---------------------------------------------------------------------------

# 开关默认关闭，而且是显式 opt-in：只有 1/true/on/yes（大小写不敏感）算打开，
# 未设置或其它任何值一律视为关闭。读法同 ``fixed_otp_enabled``（环境变量名提成
# 常量 + 去空白转小写后查集合），只是极性相反——那边默认开、这边默认关。
GUEST_ENTRY_ENABLED_ENV = "MINNA_GUEST_ENTRY_ENABLED"
_TRUTHY = frozenset({"1", "true", "on", "yes"})

# 每日上限：一个 UTC+8 自然日内最多新建多少个访客账号；非法值回退默认 100。
GUEST_DAILY_LIMIT_ENV = "MINNA_GUEST_DAILY_LIMIT"
DEFAULT_GUEST_DAILY_LIMIT = 100

# 访客标记：``user_identities`` 里的一行 (provider='guest', provider_uid=<用户 id>)。
GUEST_PROVIDER = "guest"
# 访客在 /auth/me 里的展示账号：没有手机号也没有用户名，固定显示这个。
GUEST_DISPLAY_ACCOUNT = "guest"

# 每日上限的统计口径：按「访客标记行」的 ``created_at`` 计（建号事务里的 now()，
# 与 ``users.created_at`` 同一时刻），落在 UTC+8 自然日 [零点, 次日零点) 内的行数。
# 选标记行而不是 users 行：标记行本身就是「访客」的定义，不必再联表。
GUEST_DAY_TZ = timezone(timedelta(hours=8))
# 事务级 advisory 锁的键：把「计数 → 建号」串行化，多路并发进入时上限不会被超发
# （口径同邀请码核销 / member_cap 的 N3 先例）。
_GUEST_LIMIT_LOCK_KEY = "guest_entry:daily_limit"


def guest_entry_enabled() -> bool:
    """访客开关：只有显式的 1/true/on/yes 才算打开，未设置一律关闭。"""
    return os.environ.get(GUEST_ENTRY_ENABLED_ENV, "").strip().lower() in _TRUTHY


def guest_daily_limit() -> int:
    """每日访客上限：非负整数照用（0 = 运营临时关门），未设置或非法值回退默认 100。"""
    raw = os.environ.get(GUEST_DAILY_LIMIT_ENV, "").strip()
    return int(raw) if raw.isdigit() else DEFAULT_GUEST_DAILY_LIMIT


def guest_day_window_utc(now: datetime | None = None) -> tuple[datetime, datetime]:
    """``now`` 所在的 UTC+8 自然日，换算成 UTC 上的左闭右开区间 ``[start, end)``。"""
    moment = now or datetime.now(timezone.utc)
    local_midnight = moment.astimezone(GUEST_DAY_TZ).replace(
        hour=0, minute=0, second=0, microsecond=0
    )
    start_utc = local_midnight.astimezone(timezone.utc)
    return start_utc, start_utc + timedelta(days=1)


def is_guest_user(user_id: str) -> bool:
    """该用户带 ``provider='guest'`` 身份行即为访客（``/auth/me`` 的 ``guest`` 标记）。"""
    with get_session_factory()() as session:
        row = session.execute(
            select(UserIdentity.id)
            .where(UserIdentity.user_id == user_id, UserIdentity.provider == GUEST_PROVIDER)
            .limit(1)
        ).scalar_one_or_none()
        return row is not None


def _count_guests_created_between(session, start_utc: datetime, end_utc: datetime) -> int:
    """``[start_utc, end_utc)`` 内新建的访客数（按访客标记行的 ``created_at``）。"""
    return int(
        session.execute(
            select(func.count())
            .select_from(UserIdentity)
            .where(
                UserIdentity.provider == GUEST_PROVIDER,
                UserIdentity.created_at >= start_utc,
                UserIdentity.created_at < end_utc,
            )
        ).scalar_one()
    )


def create_guest_account(store: StateStore) -> dict[str, Any]:
    """新建一个独立的访客家长账号并发放欢迎额度（AC-AU-09）。

    - 开关未打开 -> 404 ``GUEST_ENTRY_DISABLED``：接口当它不存在，一行数据都不建；
    - 当日（UTC+8 自然日）访客数已达上限 -> 429 ``GUEST_DAILY_LIMIT_REACHED``，同样不建数据。

    每次调用都是一个全新的账号：``phone_e164`` 为 NULL（没有手机号 / 密码 / 邀请
    码，之后也无法再登录——设计如此）；角色和学校写死为家长 + 默认试点校，本接口
    没有请求体，什么都不从请求里取；``consent_version`` 留 NULL，访客必须自己走
    知情同意，这里绝不替他同意。欢迎额度复用 ``_grant_initial_minutes_pg``：和
    注册 / OTP 登录是同一条幂等账本行，不是另写的一套。
    """
    if not guest_entry_enabled():
        raise ServiceError(404, "GUEST_ENTRY_DISABLED")
    limit = guest_daily_limit()
    day_start_utc, day_end_utc = guest_day_window_utc()
    school_id = DEFAULT_PILOT_SCHOOL_ID
    with get_session_factory()() as session:
        # 先取事务级 advisory 锁再计数：锁在提交 / 回滚时自动释放，所以「计数 →
        # 建号」是一个串行化整体，多路并发进入时不会各自读到旧计数而超发。
        session.execute(
            text("SELECT pg_advisory_xact_lock(hashtext(:key))"),
            {"key": _GUEST_LIMIT_LOCK_KEY},
        )
        if _count_guests_created_between(session, day_start_utc, day_end_utc) >= limit:
            raise ServiceError(429, "GUEST_DAILY_LIMIT_REACHED")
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
                provider=GUEST_PROVIDER,
                provider_uid=uid,
            )
        )
        session.flush()
        _grant_initial_minutes_pg(session, uid, school_id)
        session.commit()
        user = _user_dict(session.get(User, uid))
    return {"user": user, "balance_seconds": get_balance_seconds(uid)}


# ---------------------------------------------------------------------------
# Consent (M2)
# ---------------------------------------------------------------------------


def accept_consent(
    store: StateStore,
    actor_user_id: str,
    actor_school_id: str,
    policy_version: str,
    nickname: str | None = None,
) -> dict[str, Any]:
    """Record an append-only consent acceptance for the current policy version.

    ``nickname`` (B3, UI 对齐 2026-12-24) is the optional 「你希望 AI 分身怎么
    称呼你？」answer: trimmed, at most 12 chars, empty-after-trim stored as
    NULL. It rides on the ``users`` row (like ``consent_version``) so the
    avatar can greet the parent by it later (B8 我的计划).
    """
    if policy_version != CURRENT_CONSENT_VERSION:
        raise ServiceError(400, "STALE_POLICY_VERSION")
    clean_nickname = (nickname or "").strip()
    if len(clean_nickname) > 12:
        raise ServiceError(400, "NICKNAME_TOO_LONG", nickname=clean_nickname[:12])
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
        user.nickname = clean_nickname or None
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
        # B3: the nickname is personal data captured at the consent gate —
        # withdrawal deletes everything, so it goes with the rest.
        user.nickname = None
        session.commit()
    # Phase 2 (Spec N-6): the parent's OpenViking copies die with the consent.
    # Queueing the upstream deletions is DB-only, so it cannot fail because
    # OpenViking is down — the rows are registered ``pending`` and the worker
    # retries them until they succeed (never silent, always queryable).
    # MUST run before the async purge removes the conversation rows: the
    # session ids are read from ``chat_sessions`` here.
    try:
        from minna.domains.memory_commit import service as memory_commit_service

        memory_commit_service.enqueue_purge_jobs_for_user(
            actor_user_id, actor_school_id,
            reason_code=memory_commit_service.REASON_WITHDRAWN,
        )
    except Exception as exc:  # noqa: BLE001 - withdrawal itself must not break
        logger.warning(
            "memory_commit purge queue failed user_hash=%s reason=%s",
            actor_user_id[:20], str(exc)[:200],
        )
    # Move the token watermark past every outstanding JWT (users.token_invalid_before).
    revoke_all_user_tokens(actor_user_id)
    return {"deletion_request_id": del_id}
