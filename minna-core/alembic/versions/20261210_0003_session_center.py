"""session center: archive columns + session_memory table (Phase 5 / FR-019/021/022)

Additive only (Spec compatibility redline: 只加字段，不删字段，不改已有字段的类型):

1. ``chat_sessions`` gains ``channel`` / ``last_active_at`` / ``end_reason``
   so the session center can keep ONE conversation row across a cross-channel
   switch, drive the 2-hour idle end (D-06) and record why a session ended.
   Existing rows keep NULL until the session center touches them.
2. ``chat_messages`` gains the session-archive fields (turn number, per-leg
   timings, citations, model version, language) written server-side through
   the internal messages interface (FR-022 / D-21).
3. New ``session_memory`` table: the durable conversation memory (stage +
   distilled facts + rolling summary) that survives a brain restart, with a
   sliding ``expires_at`` the retention purge deletes by.

Two indexes back the retention purge and the per-session archive read.

Revision ID: 0003_session_center
Revises: 0002_align_core_schema
Create Date: 2026-12-10

"""
from __future__ import annotations

from alembic import op

revision = "0003_session_center"
down_revision = "0002_align_core_schema"
branch_labels = None
depends_on = None

ADD_COLUMNS: tuple[str, ...] = (
    "ALTER TABLE chat_sessions ADD COLUMN IF NOT EXISTS channel VARCHAR(20)",
    "ALTER TABLE chat_sessions ADD COLUMN IF NOT EXISTS last_active_at TIMESTAMPTZ NULL",
    "ALTER TABLE chat_sessions ADD COLUMN IF NOT EXISTS end_reason VARCHAR(40)",
    "ALTER TABLE chat_messages ADD COLUMN IF NOT EXISTS turn_no INTEGER",
    "ALTER TABLE chat_messages ADD COLUMN IF NOT EXISTS asr_ms INTEGER",
    "ALTER TABLE chat_messages ADD COLUMN IF NOT EXISTS first_token_ms INTEGER",
    "ALTER TABLE chat_messages ADD COLUMN IF NOT EXISTS tts_first_chunk_ms INTEGER",
    "ALTER TABLE chat_messages ADD COLUMN IF NOT EXISTS total_ms INTEGER",
    "ALTER TABLE chat_messages ADD COLUMN IF NOT EXISTS citations JSONB",
    "ALTER TABLE chat_messages ADD COLUMN IF NOT EXISTS model_version VARCHAR(80)",
    "ALTER TABLE chat_messages ADD COLUMN IF NOT EXISTS language VARCHAR(20)",
)

CREATE_SESSION_MEMORY = """
CREATE TABLE IF NOT EXISTS session_memory (
    session_id VARCHAR(40) NOT NULL PRIMARY KEY,
    school_id VARCHAR(40) NOT NULL DEFAULT 'sz_pilot',
    stage VARCHAR(40),
    facts JSONB NOT NULL DEFAULT '{}'::jsonb,
    summary TEXT NOT NULL DEFAULT '',
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    expires_at TIMESTAMPTZ NOT NULL,
    FOREIGN KEY (session_id) REFERENCES chat_sessions (id)
)
"""

INDEXES: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    ("ix_session_memory_expires", "session_memory", ("expires_at",)),
    ("ix_chat_messages_session_created", "chat_messages", ("session_id", "created_at")),
)


def upgrade() -> None:
    for statement in ADD_COLUMNS:
        op.execute(statement)
    op.execute(CREATE_SESSION_MEMORY)
    for name, table, columns in INDEXES:
        op.execute(
            f'CREATE INDEX IF NOT EXISTS "{name}" '
            f'ON "{table}" ({", ".join(columns)})'
        )


def downgrade() -> None:
    for name, _, _ in reversed(INDEXES):
        op.execute(f'DROP INDEX IF EXISTS "{name}"')
    op.execute("DROP TABLE IF EXISTS session_memory")
    for statement in reversed(
        (
            "ALTER TABLE chat_sessions DROP COLUMN IF EXISTS channel",
            "ALTER TABLE chat_sessions DROP COLUMN IF EXISTS last_active_at",
            "ALTER TABLE chat_sessions DROP COLUMN IF EXISTS end_reason",
            "ALTER TABLE chat_messages DROP COLUMN IF EXISTS turn_no",
            "ALTER TABLE chat_messages DROP COLUMN IF EXISTS asr_ms",
            "ALTER TABLE chat_messages DROP COLUMN IF EXISTS first_token_ms",
            "ALTER TABLE chat_messages DROP COLUMN IF EXISTS tts_first_chunk_ms",
            "ALTER TABLE chat_messages DROP COLUMN IF EXISTS total_ms",
            "ALTER TABLE chat_messages DROP COLUMN IF EXISTS citations",
            "ALTER TABLE chat_messages DROP COLUMN IF EXISTS model_version",
            "ALTER TABLE chat_messages DROP COLUMN IF EXISTS language",
        )
    ):
        op.execute(statement)
