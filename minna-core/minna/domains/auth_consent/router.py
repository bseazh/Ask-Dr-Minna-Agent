"""Domain 1: Auth & Consent (M1 Identity/Merge + M2 Disclaimer/Withdraw)."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from minna.shared.contracts import CURRENT_CONSENT_VERSION, ActorContext, UserRole
from minna.shared.deps import get_current_actor, get_store
from minna.shared.store import StateStore, new_id, utc_now_iso

router = APIRouter(tags=["domain:auth_consent"])


class PhoneLoginRequest(BaseModel):
    phone_e164: str
    otp_code: str = "000000"
    school_id: str = "sz_pilot"
    role: UserRole = UserRole.PARENT


class WeChatLoginRequest(BaseModel):
    openid: str
    school_id: str = "sz_pilot"


class MergePhoneRequest(BaseModel):
    phone_e164: str
    otp_code: str = "000000"


class ConsentAcceptRequest(BaseModel):
    policy_version: str = CURRENT_CONSENT_VERSION


def _issue_token(store: StateStore, user_id: str) -> str:
    token = new_id("tok")
    store.tokens[token] = user_id
    return token


@router.post("/api/v1/auth/sms/verify")
def login_with_phone(req: PhoneLoginRequest, store: StateStore = Depends(get_store)):
    """Phone number is the canonical unique business primary key (M1)."""
    if len(req.otp_code) < 4:
        raise HTTPException(status_code=400, detail={"code": "INVALID_OTP"})
    user_id = store.phone_index.get(req.phone_e164)
    if not user_id:
        user_id = new_id("usr")
        store.users[user_id] = {
            "id": user_id,
            "school_id": req.school_id,
            "phone_e164": req.phone_e164,
            "role": req.role.value,
            "consent_version": None,
            "status": "active",
            "created_at": utc_now_iso(),
        }
        store.phone_index[req.phone_e164] = user_id
        store.identity_index[("phone", req.phone_e164)] = user_id
        if req.role == UserRole.PARENT:
            store.grant_initial_minutes(user_id, req.school_id)
    user = store.users[user_id]
    token = _issue_token(store, user_id)
    return {
        "access_token": token,
        "user_id": user_id,
        "role": user["role"],
        "school_id": user["school_id"],
        "needs_consent": user["role"] == UserRole.PARENT.value
        and user.get("consent_version") != CURRENT_CONSENT_VERSION,
        "balance_seconds": store.get_balance_seconds(user_id),
    }


@router.post("/api/v1/auth/wechat/callback")
def login_with_wechat(req: WeChatLoginRequest, store: StateStore = Depends(get_store)):
    """Anonymous WeChat sign-in; prompts phone binding for billing/recovery."""
    user_id = store.identity_index.get(("wechat", req.openid))
    if not user_id:
        user_id = new_id("usr")
        store.users[user_id] = {
            "id": user_id,
            "school_id": req.school_id,
            "phone_e164": None,
            "role": UserRole.PARENT.value,
            "consent_version": None,
            "status": "active",
            "created_at": utc_now_iso(),
        }
        store.identity_index[("wechat", req.openid)] = user_id
    user = store.users[user_id]
    token = _issue_token(store, user_id)
    return {
        "access_token": token,
        "user_id": user_id,
        "needs_phone_bind": user.get("phone_e164") is None,
        "needs_consent": user.get("consent_version") != CURRENT_CONSENT_VERSION,
    }


@router.post("/api/v1/auth/merge-phone")
def merge_phone_identity(
    req: MergePhoneRequest,
    actor: ActorContext = Depends(get_current_actor),
    store: StateStore = Depends(get_store),
):
    """Merge current anonymous/WeChat account into existing phone-primary account."""
    existing_uid = store.phone_index.get(req.phone_e164)
    if existing_uid and existing_uid != actor.user_id:
        # Re-point identities and active tokens to canonical phone-primary user.
        for key, uid in list(store.identity_index.items()):
            if uid == actor.user_id:
                store.identity_index[key] = existing_uid
        for tok, uid in list(store.tokens.items()):
            if uid == actor.user_id:
                store.tokens[tok] = existing_uid
        store.users[actor.user_id]["status"] = "merged"
        target_uid = existing_uid
    else:
        store.users[actor.user_id]["phone_e164"] = req.phone_e164
        store.phone_index[req.phone_e164] = actor.user_id
        if store.get_balance_seconds(actor.user_id) == 0:
            store.grant_initial_minutes(actor.user_id, actor.school_id)
        target_uid = actor.user_id
    return {
        "canonical_user_id": target_uid,
        "phone_e164": req.phone_e164,
        "balance_seconds": store.get_balance_seconds(target_uid),
    }


@router.get("/api/v1/consent/latest")
def get_latest_consent():
    return {
        "policy_version": CURRENT_CONSENT_VERSION,
        "title_zh": "使用说明与免责声明",
        "title_en": "Disclaimer & Informed Consent",
        "summary_zh": "Ask Dr Minna 提供育儿陪伴与辅导，不替代医疗诊断。Dr Minna 团队会不时复核对话以保障服务质量。",
    }


@router.post("/api/v1/consent/accept")
def accept_consent(
    req: ConsentAcceptRequest,
    actor: ActorContext = Depends(get_current_actor),
    store: StateStore = Depends(get_store),
):
    if req.policy_version != CURRENT_CONSENT_VERSION:
        raise HTTPException(status_code=400, detail={"code": "STALE_POLICY_VERSION"})
    store.users[actor.user_id]["consent_version"] = req.policy_version
    rec = {
        "id": new_id("cst"),
        "user_id": actor.user_id,
        "school_id": actor.school_id,
        "policy_version": req.policy_version,
        "action": "accepted",
        "created_at": utc_now_iso(),
    }
    store.consent_records.append(rec)
    return {"accepted": True, "policy_version": req.policy_version, "record_id": rec["id"]}


@router.post("/api/v1/consent/withdraw")
def withdraw_consent(
    actor: ActorContext = Depends(get_current_actor),
    store: StateStore = Depends(get_store),
):
    """Withdraw consent -> cascade delete user messages/plans and revoke active tokens."""
    store.users[actor.user_id]["consent_version"] = None
    store.consent_records.append(
        {
            "id": new_id("cst"),
            "user_id": actor.user_id,
            "school_id": actor.school_id,
            "policy_version": CURRENT_CONSENT_VERSION,
            "action": "withdrawn",
            "created_at": utc_now_iso(),
        }
    )
    # Cascade purge personal conversation & plan records.
    store.chat_messages = [m for m in store.chat_messages if m["user_id"] != actor.user_id]
    for pid in [k for k, v in store.action_plans.items() if v["user_id"] == actor.user_id]:
        del store.action_plans[pid]
    del_req = {
        "id": new_id("del"),
        "user_id": actor.user_id,
        "school_id": actor.school_id,
        "trigger": "withdraw_consent",
        "status": "completed",
        "completed_at": utc_now_iso(),
    }
    store.deletion_requests.append(del_req)
    for tok in [t for t, uid in store.tokens.items() if uid == actor.user_id]:
        del store.tokens[tok]
    return {"withdrawn": True, "deletion_request_id": del_req["id"]}
