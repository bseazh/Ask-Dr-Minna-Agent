"""Domain 1: Auth & Consent (M1 Identity/Merge + M2 Disclaimer/Withdraw).

Transport layer only: request models, HTTP mapping and the JWT-bearing
responses. All persistence lives in ``service.py`` (dual-mode memory/postgres).
"""
from __future__ import annotations

import functools
from typing import Any, Callable

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from minna.domains.admin_users import service as admin_users_service
from minna.domains.auth_consent import service
from minna.shared import login_throttle
from minna.shared.contracts import CURRENT_CONSENT_VERSION, ActorContext, UserRole
from minna.shared.deps import get_current_actor, get_optional_actor, get_store
from minna.domains.sessions_ledger.router import require_internal_token
from minna.shared.store import StateStore

router = APIRouter(tags=["domain:auth_consent"])


class SmsSendRequest(BaseModel):
    phone_e164: str
    school_id: str = "sz_pilot"


class PhoneLoginRequest(BaseModel):
    """WP2 step 3 (A9): no ``role`` / ``school_id`` here any more.

    Both were the self-service privilege escalation (a request picked its own
    role and school); OTP login now creates parents only, in the default
    pilot school. Extra fields from legacy clients are ignored by the
    default Pydantic config instead of erroring.
    """

    phone_e164: str
    otp_code: str = "000000"


class RegisterRequest(BaseModel):
    """WP2 step 6 (A9): invite-code registration.

    The school comes from the invite, never from the request; the fixed dev
    OTP is gone from registration (it remains only on the parent OTP login).
    Legacy extra fields (``otp_code`` / ``school_id`` / ``display_name``)
    are ignored by the default Pydantic config instead of erroring.
    """

    phone: str
    country_code: str = "+86"
    password: str
    invite_code: str


class RegisterResponse(BaseModel):
    access_token: str
    user_id: str
    role: str
    school_id: str
    needs_consent: bool
    balance_seconds: int


class GuestEntryResponse(BaseModel):
    """访客入口响应（AC-AU-09）：前六个字段与登录响应同形，``guest`` 恒为 true。"""

    access_token: str
    user_id: str
    role: str
    school_id: str
    needs_consent: bool
    balance_seconds: int
    guest: bool = True


class InternalIdentityVerifyRequest(BaseModel):
    """Engine->business API token check (FR-005). Bare bearer token, no PII."""

    token: str


class ConsentAcceptRequest(BaseModel):
    policy_version: str = CURRENT_CONSENT_VERSION
    # B3 (UI 对齐 2026-12-24): 「你希望 AI 分身怎么称呼你？」 — optional ≤12-char
    # answer captured on the consent page; validated (trim/length) in service.
    nickname: str | None = None


class SmsSendResponse(BaseModel):
    sent: bool
    backend: str
    expires_in_seconds: int
    message_zh: str
    message_en: str


class PhoneLoginResponse(BaseModel):
    access_token: str
    user_id: str
    role: str
    school_id: str
    needs_consent: bool
    balance_seconds: int


class ConsentGroup(BaseModel):
    """One explainer card on the consent page (G-23: three grouped cards)."""

    key: str
    title_zh: str
    title_en: str
    items_zh: list[str]
    items_en: list[str]


class ConsentLatestResponse(BaseModel):
    policy_version: str
    title_zh: str
    title_en: str
    summary_zh: str
    summary_en: str
    body_zh: list[str]
    body_en: list[str]
    groups: list[ConsentGroup] = []
    # B3 (UI 对齐 2026-12-24): personalised fields — filled only when the
    # caller carries a valid bearer (the endpoint stays public otherwise).
    accepted: bool = False
    nickname: str | None = None


class ConsentAcceptResponse(BaseModel):
    accepted: bool
    policy_version: str
    record_id: str


class ConsentWithdrawResponse(BaseModel):
    withdrawn: bool
    deletion_request_id: str


class MeResponse(BaseModel):
    """Spec 16 M-A1: masked profile for the parent-side global header."""

    user_id: str
    display_account: str
    phone_masked: str | None = None
    role: str
    school_id: str
    balance_seconds: int
    consent_version: str | None = None
    # AC-AU-09：访客标记（带 provider='guest' 身份行即为 true）；访客的
    # display_account 固定 "guest"、phone_masked 为 null。
    guest: bool = False


def _api(handler: Callable[..., Any]) -> Callable[..., Any]:
    """Translate a domain ServiceError into an HTTPException for the client."""

    @functools.wraps(handler)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        try:
            return handler(*args, **kwargs)
        except service.ServiceError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.payload) from exc

    return wrapper


@router.get(
    "/api/v1/auth/me",
    summary="当前登录用户的脱敏信息：全局顶栏账号中心（Spec 16 M-A1）",
    response_model=MeResponse,
)
@_api
def get_me(
    actor: ActorContext = Depends(get_current_actor),
    store: StateStore = Depends(get_store),
):
    """Masked profile of the signed-in user for ``ParentHeader.vue``.

    Pairs with the parent-side actions that already exist: password changes via
    ``POST /api/v1/auth/password/set`` and consent withdrawal via
    ``POST /api/v1/consent/withdraw``. The raw E.164 never leaves the API —
    only the masked form does.
    """
    user = service.get_user_by_id(store, actor.user_id)
    if not user:
        raise HTTPException(status_code=401, detail={"code": "INVALID_TOKEN"})
    phone_e164 = user.get("phone_e164")
    phone_masked = service.mask_phone_e164(phone_e164)
    # AC-AU-09：访客没有手机号也没有用户名，展示账号固定为 "guest"。
    is_guest = service.is_guest_user(actor.user_id)
    return {
        "user_id": actor.user_id,
        "display_account": service.GUEST_DISPLAY_ACCOUNT
        if is_guest
        else admin_users_service.get_display_account(
            store, actor.user_id, fallback_label=phone_masked or actor.user_id
        ),
        "phone_masked": phone_masked,
        "role": user.get("role") or actor.role.value,
        "school_id": user.get("school_id") or actor.school_id,
        "balance_seconds": service.get_balance_seconds(actor.user_id),
        "consent_version": user.get("consent_version"),
        "guest": is_guest,
    }


@router.post(
    "/api/v1/auth/sms/send",
    summary="发送短信验证码（dev 后端不回显真实验证码）",
    response_model=SmsSendResponse,
)
@_api
def send_sms_code(req: SmsSendRequest):
    """Send an OTP; the dev backend never echoes the real code in the response."""
    return service.send_sms_otp(service.normalize_phone_or_account(req.phone_e164))


@router.post(
    "/api/v1/auth/sms/verify",
    summary="手机号验证码登录：仅家长；签发 JWT 并返回会话额度",
    response_model=PhoneLoginResponse,
)
@_api
def login_with_phone(req: PhoneLoginRequest, store: StateStore = Depends(get_store)):
    """Phone number is the canonical unique business primary key (M1).

    WP2 step 3 (A9): parents only, role/school are never taken from the
    request. Staff accounts must use password login.

    WP2 step 4 (A9-3): OTP guesses share the same failure counter as the
    password path — keyed by the user id when the phone already has an
    account, else by the phone string. A wrong code counts, the 6th attempt
    on a locked bucket answers 429 before the code is checked, and a
    successful login clears the counter.
    """
    phone_e164 = service.normalize_phone_or_account(req.phone_e164)
    throttle_key = service.resolve_user_id_by_phone(phone_e164) or phone_e164
    if login_throttle.is_locked(throttle_key):
        raise HTTPException(status_code=429, detail={"code": "TOO_MANY_ATTEMPTS"})
    invalid_otp = len(req.otp_code) < 4
    if not invalid_otp:
        try:
            service.verify_otp_code(req.otp_code)
        except service.ServiceError as exc:
            if exc.payload.get("code") != "INVALID_OTP":
                raise
            invalid_otp = True
    if invalid_otp:
        login_throttle.record_failure(throttle_key)
        raise HTTPException(status_code=400, detail={"code": "INVALID_OTP"})
    user = service.login_with_phone(
        store, phone_e164, service.DEFAULT_PILOT_SCHOOL_ID, UserRole.PARENT
    )
    token = service.issue_access_token(store, user)
    login_throttle.reset_attempts(throttle_key)
    return {
        "access_token": token,
        "user_id": user["id"],
        "role": user["role"],
        "school_id": user["school_id"],
        "needs_consent": user["role"] == UserRole.PARENT.value
        and user.get("consent_version") != CURRENT_CONSENT_VERSION,
        "balance_seconds": service.get_balance_seconds(user["id"]),
    }


@router.post(
    "/api/v1/auth/register",
    summary="邀请码注册家长账号：设登录密码并领取 20 分钟面对面额度",
    response_model=RegisterResponse,
)
@_api
def register_phone_account(req: RegisterRequest, store: StateStore = Depends(get_store)):
    """Invite-code registration per WP2 step 6 (A9): create the parent in the
    invite's school, set the PBKDF2 password, grant the idempotent 1200s
    welcome balance and return a JWT. Existing phones are a 409 — registration
    never back-fills passwords onto old accounts any more."""
    result = admin_users_service.register_phone_account(
        store,
        phone=req.phone,
        country_code=req.country_code,
        password=req.password,
        invite_code=req.invite_code,
    )
    user = result["user"]
    token = service.issue_access_token(store, user)
    return {
        "access_token": token,
        "user_id": user["id"],
        "role": user["role"],
        "school_id": user["school_id"],
        "needs_consent": user["role"] == UserRole.PARENT.value
        and user.get("consent_version") != CURRENT_CONSENT_VERSION,
        "balance_seconds": result["balance_seconds"],
    }


@router.post(
    "/api/v1/auth/guest",
    summary="访客入口：免手机号/密码/邀请码，新建一个独立的家长账号并签发令牌（默认关闭）",
    response_model=GuestEntryResponse,
)
@_api
def enter_as_guest(store: StateStore = Depends(get_store)):
    """点链接即以访客身份进入（AC-AU-09）。公开接口，没有请求体。

    每次调用都是一个全新的无手机号家长账号（对话 / 记忆 / 额度完全隔离），
    签发与登录同一个 JWT。角色和学校不从请求里取——这里根本没有请求体。
    开关 ``MINNA_GUEST_ENTRY_ENABLED`` 未打开时是 404 ``GUEST_ENTRY_DISABLED``，
    当日访客数到上限时是 429 ``GUEST_DAILY_LIMIT_REACHED``；两种情况都不建数据。
    判断全在 ``service.create_guest_account``，这里只做传输层。
    """
    result = service.create_guest_account(store)
    user = result["user"]
    token = service.issue_access_token(store, user)
    return {
        "access_token": token,
        "user_id": user["id"],
        "role": user["role"],
        "school_id": user["school_id"],
        "needs_consent": user["role"] == UserRole.PARENT.value
        and user.get("consent_version") != CURRENT_CONSENT_VERSION,
        "balance_seconds": result["balance_seconds"],
        "guest": True,
    }


# G-23: the customer mockup shows three explainer cards ("About the avatar" /
# "About your data" / "About names"), while the policy body is a flat list of
# sentences whose group openers carry a "关于 X：" / "About X:" prefix. Group
# markers below cut the flat list into cards at those openers; the prefix is
# stripped from the item so the card heading does not repeat it. If any item
# fails to match (WP7 rewording drops a prefix), groups come back empty and
# the frontend falls back to the flat list — grouping never misplaces a line.
_CONSENT_GROUP_MARKERS = [
    ("avatar", "关于 AI 分身", "About the avatar"),
    ("data", "关于你的资料", "About your data"),
    ("names", "关于称呼", "About names"),
]

# WP7 (A12, Q-2): the whole policy text lives here as one place, so the final
# wording from Dr Minna's side only ever replaces these strings. Current
# wording follows the accepted A12 direction: the avatar answers MAINLY from
# the library and falls back to general parenting knowledge with a reminder
# to consult a professional — the old "answers only from the library" claim
# did not match the actual retrieval behaviour (M2 of the tuning spec).
_CONSENT_TITLE_ZH = "开始之前，请先读一读"
_CONSENT_TITLE_EN = "Before we start, please read this"
_CONSENT_SUMMARY_ZH = (
    "和你聊天的是 Dr Minna 的 AI 分身，不是 Dr Minna 本人。"
    "它的回答由人工智能生成，主要根据 Dr Minna 的内容和资料库回答；"
    "资料库没有覆盖时，会按一般育儿常识回答，并提醒你咨询专业人士。"
)
_CONSENT_SUMMARY_EN = (
    "You are talking to the Dr Minna avatar, not Dr Minna herself. "
    "Replies are AI-generated and drawn mainly from Dr Minna's own content and library; "
    "when the library does not cover a topic, the avatar answers from general "
    "parenting knowledge and reminds you to consult a professional."
)
_CONSENT_BODY_ZH = [
    "关于 AI 分身：和你聊天的是 Dr Minna 的 AI 分身，不是 Dr Minna 本人。它的回答由人工智能生成。Dr Minna 会不时查看聊天记录。",
    "AI 分身主要根据 Dr Minna 的内容和资料库回答；资料库没有覆盖时，会按一般育儿常识回答，并提醒你咨询专业人士。",
    "AI 分身提供一般的育儿知识和支持，不能代替诊断、治疗或心理咨询。它的回答也可能出错，重要的决定请咨询专业人士。",
    "遇到紧急情况，请马上拨打 999（香港、澳门），或 110、120（内地）。",
    "关于你的资料：你的资料会加密保存，只有获得授权的工作人员才能查看。",
    "你和 AI 分身的聊天记录会保存下来。我们会先删除里面的个人资料，例如名字、电话、地址和学校名称，再用这些记录来改进 Dr Minna 的 AI 分身。",
    "如果聊天中出现紧急情况，AI 分身会标记这段对话，并马上通知 Dr Minna 或当值的工作人员。这段对话会保留下来，方便工作人员之后跟进你和孩子的情况。",
    "你自己选择记下的计划，随时可以修改或删除。",
    "学校只会看到所有家长合在一起的统计数据，用来了解这个平台对家长有没有帮助。学校看不到任何一位家长或孩子的资料，也看不到你们聊了什么。",
    "关于称呼：请不要说出孩子的真实姓名。聊到孩子时，只需要说孩子的年龄和小名。你也不用用自己的真名，可以用一个昵称。",
]
_CONSENT_BODY_EN = [
    "About the avatar: you are talking to the Dr Minna avatar, not Dr Minna herself. "
    "Replies are AI-generated and Dr Minna reviews chats from time to time.",
    "The avatar answers mainly from Dr Minna's own content and library; when the "
    "library does not cover a topic, it answers from general parenting knowledge "
    "and reminds you to consult a professional.",
    "It offers general parenting knowledge and support; it cannot replace diagnosis, "
    "treatment or counselling and it can be wrong. Consult a professional for important decisions.",
    "In an emergency call 999 (Hong Kong, Macau) or 110 / 120 (mainland China) immediately.",
    "About your data: your data is stored encrypted and only authorised staff can view it.",
    "Chats are kept; personal details such as names, phone numbers, addresses and school names "
    "are removed before the records are used to improve the avatar.",
    "If a chat suggests an emergency, the avatar flags it and alerts Dr Minna or the staff member "
    "on call; the conversation is kept so staff can follow up.",
    "Plans you choose to save can be edited or deleted at any time.",
    "The school sees only combined statistics; it cannot see any parent or child data or any chat.",
    "About names: never share your child's real name — age and a nickname are enough. "
    "You may use a nickname instead of your real name too.",
]


def _split_consent_groups(body_zh: list[str], body_en: list[str]) -> list[ConsentGroup]:
    if len(body_zh) != len(body_en):
        return []
    groups: list[ConsentGroup] = []
    for zh_item, en_item in zip(body_zh, body_en):
        matched = next(
            (
                (key, title_zh, title_en)
                for key, title_zh, title_en in _CONSENT_GROUP_MARKERS
                if zh_item.startswith(f"{title_zh}：") or en_item.startswith(f"{title_en}:")
            ),
            None,
        )
        if matched is None:
            # A non-opener line belongs to the current card; before any opener
            # there is no card to hold it, so grouping is unsafe -> fall back.
            if not groups:
                return []
        else:
            key, title_zh, title_en = matched
            groups.append(
                ConsentGroup(key=key, title_zh=title_zh, title_en=title_en,
                             items_zh=[], items_en=[])
            )
            # Strip the opener prefix so the card heading does not repeat it.
            zh_item = zh_item[len(f"{title_zh}：") :]
            en_item = en_item[len(f"{title_en}:") :].lstrip()
        target = groups[-1]
        target.items_zh.append(zh_item)
        target.items_en.append(en_item)
    # All three cards must have been opened, in marker order, exactly once.
    if [g.key for g in groups] != [key for key, _, _ in _CONSENT_GROUP_MARKERS]:
        return []
    return groups


@router.get(
    "/api/v1/consent/latest",
    summary="获取当前版本知情同意书文案（中英双语；带令牌时附带称呼与已同意状态）",
    response_model=ConsentLatestResponse,
)
@_api
def get_latest_consent(
    actor: ActorContext | None = Depends(get_optional_actor),
):
    """Policy copy stays public; a valid bearer adds the personal fields.

    B3 (UI 对齐 2026-12-24): ``accepted`` tells the consent page whether the
    caller has already accepted the current version (direct visit after
    consenting must render the 「你已同意」card instead of the form), and
    ``nickname`` hands the stored nickname back — B8 我的计划 reads it from
    here for the greeting (the consent form never pre-fills it; B3M3/B13).
    """
    return {
        "policy_version": CURRENT_CONSENT_VERSION,
        "title_zh": _CONSENT_TITLE_ZH,
        "title_en": _CONSENT_TITLE_EN,
        "summary_zh": _CONSENT_SUMMARY_ZH,
        "summary_en": _CONSENT_SUMMARY_EN,
        "body_zh": _CONSENT_BODY_ZH,
        "body_en": _CONSENT_BODY_EN,
        "groups": [
            g.model_dump()
            for g in _split_consent_groups(_CONSENT_BODY_ZH, _CONSENT_BODY_EN)
        ],
        "accepted": bool(
            actor is not None
            and actor.role == UserRole.PARENT
            and actor.consent_version == CURRENT_CONSENT_VERSION
        ),
        "nickname": actor.nickname if actor is not None else None,
    }


@router.post(
    "/api/v1/consent/accept",
    summary="记录当前策略版本的家长同意（append-only）",
    response_model=ConsentAcceptResponse,
)
@_api
def accept_consent(
    req: ConsentAcceptRequest,
    actor: ActorContext = Depends(get_current_actor),
    store: StateStore = Depends(get_store),
):
    """B3: ``nickname`` (optional ≤12 chars, trimmed in the service) is stored
    on the users row next to ``consent_version``; anonymous / stale-version
    behaviour is unchanged."""
    result = service.accept_consent(
        store, actor.user_id, actor.school_id, req.policy_version, nickname=req.nickname
    )
    return {
        "accepted": True,
        "policy_version": result["policy_version"],
        "record_id": result["record_id"],
    }


@router.post(
    "/api/v1/consent/withdraw",
    summary="撤回同意：级联删除数据并吊销全部令牌",
    response_model=ConsentWithdrawResponse,
)
@_api
def withdraw_consent(
    actor: ActorContext = Depends(get_current_actor),
    store: StateStore = Depends(get_store),
):
    """Withdraw consent -> cascade delete user messages/plans and revoke active tokens."""
    result = service.withdraw_consent(store, actor.user_id, actor.school_id)
    return {"withdrawn": True, "deletion_request_id": result["deletion_request_id"]}


# ---------------------------------------------------------------------------
# FR-005 / D-18: engine-facing identity verification (transition design).
# The engine forwards the parent bearer token here when an avatar session is
# created; the returned identity is the only one it may bind to the ledger.
# Same shared-secret gate as the sessions ledger internal surface.
# ---------------------------------------------------------------------------


@router.post(
    "/api/v1/internal/identity/verify",
    summary="引擎侧只读：校验家长令牌，返回可信身份（请求体身份一律不采信）",
    dependencies=[Depends(require_internal_token)],
)
@_api
def internal_verify_identity(req: InternalIdentityVerifyRequest):
    return service.verify_parent_token(req.token)
