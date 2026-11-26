from __future__ import annotations

from collections.abc import Generator

from fastapi import Cookie, Header, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.container import Container
from app.core.session_store import AdminSession


def get_container(request: Request) -> Container:
    return request.app.state.container


def get_db(request: Request) -> Generator[Session, None, None]:
    container = get_container(request)
    yield from container.database.session()


def require_admin(
    request: Request,
    admin_session: str | None = Cookie(default=None),
) -> AdminSession:
    session = get_container(request).sessions.admin(admin_session)
    if not session:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Admin login required")
    return session


def require_admin_write(
    request: Request,
    admin_session: str | None = Cookie(default=None),
    csrf_token: str | None = Header(default=None, alias="X-CSRF-Token"),
) -> AdminSession:
    session = get_container(request).sessions.admin(admin_session)
    if not session:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Admin login required")
    if not csrf_token or csrf_token != session.csrf_token:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="CSRF check failed")
    return session
