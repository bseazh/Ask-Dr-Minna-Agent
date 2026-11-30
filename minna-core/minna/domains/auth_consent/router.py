"""Domain 1: Auth & Consent (M1 Identity/Merge + M2 Disclaimer/Withdraw).

Transport layer only: request models, HTTP mapping and the JWT-bearing
responses. All persistence lives in ``service.py`` (dual-mode memory/postgres).
"""
from __future__ import annotations

import functools
from typing import Any, Callable

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from minna.domains.auth_consent import service
from minna.shared.contracts import CURRENT_CONSENT_VERSION, ActorContext, UserRole
from minna.shared.deps import get_current_actor, get_store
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


class WeChatLoginRequest(BaseModel):
    # Legacy clients post an already-anonymous openid; OAuth clients post a code.
    openid: str = ""
    code: str = ""
    school_id: str = "sz_pilot"


class MergePhoneRequest(BaseModel):
    phone_e164: str
    otp_code: str = "000000"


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


def _api(handler: Callable[..., Any]) -> Callable[..., Any]:
    """Translate a domain ServiceError into an HTTPException for the client."""

    @functools.wraps(handler)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        try:
            return handler(*args, **kwargs)
        except service.ServiceError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.payload) from exc

    return wrapper


@router.post(
    "/api/v1/auth/sms/send",
    summary="发送短信验证码（dev 后端不回显真实验证码）",
    response_model=SmsSendResponse,
)
@_api
def send_sms_code(req: SmsSendRequest):
    """Send an OTP; the dev backend never echoes the real code in the response."""
    return service.send_sms_otp(req.phone_e164)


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
    user = service.login_with_phone(store, req.phone_e164, req.school_id, req.role)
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
        store, actor.user_id, actor.school_id, req.phone_e164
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
        "title_zh": "使用说明与免责声明",
        "title_en": "Disclaimer & Informed Consent",
        "summary_zh": (
            "Ask Dr Minna 提供育儿陪伴与辅导，不替代医疗诊断。"
            "Dr Minna 团队会不时复核对话以保障服务质量。"
        ),
        "summary_en": (
            "Ask Dr Minna offers parenting companionship and coaching. It is not a "
            "medical diagnosis. The Dr Minna team occasionally reviews conversations "
            "to keep the service quality high."
        ),
        "body_zh": [
            "本服务由 AI 提供育儿建议，不构成医疗诊断或治疗方案；如怀疑孩子有健康或安全问题，请咨询专业机构。",
            "为持续改进服务质量，Dr Minna 团队可能会在脱敏后复核对话内容；你可以随时撤回同意并触发数据删除。",
            "首次注册的家长将获得每月 20 分钟（1200 秒）面对面数字人额度，语音与文字问答不消耗该额度。",
        ],
        "body_en": [
            "Advice is generated by an AI and is not a medical diagnosis or treatment plan; "
            "consult a professional whenever you suspect a health or safety issue.",
            "To keep quality high, the Dr Minna team may review desensitised conversations; "
            "you can withdraw consent at any time, which triggers data deletion.",
            "New parents receive a monthly 20-minute (1200s) digital-human allowance; "
            "voice and text Q&A do not consume it.",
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
