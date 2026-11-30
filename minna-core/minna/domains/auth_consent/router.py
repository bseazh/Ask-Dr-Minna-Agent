"""Domain 1: Auth & Consent (M1 Identity/Merge + M2 Disclaimer/Withdraw).

Wave 1: tokens are HS256 JWTs (see security.py) registered in a revocable
token registry; SMS and WeChat run through dual-mode providers that degrade
to local adapters when the cloud backends are unavailable (providers.py).
"""
from __future__ import annotations

import jwt as pyjwt
from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, Field

from minna.domains.auth_consent.providers import (
    SmsProvider,
    resolve_wechat_identity,
)
from minna.domains.auth_consent.security import issue_token, verify_token
from minna.shared.contracts import CURRENT_CONSENT_VERSION, ActorContext, UserRole
from minna.shared.deps import get_current_actor, get_store
from minna.shared.store import StateStore, new_id, utc_now_iso

router = APIRouter(tags=["domain:auth_consent"])

sms_provider = SmsProvider()


class SmsSendRequest(BaseModel):
    phone_e164: str


class PhoneLoginRequest(BaseModel):
    phone_e164: str
    otp_code: str = "000000"
    school_id: str = "sz_pilot"
    role: UserRole = UserRole.PARENT


class WeChatLoginRequest(BaseModel):
    openid: str = ""
    code: str = ""
    school_id: str = "sz_pilot"


class MergePhoneRequest(BaseModel):
    phone_e164: str
    otp_code: str = "000000"


class ConsentAcceptRequest(BaseModel):
    policy_version: str = CURRENT_CONSENT_VERSION
    nickname: str | None = Field(default=None, max_length=30)


def _issue_token(store: StateStore, user_id: str) -> str:
    """Sign a JWT and register it for immediate revocation (withdraw red line)."""
    token, _claims = issue_token(user_id)
    store.tokens[token] = user_id
    return token


def require_verified_actor(
    authorization: str | None = Header(default=None),
    actor: ActorContext = Depends(get_current_actor),
    store: StateStore = Depends(get_store),
) -> ActorContext:
    """Re-check JWT signature + expiry for consent mutations; purge stale rows.

    The token registry (not the JWT `sub`) decides the effective account:
    after a phone merge the server re-points merged tokens to the canonical
    user, so `sub` may legitimately differ from the resolved identity.
    """
    if authorization and authorization.startswith("Bearer "):
        token = authorization.removeprefix("Bearer ").strip()
        try:
            verify_token(token)
        except pyjwt.PyJWTError:
            store.tokens.pop(token, None)
            raise HTTPException(status_code=401, detail={"code": "INVALID_TOKEN"}) from None
    return actor


@router.post("/api/v1/auth/sms/send")
def send_sms_code(req: SmsSendRequest):
    """Send an OTP; dev/local adapter returns dev_code so E2E stays offline-safe."""
    phone = req.phone_e164.strip()
    if not phone.startswith("+") or len(phone) < 8:
        raise HTTPException(status_code=400, detail={"code": "INVALID_PHONE"})
    challenge = sms_provider.send_code(phone)
    body: dict = {"sent": True, "backend": challenge.backend, "ttl_seconds": challenge.expires_in_sec}
    if challenge.degraded:
        body["dev_code"] = challenge.code
        body["degraded"] = True
    return body


@router.post("/api/v1/auth/sms/verify")
def login_with_phone(req: PhoneLoginRequest, store: StateStore = Depends(get_store)):
    """Phone number is the canonical unique business primary key (M1)."""
    if not sms_provider.verify_code(req.phone_e164, req.otp_code):
        raise HTTPException(status_code=400, detail={"code": "INVALID_OTP"})
    sms_provider.consume(req.phone_e164)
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
        "token_type": "bearer",
        "user_id": user_id,
        "role": user["role"],
        "school_id": user["school_id"],
        "needs_consent": user["role"] == UserRole.PARENT.value
        and user.get("consent_version") != CURRENT_CONSENT_VERSION,
        "balance_seconds": store.get_balance_seconds(user_id),
    }


@router.post("/api/v1/auth/wechat/callback")
def login_with_wechat(req: WeChatLoginRequest, store: StateStore = Depends(get_store)):
    """Anonymous WeChat sign-in; prompts phone binding for billing/recovery.

    Only the anonymous openid is ever stored - no nickname, no avatar (M1).
    """
    try:
        identity = resolve_wechat_identity(req.model_dump())
    except ValueError:
        raise HTTPException(
            status_code=400, detail={"code": "OPENID_OR_CODE_REQUIRED"}
        ) from None
    user_id = store.identity_index.get(("wechat", identity.openid))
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
        store.identity_index[("wechat", identity.openid)] = user_id
    user = store.users[user_id]
    token = _issue_token(store, user_id)
    return {
        "access_token": token,
        "token_type": "bearer",
        "user_id": user_id,
        "needs_phone_bind": user.get("phone_e164") is None,
        "needs_consent": user.get("consent_version") != CURRENT_CONSENT_VERSION,
        "wechat_backend": identity.backend,
        "degraded": identity.degraded,
    }


@router.post("/api/v1/auth/merge-phone")
def merge_phone_identity(
    req: MergePhoneRequest,
    actor: ActorContext = Depends(require_verified_actor),
    store: StateStore = Depends(get_store),
):
    """Merge current anonymous/WeChat account into the phone-primary account.

    Red line: balances and action plans of the merged account must survive
    under the canonical phone user.
    """
    if not sms_provider.verify_code(req.phone_e164, req.otp_code):
        raise HTTPException(status_code=400, detail={"code": "INVALID_OTP"})
    sms_provider.consume(req.phone_e164)
    existing_uid = store.phone_index.get(req.phone_e164)
    if existing_uid and existing_uid != actor.user_id:
        target_uid = _merge_into_canonical(store, source_uid=actor.user_id, target_uid=existing_uid)
    else:
        store.users[actor.user_id]["phone_e164"] = req.phone_e164
        store.phone_index[req.phone_e164] = actor.user_id
        store.identity_index[("phone", req.phone_e164)] = actor.user_id
        if store.get_balance_seconds(actor.user_id) == 0:
            store.grant_initial_minutes(actor.user_id, actor.school_id)
        target_uid = actor.user_id
    return {
        "canonical_user_id": target_uid,
        "phone_e164": req.phone_e164,
        "balance_seconds": store.get_balance_seconds(target_uid),
    }


def _merge_into_canonical(store: StateStore, source_uid: str, target_uid: str) -> str:
    """Re-point identities/tokens/data of `source_uid` onto `target_uid`."""
    for key, uid in list(store.identity_index.items()):
        if uid == source_uid:
            store.identity_index[key] = target_uid
    for tok, uid in list(store.tokens.items()):
        if uid == source_uid:
            store.tokens[tok] = target_uid
    # Append-only carry-over of any remaining balance (ledger never rewrites rows).
    leftover = store.get_balance_seconds(source_uid)
    if leftover > 0:
        store.append_ledger(
            user_id=target_uid,
            school_id=store.users[target_uid]["school_id"],
            delta_seconds=leftover,
            event_type="merge_transfer",
            ref_id=source_uid,
            idempotency_key=f"merge:{source_uid}:{target_uid}",
        )
    for msg in store.chat_messages:
        if msg["user_id"] == source_uid:
            msg["user_id"] = target_uid
    for plan in store.action_plans.values():
        if plan["user_id"] == source_uid:
            plan["user_id"] = target_uid
    store.users[source_uid]["status"] = "merged"
    return target_uid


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
    actor: ActorContext = Depends(require_verified_actor),
    store: StateStore = Depends(get_store),
):
    if req.policy_version != CURRENT_CONSENT_VERSION:
        raise HTTPException(status_code=400, detail={"code": "STALE_POLICY_VERSION"})
    store.users[actor.user_id]["consent_version"] = req.policy_version
    if req.nickname:
        # Optional display nickname only; real names of parent or child are never stored.
        store.users[actor.user_id]["nickname"] = req.nickname.strip()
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
    actor: ActorContext = Depends(require_verified_actor),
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
    user_phone = store.users[actor.user_id].get("phone_e164")
    if user_phone:
        sms_provider.consume(user_phone)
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
