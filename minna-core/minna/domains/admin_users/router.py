"""Password Auth & Admin User Management API Router."""
from __future__ import annotations

import functools
from typing import Any, Callable

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from minna.domains.admin_users import service
from minna.domains.auth_consent import service as auth_service
from minna.shared.contracts import CURRENT_CONSENT_VERSION, ActorContext, UserRole
from minna.shared.deps import get_current_actor, get_store, require_roles
from minna.shared.ledger import resolve_balance_seconds
from minna.shared.store import StateStore, new_id

router = APIRouter(tags=["domain:admin_users"])


class PasswordLoginRequest(BaseModel):
    account: str  # phone_e164 or admin username (e.g. "admin")
    password: str


class SetPasswordRequest(BaseModel):
    new_password: str


class AdminUpdateUserRequest(BaseModel):
    role: str | None = None
    school_id: str | None = None
    status: str | None = None


class AdminResetPasswordRequest(BaseModel):
    new_password: str


class AdminAdjustMinutesRequest(BaseModel):
    delta_minutes: int
    reason: str = "admin_manual_grant"
    idempotency_key: str | None = None


def _api(handler: Callable[..., Any]) -> Callable[..., Any]:
    @functools.wraps(handler)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        try:
            return handler(*args, **kwargs)
        except auth_service.ServiceError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.payload) from exc

    return wrapper


@router.post(
    "/api/v1/auth/password/login",
    summary="账号/手机号 + 密码登录（家长与管理员共用，返回 JWT）",
)
@_api
def password_login(req: PasswordLoginRequest, store: StateStore = Depends(get_store)):
    user = service.authenticate_password(store, req.account, req.password)
    token = auth_service.issue_access_token(store, user)
    return {
        "access_token": token,
        "user_id": user["id"],
        "role": user["role"],
        "school_id": user["school_id"],
        "needs_consent": user["role"] == UserRole.PARENT.value
        and user.get("consent_version") != CURRENT_CONSENT_VERSION,
        "balance_seconds": resolve_balance_seconds(user["id"], store),
    }


@router.post(
    "/api/v1/auth/password/set",
    summary="当前登录用户设置或修改自己的登录密码",
)
@_api
def set_own_password(
    req: SetPasswordRequest,
    actor: ActorContext = Depends(get_current_actor),
    store: StateStore = Depends(get_store),
):
    service.set_user_password(store, actor.user_id, req.new_password)
    return {"updated": True, "user_id": actor.user_id}


@router.get(
    "/api/v1/admin/users",
    summary="管理后台：用户列表查询（支持按关键字/角色/学校/状态筛选）",
)
@_api
def admin_list_users(
    q: str = "",
    role: str = "",
    school_id: str = "",
    status: str = "",
    actor: ActorContext = Depends(require_roles(UserRole.OPS, UserRole.REVIEWER)),
    store: StateStore = Depends(get_store),
):
    users = service.list_users(store, q=q, role=role, school_id=school_id, status=status)
    return {"total": len(users), "users": users}


@router.patch(
    "/api/v1/admin/users/{user_id}",
    summary="管理后台：修改用户角色、所属试点学校或启停状态",
)
@_api
def admin_update_user(
    user_id: str,
    req: AdminUpdateUserRequest,
    actor: ActorContext = Depends(require_roles(UserRole.OPS)),
    store: StateStore = Depends(get_store),
):
    return service.update_user(
        store,
        user_id,
        role=req.role,
        school_id=req.school_id,
        status=req.status,
    )


@router.post(
    "/api/v1/admin/users/{user_id}/reset-password",
    summary="管理后台：重置指定用户登录密码",
)
@_api
def admin_reset_password(
    user_id: str,
    req: AdminResetPasswordRequest,
    actor: ActorContext = Depends(require_roles(UserRole.OPS)),
    store: StateStore = Depends(get_store),
):
    service.set_user_password(store, user_id, req.new_password)
    return {"reset": True, "user_id": user_id}


@router.post(
    "/api/v1/admin/users/{user_id}/adjust-minutes",
    summary="管理后台：手动赠送或调整家长面对面分钟（Append-Only 幂等入账）",
)
@_api
def admin_adjust_minutes(
    user_id: str,
    req: AdminAdjustMinutesRequest,
    actor: ActorContext = Depends(require_roles(UserRole.OPS)),
    store: StateStore = Depends(get_store),
):
    idem = req.idempotency_key or f"admin_adjust:{user_id}:{new_id('adj')}"
    return service.adjust_user_minutes(
        store,
        user_id=user_id,
        delta_minutes=req.delta_minutes,
        reason=req.reason,
        actor_id=actor.user_id,
        idempotency_key=idem,
    )
