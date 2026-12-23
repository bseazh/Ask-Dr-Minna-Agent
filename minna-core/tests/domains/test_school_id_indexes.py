"""WP6.1 (P13 — Spec DB-2): every business table carries a ``school_id`` index.

The convention "every business table carries school_id" got its physical
counterpart: a single-column ``ix_<table>_school`` index on the 19 tables the
school-scoped queries actually filter. The two exceptions keep their existing
composite leftmost-prefix index (``media_catalog_items``, ``school_invites``).
This test pins the migration (0007) and the model declarations together, so
dropping either side fails here first.
"""
from __future__ import annotations

from sqlalchemy import text

from minna.db.models import SCHOOL_ID_INDEX_TABLES
from minna.db.session import get_engine

EXPECTED_INDEX_COUNT = 20


def test_nineteen_school_id_indexes_exist_in_the_database():
    with get_engine().connect() as conn:
        rows = conn.execute(
            text(
                "SELECT indexname FROM pg_indexes "
                "WHERE schemaname = 'public' AND indexname LIKE 'ix_%_school' "
                "ORDER BY indexname"
            )
        ).scalars().all()
    names = set(rows)
    assert len(names) == EXPECTED_INDEX_COUNT, (
        f"expected {EXPECTED_INDEX_COUNT} school indexes, found {len(names)}: {sorted(names)}"
    )
    for model in SCHOOL_ID_INDEX_TABLES:
        expected = f"ix_{model.__tablename__}_school"
        assert expected in names, f"missing index {expected} for {model.__name__}"


def test_models_and_database_agree_on_the_index_set():
    """The model-side declarations and the migrated schema must not drift."""
    from sqlalchemy import inspect

    inspector = inspect(get_engine())
    model_names = {
        f"ix_{model.__tablename__}_school" for model in SCHOOL_ID_INDEX_TABLES
    }
    db_names = set()
    for model in SCHOOL_ID_INDEX_TABLES:
        found = [
            idx["name"]
            for idx in inspector.get_indexes(model.__tablename__)
            if idx["name"]
        ]
        db_names.update(name for name in found if name.startswith("ix_") and name.endswith("_school"))
    assert model_names == db_names


def test_school_id_is_indexed_sql_usable():
    """Smoke: the planner-visible index answers the canonical school filter."""
    with get_engine().connect() as conn:
        count = conn.execute(
            text("SELECT count(*) FROM pg_indexes WHERE indexname = 'ix_chat_messages_school'")
        ).scalar()
    assert count == 1
