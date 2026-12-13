"""WP6.1 (P4/P11/P13): request typing, alert threshold, school_id indexes.

Additive only (compatibility redline: 只加列、只加索引):

1. ``deletion_requests.request_type`` — ``delete`` (default, the legacy
   consent-withdrawal rows) vs ``export``. The parent-submitted pipeline
   (P4/G-13) starts at ``submitted`` and only an ops ``accept`` moves it to
   ``accepted``, which is what the purge worker consumes. Existing rows keep
   ``pending`` + ``delete`` — their semantics are untouched.
2. ``schools.alert_threshold`` — nullable per-school open-alert threshold for
   the summary worklist (P11); NULL means the ops default (3). No engine gates
   on it, so old code runs fine without it.
3. One single-column index per business table on ``school_id`` (DB-1/P13) —
   every tenant-scoped listing full-scanned before this. ``media_catalog_items``
   and ``school_invites`` are skipped: their composite indexes already lead
   with ``school_id``. Names mirror the declarations at the bottom of
   ``db/models.py`` so the autogenerate diff stays empty.

Revision ID: 0007_requests_threshold
Revises: 0006_content_review
Create Date: 2026-12-13

"""
from __future__ import annotations

from alembic import op

revision = "0007_requests_threshold"
down_revision = "0006_content_review"
branch_labels = None
depends_on = None

ADD_REQUEST_TYPE = (
    "ALTER TABLE deletion_requests ADD COLUMN IF NOT EXISTS request_type "
    "VARCHAR(20) NOT NULL DEFAULT 'delete'"
)

ADD_ALERT_THRESHOLD = (
    "ALTER TABLE schools ADD COLUMN IF NOT EXISTS alert_threshold INTEGER"
)

# (table) list mirrors SCHOOL_ID_INDEX_TABLES in minna/db/models.py.
SCHOOL_INDEX_TABLES: tuple[str, ...] = (
    "users",
    "user_identities",
    "consent_records",
    "deletion_requests",
    "knowledge_assets",
    "knowledge_versions",
    "knowledge_reviews",
    "chat_sessions",
    "chat_messages",
    "session_memory",
    "action_plans",
    "session_reports",
    "minute_ledger",
    "payment_proofs",
    "safety_alerts",
    "audit_logs",
    "job_queue",
    "memory_commit_jobs",
    "parent_memory_settings",
)


def upgrade() -> None:
    op.execute(ADD_REQUEST_TYPE)
    op.execute(ADD_ALERT_THRESHOLD)
    for table in SCHOOL_INDEX_TABLES:
        op.execute(
            f'CREATE INDEX IF NOT EXISTS "ix_{table}_school" '
            f'ON "{table}" ("school_id")'
        )


def downgrade() -> None:
    for table in reversed(SCHOOL_INDEX_TABLES):
        op.execute(f'DROP INDEX IF EXISTS "ix_{table}_school"')
    op.execute("ALTER TABLE schools DROP COLUMN IF EXISTS alert_threshold")
    op.execute("ALTER TABLE deletion_requests DROP COLUMN IF EXISTS request_type")
