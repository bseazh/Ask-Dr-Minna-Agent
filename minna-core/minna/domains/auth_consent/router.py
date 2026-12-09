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
from minna.shared.contracts import CURRENT_CONSENT_VERSION, ActorContext, UserRole
from minna.shared.deps import get_current_actor, get_store
from minna.domains.sessions_ledger.router import require_internal_token
from minna.shared.store import StateStore

router = APIRouter(tags=["domain:auth_consent"])


class SmsSendRequest(BaseModel):
    phone_e164: str
    school_id: str = "sz_pilot"


class PhoneLoginRequest(BaseModel):
    phone_e164: str
    otp_code: str = "000000"
    school_id: str = "sz_pilot"
    role: UserRole = UserRole.PARENT


class RegisterRequest(BaseModel):
    """Spec 14 T1.2 mobile registration (pilot dev OTP defaults to 123456)."""

    phone: str
    country_code: str = "+86"
    password: str
    otp_code: str = "123456"
    school_id: str = "sz_pilot"
    display_name: str = ""


class RegisterResponse(BaseModel):
    access_token: str
    user_id: str
    role: str
    school_id: str
    needs_consent: bool
    balance_seconds: int


class WeChatLoginRequest(BaseModel):
    # Legacy clients post an already-anonymous openid; OAuth clients post a code.
    openid: str = ""
    code: str = ""
    school_id: str = "sz_pilot"


class MergePhoneRequest(BaseModel):
    phone_e164: str
    otp_code: str = "000000"


class InternalIdentityVerifyRequest(BaseModel):
    """Engine->business API token check (FR-005). Bare bearer token, no PII."""

    token: str


class ConsentAcceptRequest(BaseModel):
    policy_version: str = CURRENT_CONSENT_VERSION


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


class WeChatLoginResponse(BaseModel):
    access_token: str
    user_id: str
    openid: str
    needs_phone_bind: bool
    needs_consent: bool


class MergePhoneResponse(BaseModel):
    canonical_user_id: str
    phone_e164: str
    balance_seconds: int


class ConsentLatestResponse(BaseModel):
    policy_version: str
    title_zh: str
    title_en: str
    summary_zh: str
    summary_en: str
    body_zh: list[str]
    body_en: list[str]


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
    return {
        "user_id": actor.user_id,
        "display_account": admin_users_service.get_display_account(
            store, actor.user_id, fallback_label=phone_masked or actor.user_id
        ),
        "phone_masked": phone_masked,
        "role": user.get("role") or actor.role.value,
        "school_id": user.get("school_id") or actor.school_id,
        "balance_seconds": service.get_balance_seconds(actor.user_id),
        "consent_version": user.get("consent_version"),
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
    summary="手机号验证码登录：签发 JWT 并返回会话额度",
    response_model=PhoneLoginResponse,
)
@_api
def login_with_phone(req: PhoneLoginRequest, store: StateStore = Depends(get_store)):
    """Phone number is the canonical unique business primary key (M1)."""
    if len(req.otp_code) < 4:
        raise HTTPException(status_code=400, detail={"code": "INVALID_OTP"})
    service.verify_otp_code(req.otp_code)
    phone_e164 = service.normalize_phone_or_account(req.phone_e164)
    user = service.login_with_phone(store, phone_e164, req.school_id, req.role)
    token = service.issue_access_token(store, user)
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
    summary="手机号注册家长账号：设登录密码并领取 20 分钟面对面额度（试点 dev 验证码 123456）",
    response_model=RegisterResponse,
)
@_api
def register_phone_account(req: RegisterRequest, store: StateStore = Depends(get_store)):
    """Mobile registration per Spec 14 T1.2: create the parent, set the PBKDF2
    password, grant the idempotent 1200s welcome balance and return a JWT."""
    result = admin_users_service.register_phone_account(
        store,
        phone=req.phone,
        country_code=req.country_code,
        password=req.password,
        otp_code=req.otp_code,
        school_id=req.school_id,
        display_name=req.display_name,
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
    "/api/v1/auth/wechat/callback",
    summary="微信匿名登录：openid 直传或 OAuth code 换取",
    response_model=WeChatLoginResponse,
)
@_api
def login_with_wechat(req: WeChatLoginRequest, store: StateStore = Depends(get_store)):
    """Anonymous WeChat sign-in; prompts phone binding for billing/recovery."""
    openid = req.openid
    if req.code:
        openid = service.exchange_wechat_openid(req.code)
    if not openid:
        raise HTTPException(status_code=400, detail={"code": "INVALID_WECHAT_CODE"})
    user = service.login_with_wechat(store, openid, req.school_id)
    token = service.issue_access_token(store, user)
    return {
        "access_token": token,
        "user_id": user["id"],
        "openid": openid,
        "needs_phone_bind": user.get("phone_e164") is None,
        "needs_consent": user.get("consent_version") != CURRENT_CONSENT_VERSION,
    }


@router.post(
    "/api/v1/auth/merge-phone",
    summary="合并匿名/微信账号到既有手机主账号（保留额度）",
    response_model=MergePhoneResponse,
)
@_api
def merge_phone_identity(
    req: MergePhoneRequest,
    actor: ActorContext = Depends(get_current_actor),
    store: StateStore = Depends(get_store),
):
    """Merge current anonymous/WeChat account into existing phone-primary account."""
    if len(req.otp_code) < 4:
        raise HTTPException(status_code=400, detail={"code": "INVALID_OTP"})
    if service.is_pg_enabled():
        service.verify_otp_code(req.otp_code)
    return service.merge_phone_identity(
        store,
        actor.user_id,
        actor.school_id,
        service.normalize_phone_or_account(req.phone_e164),
    )


@router.get(
    "/api/v1/consent/latest",
    summary="获取当前版本知情同意书文案（中英双语）",
    response_model=ConsentLatestResponse,
)
@_api
def get_latest_consent():
    return {
        "policy_version": CURRENT_CONSENT_VERSION,
        "title_zh": "开始之前，请先读一读",
        "title_en": "Before we start, please read this",
        "summary_zh": (
            "和你聊天的是 Dr Minna 的 AI 分身，不是 Dr Minna 本人。"
            "它的回答由人工智能生成，只根据 Dr Minna 自己的内容和资料库回答。"
        ),
        "summary_en": (
            "You are talking to the Dr Minna avatar, not Dr Minna herself. "
            "Replies are AI-generated and drawn only from Dr Minna's own content and library."
        ),
        "body_zh": [
            "关于 AI 分身：和你聊天的是 Dr Minna 的 AI 分身，不是 Dr Minna 本人。它的回答由人工智能生成。Dr Minna 会不时查看聊天记录。",
            "AI 分身只根据 Dr Minna 自己的内容和资料库回答。",
            "AI 分身提供一般的育儿知识和支持，不能代替诊断、治疗或心理咨询。它的回答也可能出错，重要的决定请咨询专业人士。",
            "遇到紧急情况，请马上拨打 999（香港、澳门），或 110、120（内地）。",
            "关于你的资料：你的资料会加密保存，只有获得授权的工作人员才能查看。",
            "你和 AI 分身的聊天记录会保存下来。我们会先删除里面的个人资料，例如名字、电话、地址和学校名称，再用这些记录来改进 Dr Minna 的 AI 分身。",
            "如果聊天中出现紧急情况，AI 分身会标记这段对话，并马上通知 Dr Minna 或当值的工作人员。这段对话会保留下来，方便工作人员之后跟进你和孩子的情况。",
            "你自己选择记下的计划，随时可以修改或删除。",
            "学校只会看到所有家长合在一起的统计数据，用来了解这个平台对家长有没有帮助。学校看不到任何一位家长或孩子的资料，也看不到你们聊了什么。",
            "关于称呼：请不要说出孩子的真实姓名。聊到孩子时，只需要说孩子的年龄和小名。你也不用用自己的真名，可以用一个昵称。",
        ],
        "body_en": [
            "About the avatar: you are talking to the Dr Minna avatar, not Dr Minna herself. "
            "Replies are AI-generated and Dr Minna reviews chats from time to time.",
            "The avatar answers only from Dr Minna's own content and library.",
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
        ],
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
    result = service.accept_consent(
        store, actor.user_id, actor.school_id, req.policy_version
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
