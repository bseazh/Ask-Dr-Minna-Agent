"""align core schema with the ORM models (Phase 4 / FR-016)

Three classes of drift are closed here, so the database can become the only
backend and ``alembic check`` stays empty:

1. Columns that earlier waves added at runtime with ``ADD COLUMN IF NOT EXISTS``
   (billing timer, payment-proof fingerprints, alert handling notes, catalog
   micro-lesson extras). They are now modelled, so the migration carries them
   and the runtime guards can go away. ``IF NOT EXISTS`` keeps every database
   that already received them from failing on upgrade.
2. Four performance indexes that the initial migration created but the models
   never declared. Declaring the indexes on the models lets autogenerate see
   them as equal instead of proposing to drop them.
3. Columns the models require as ``NOT NULL`` but the initial migration left
   nullable. Rows are backfilled first, then the constraint is applied.

Revision ID: 0002_align_core_schema
Revises: 0001_initial_core
Create Date: 2026-12-10

"""
from __future__ import annotations

from alembic import op

revision = "0002_align_core_schema"
down_revision = "0001_initial_core"
branch_labels = None
depends_on = None

# Columns formerly created at runtime by the domain ``ensure_schema()`` guards.
RUNTIME_COLUMNS: tuple[str, ...] = (
    "ALTER TABLE chat_sessions ADD COLUMN IF NOT EXISTS "
    "warning_2min_sent BOOLEAN NOT NULL DEFAULT FALSE",
    "ALTER TABLE chat_sessions ADD COLUMN IF NOT EXISTS started_at TIMESTAMPTZ NULL",
    "ALTER TABLE safety_alerts ADD COLUMN IF NOT EXISTS source VARCHAR(30)",
    "ALTER TABLE safety_alerts ADD COLUMN IF NOT EXISTS acknowledged_by VARCHAR(40)",
    "ALTER TABLE safety_alerts ADD COLUMN IF NOT EXISTS handled_note VARCHAR(300)",
    "ALTER TABLE payment_proofs ADD COLUMN IF NOT EXISTS checksum_sha256 VARCHAR(64)",
    "ALTER TABLE payment_proofs ADD COLUMN IF NOT EXISTS note_fp VARCHAR(64)",
    "ALTER TABLE media_catalog_items ADD COLUMN IF NOT EXISTS cover_key VARCHAR(300)",
    "ALTER TABLE media_catalog_items ADD COLUMN IF NOT EXISTS "
    "summary_zh VARCHAR(300) NOT NULL DEFAULT ''",
    "ALTER TABLE media_catalog_items ADD COLUMN IF NOT EXISTS "
    "summary_en VARCHAR(300) NOT NULL DEFAULT ''",
)

INDEXES: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    ("ix_chat_sessions_user_mode", "chat_sessions", ("user_id", "mode")),
    ("ix_minute_ledger_user_created", "minute_ledger", ("user_id", "created_at")),
    ("ix_knowledge_versions_publish_status", "knowledge_versions", ("publish_status",)),
    ("ix_job_queue_claim", "job_queue", ("status", "created_at")),
)

# (table, column, backfill expression for the rows that predate NOT NULL)
NOT_NULL_COLUMNS: tuple[tuple[str, str, str], ...] = (
    ("schools", "created_at", "now()"),
    ("users", "created_at", "now()"),
    ("user_identities", "school_id", "'sz_pilot'"),
    ("user_identities", "created_at", "now()"),
    ("consent_records", "school_id", "'sz_pilot'"),
    ("consent_records", "created_at", "now()"),
    ("deletion_requests", "school_id", "'sz_pilot'"),
    ("deletion_requests", "requested_at", "now()"),
    ("knowledge_assets", "created_at", "now()"),
    ("knowledge_versions", "created_at", "now()"),
    ("knowledge_reviews", "created_at", "now()"),
    ("media_catalog_items", "category_label_zh", "''"),
    ("media_catalog_items", "title_en", "''"),
    # Databases that received the runtime ALTER have these two as nullable.
    ("media_catalog_items", "summary_zh", "''"),
    ("media_catalog_items", "summary_en", "''"),
    ("media_catalog_items", "created_at", "now()"),
    ("chat_sessions", "created_at", "now()"),
    ("chat_messages", "created_at", "now()"),
    ("action_plans", "created_at", "now()"),
    ("action_plans", "updated_at", "now()"),
    ("session_reports", "created_at", "now()"),
    ("minute_ledger", "created_at", "now()"),
    ("payment_proofs", "created_at", "now()"),
    ("safety_alerts", "created_at", "now()"),
    ("audit_logs", "created_at", "now()"),
    ("job_queue", "created_at", "now()"),
)


def upgrade() -> None:
    for statement in RUNTIME_COLUMNS:
        op.execute(statement)

    for name, table, columns in INDEXES:
        op.execute(
            f'CREATE INDEX IF NOT EXISTS "{name}" '
            f'ON "{table}" ({", ".join(columns)})'
        )

    for table, column, backfill in NOT_NULL_COLUMNS:
        op.execute(f'UPDATE "{table}" SET "{column}" = {backfill} WHERE "{column}" IS NULL')
        op.alter_column(table, column, nullable=False)


def downgrade() -> None:
    for table, column, _ in reversed(NOT_NULL_COLUMNS):
        op.alter_column(table, column, nullable=True)

    for name, _, _ in reversed(INDEXES):
        op.execute(f'DROP INDEX IF EXISTS "{name}"')

    for statement in reversed(
        (
            'ALTER TABLE chat_sessions DROP COLUMN IF EXISTS warning_2min_sent',
            'ALTER TABLE chat_sessions DROP COLUMN IF EXISTS started_at',
            'ALTER TABLE safety_alerts DROP COLUMN IF EXISTS source',
            'ALTER TABLE safety_alerts DROP COLUMN IF EXISTS acknowledged_by',
            'ALTER TABLE safety_alerts DROP COLUMN IF EXISTS handled_note',
            'ALTER TABLE payment_proofs DROP COLUMN IF EXISTS checksum_sha256',
            'ALTER TABLE payment_proofs DROP COLUMN IF EXISTS note_fp',
            'ALTER TABLE media_catalog_items DROP COLUMN IF EXISTS cover_key',
            'ALTER TABLE media_catalog_items DROP COLUMN IF EXISTS summary_zh',
            'ALTER TABLE media_catalog_items DROP COLUMN IF EXISTS summary_en',
        )
    ):
        op.execute(statement)
