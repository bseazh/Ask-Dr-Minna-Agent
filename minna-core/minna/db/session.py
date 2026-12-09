"""Engine & session factories for the minna PostgreSQL database (Spec 01 Step 3).

Phase 4 / FR-016 removed the in-process memory backend: every environment,
tests included, talks to PostgreSQL. Point ``MINNA_DATABASE_URL`` at the target
database (``minna_dev`` in dev, ``minna_test`` for the test suite).

Sync sessions are used by domain routers/services; async sessions are provided for
the async workers (``minna/worker/*``).
"""
from __future__ import annotations

import os
from functools import lru_cache

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

DEFAULT_SYNC_URL = "postgresql+psycopg://postgres@127.0.0.1:5432/minna_dev"
DEFAULT_ASYNC_URL = "postgresql+psycopg://postgres@127.0.0.1:5432/minna_dev"


def database_url(async_driver: bool = False) -> str:
    url = os.environ.get("MINNA_DATABASE_URL", DEFAULT_SYNC_URL)
    if async_driver and url.startswith("postgresql+psycopg://"):
        return url  # psycopg3 supports async via the same DSN
    return url


@lru_cache(maxsize=1)
def get_engine() -> Engine:
    return create_engine(database_url(), pool_pre_ping=True, future=True)


@lru_cache(maxsize=1)
def get_async_engine():
    return create_async_engine(database_url(async_driver=True), pool_pre_ping=True, future=True)


def get_session_factory() -> sessionmaker[Session]:
    return sessionmaker(bind=get_engine(), expire_on_commit=False, future=True)


def get_async_session_factory() -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(bind=get_async_engine(), expire_on_commit=False)


def ping_database() -> bool:
    """Cheap connectivity probe used by /health in postgres mode."""
    try:
        with get_engine().connect() as conn:
            conn.execute(text("SELECT 1"))
        return True
    except Exception:
        return False
