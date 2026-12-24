"""FastAPI dependencies for auth, consent gating (403), and admin RBAC.

Token resolution accepts both signed JWTs (Spec 02+) and legacy opaque registry
tokens so unit tests and older clients keep working unchanged.
"""
from __future__ import annotations

from fastapi import Depends, Header, HTTPException

from minna.shared.contracts import CURRENT_CONSENT_VERSION, ActorContext, UserRole
from minna.shared.identity import deletion_block_reason, lookup_user, token_is_revoked
from minna.shared.security import decode_access_token, looks_like_jwt
from minna.shared.store import StateStore, default_store


def get_store() -> StateStore:
    return default_store


def _resolve_user_id(token: str, store: StateStore) -> tuple[str | None, dict | None]:
    """Return (user_id, jwt_claims) for a bearer token, or (None, None)."""
    if looks_like_jwt(token):
        claims = decode_access_token(token)
        if claims:
            return str(claims.get("sub")), claims
        return None, None
    user_id = store.tokens.get(token)
    if user_id:
        return user_id, None
    return None, None


def get_current_actor(
    authorization: str | None = Header(default=None),
    store: StateStore = Depends(get_store),
) -> ActorContext:
    """Resolve bearer token to ActorContext against the active backend."""
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail={"code": "AUTH_REQUIRED"})
    token = authorization.removeprefix("Bearer ").strip()
    user_id, claims = _resolve_user_id(token, store)
    if not user_id:
        raise HTTPException(status_code=401, detail={"code": "INVALID_TOKEN"})
    user = lookup_user(user_id)
    if not user:
        raise HTTPException(status_code=401, detail={"code": "INVALID_TOKEN"})
    # D-F14-2: an accepted delete request (or the executed tombstone) locks the
    # parent out of every endpoint — checked before the plain status gate so
    # the UI gets a code it can explain instead of ACCOUNT_INACTIVE.
    reason = deletion_block_reason(user_id)
    if reason:
        raise HTTPException(status_code=401, detail={"code": reason})
    if user.get("status") != "active":
        raise HTTPException(status_code=401, detail={"code": "ACCOUNT_INACTIVE"})
    if claims is not None and token_is_revoked(claims, user):
        raise HTTPException(status_code=401, detail={"code": "TOKEN_REVOKED"})
    return ActorContext(
        user_id=user["id"],
        school_id=user["school_id"],
        role=UserRole(user["role"]),
        phone_e164=user.get("phone_e164"),
        consent_version=user.get("consent_version"),
        nickname=user.get("nickname"),
    )


def get_optional_actor(
    authorization: str | None = Header(default=None),
    store: StateStore = Depends(get_store),
) -> ActorContext | None:
    """Like ``get_current_actor`` but anonymous/bad tokens answer ``None``.

    For the one public endpoint that still wants to *personalise* its payload
    when a valid bearer is present (``GET /consent/latest`` returns the
    caller's nickname + already-accepted flag): the endpoint must keep serving
    logged-out visitors (the existing domain tests hit it without headers), so
    a missing, malformed or revoked token degrades to the anonymous shape
    instead of a 401.
    """
    if not authorization or not authorization.startswith("Bearer "):
        return None
    token = authorization.removeprefix("Bearer ").strip()
    user_id, claims = _resolve_user_id(token, store)
    if not user_id:
        return None
    user = lookup_user(user_id)
    if not user or user.get("status") != "active":
        return None
    if claims is not None and token_is_revoked(claims, user):
        return None
    return ActorContext(
        user_id=user["id"],
        school_id=user["school_id"],
        role=UserRole(user["role"]),
        phone_e164=user.get("phone_e164"),
        consent_version=user.get("consent_version"),
        nickname=user.get("nickname"),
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
