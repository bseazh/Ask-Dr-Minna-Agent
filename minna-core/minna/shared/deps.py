"""FastAPI dependencies for auth, consent gating (403), and admin RBAC."""
from __future__ import annotations

from fastapi import Depends, Header, HTTPException

from minna.shared.contracts import CURRENT_CONSENT_VERSION, ActorContext, UserRole
from minna.shared.store import StateStore, default_store


def get_store() -> StateStore:
    return default_store


def get_current_actor(
    authorization: str | None = Header(default=None),
    store: StateStore = Depends(get_store),
) -> ActorContext:
    """Resolve bearer token to ActorContext."""
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail={"code": "AUTH_REQUIRED"})
    token = authorization.removeprefix("Bearer ").strip()
    user_id = store.tokens.get(token)
    if not user_id or user_id not in store.users:
        raise HTTPException(status_code=401, detail={"code": "INVALID_TOKEN"})
    user = store.users[user_id]
    if user.get("status") != "active":
        raise HTTPException(status_code=401, detail={"code": "ACCOUNT_INACTIVE"})
    return ActorContext(
        user_id=user["id"],
        school_id=user["school_id"],
        role=UserRole(user["role"]),
        phone_e164=user.get("phone_e164"),
        consent_version=user.get("consent_version"),
    )


def require_consented_parent(
    actor: ActorContext = Depends(get_current_actor),
) -> ActorContext:
    """Hard gate: any parent business endpoint returns 403 until consent is accepted."""
    if actor.role == UserRole.PARENT and actor.consent_version != CURRENT_CONSENT_VERSION:
        raise HTTPException(
            status_code=403,
            detail={
                "code": "CONSENT_REQUIRED",
                "required_version": CURRENT_CONSENT_VERSION,
            },
        )
    return actor


def require_roles(*allowed: UserRole):
    def _checker(actor: ActorContext = Depends(get_current_actor)) -> ActorContext:
        if actor.role not in allowed:
            raise HTTPException(
                status_code=403,
                detail={"code": "FORBIDDEN_ROLE", "required": [r.value for r in allowed]},
            )
        return actor

    return _checker
