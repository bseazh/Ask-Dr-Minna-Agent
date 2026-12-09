"""Read-only helpers for asserting against the test database.

Phase 4 removes the in-process store: tests may no longer inspect
``default_store`` structures, so persistence claims are verified with plain SQL
against ``MINNA_DATABASE_URL`` (the ``minna_test`` database).
"""
from __future__ import annotations

from typing import Any

from sqlalchemy import text

from minna.db.session import get_engine


def db_rows(table: str, order_by: str = "created_at", where: str = "", params: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """Return every row of ``table`` as a dict, oldest first by default."""
    clause = f" WHERE {where}" if where else ""
    with get_engine().connect() as conn:
        result = conn.execute(text(f"SELECT * FROM {table}{clause} ORDER BY {order_by}"), params or {})
        return [dict(row) for row in result.mappings()]


def db_scalar(sql: str, params: dict[str, Any] | None = None) -> Any:
    """Run a one-value SQL statement and return the first column."""
    with get_engine().connect() as conn:
        return conn.execute(text(sql), params or {}).scalar()


def db_execute(sql: str, params: dict[str, Any] | None = None) -> None:
    """Run a write statement (test setup only)."""
    with get_engine().begin() as conn:
        conn.execute(text(sql), params or {})


def admin_user_rows() -> list[dict[str, Any]]:
    """Pilot accounts with their username and PBKDF2 hash resolved from identities.

    ``user_identities`` stores the hash as ``<user_id>:<pbkdf2 hash>`` under
    ``provider='password_hash'``; the returned dict exposes it as
    ``_password_hash`` so the assertions keep their original shape.
    """
    sql = """
        SELECT u.id, u.role, u.school_id,
               un.provider_uid AS username,
               ph.provider_uid AS password_identity
        FROM users u
        LEFT JOIN user_identities un ON un.user_id = u.id AND un.provider = 'username'
        LEFT JOIN user_identities ph ON ph.user_id = u.id AND ph.provider = 'password_hash'
        ORDER BY u.created_at, u.id
    """
    with get_engine().connect() as conn:
        rows = [dict(row) for row in conn.execute(text(sql)).mappings()]
    for row in rows:
        identity = row.pop("password_identity") or ""
        row["_password_hash"] = identity.split(":", 1)[1] if ":" in identity else ""
    return rows
