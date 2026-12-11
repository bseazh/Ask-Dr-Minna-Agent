"""memory commit jobs + parent memory settings (Phase 2 / Spec D-6 / D-7)

Additive only. Two new business tables, both carrying ``school_id``:

1. ``memory_commit_jobs`` — the async OpenViking commit state machine for one
   conversation (Spec D-6): status (pending / accepted / completed / failed /
   cancelled), the upstream task id returned by the two-phase commit, the
   already-synced turn watermark (so only NEW turns are synced on retry),
   ``not_before`` debounce, the archive-retry-once marker, a short reason code
   and the timestamps the stuck-job patrol needs. Transcript text never enters
   this table.
   ``kind`` distinguishes the two job flavours: ``commit`` (default) and
   ``purge`` — a pending OpenViking memory/session deletion that could not be
   executed when consent was withdrawn (Spec N-6: never silent).

2. ``parent_memory_settings`` — the per-parent memory switch (Spec D-9 read
   side). Absent row means the memory feature is ON for that parent; the
   deployment-wide ``MINNA_LONGTERM_MEMORY_ENABLED`` master switch (default
   off) gates everything above this row. ``last_commit_at`` backs the
   retention-expiry sweep, which stays disabled until
   ``MINNA_MEMORY_RETENTION_DAYS`` is configured (FC-15).

Revision ID: 0004_memory_commit
Revises: 0003_session_center
Create Date: 2026-12-10

"""
from __future__ import annotations

from alembic import op

revision = "0004_memory_commit"
down_revision = "0003_session_center"
branch_labels = None
depends_on = None

CREATE_MEMORY_COMMIT_JOBS = """
CREATE TABLE IF NOT EXISTS memory_commit_jobs (
    id VARCHAR(40) NOT NULL PRIMARY KEY,
    school_id VARCHAR(40) NOT NULL DEFAULT 'sz_pilot',
    kind VARCHAR(20) NOT NULL DEFAULT 'commit',
    -- No FK on session_id on purpose: a kind='purge' job (consent withdrawal)
    -- deliberately outlives the locally deleted chat_sessions row, so the
    -- upstream deletion can still be retried after the local purge.
    session_id VARCHAR(40),
    user_id VARCHAR(40) NOT NULL,
    status VARCHAR(20) NOT NULL DEFAULT 'pending',
    upstream_task_id VARCHAR(80),
    archive_uri VARCHAR(300),
    synced_turns INTEGER NOT NULL DEFAULT 0,
    total_turns INTEGER NOT NULL DEFAULT 0,
    archive_retry_used BOOLEAN NOT NULL DEFAULT FALSE,
    attempts INTEGER NOT NULL DEFAULT 0,
    reason_code VARCHAR(60),
    not_before TIMESTAMPTZ NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    finished_at TIMESTAMPTZ NULL
    -- Queue-style table like ``job_queue``: no foreign keys at all. A
    -- kind='purge' job must outlive both the conversation row and (on a full
    -- account deletion) the user row, so the upstream deletion can still be
    -- retried; ``user_id`` stays indexed for the per-parent queries.
)
"""

CREATE_PARENT_MEMORY_SETTINGS = """
CREATE TABLE IF NOT EXISTS parent_memory_settings (
    id VARCHAR(40) NOT NULL PRIMARY KEY,
    school_id VARCHAR(40) NOT NULL DEFAULT 'sz_pilot',
    user_id VARCHAR(40) NOT NULL UNIQUE,
    memory_enabled BOOLEAN NOT NULL DEFAULT TRUE,
    last_commit_at TIMESTAMPTZ NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    FOREIGN KEY (user_id) REFERENCES users (id)
)
"""

INDEXES: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    ("ix_memory_commit_jobs_claim", "memory_commit_jobs", ("status", "not_before")),
    ("ix_memory_commit_jobs_session", "memory_commit_jobs", ("session_id",)),
    ("ix_memory_commit_jobs_user", "memory_commit_jobs", ("user_id",)),
    ("ix_parent_memory_settings_expiry", "parent_memory_settings", ("last_commit_at",)),
)

# The idempotency constraint behind ``enqueue_commit`` (Spec D-6): at most one
# ACTIVE commit job per conversation. The SELECT-then-INSERT in the service
# cannot see a row a concurrent enqueuer is about to commit — this partial
# unique index is what actually forbids the double queue.
UNIQUE_ACTIVE_COMMIT_SESSION = (
    "uq_memory_commit_jobs_active_session",
    "CREATE UNIQUE INDEX IF NOT EXISTS uq_memory_commit_jobs_active_session "
    "ON memory_commit_jobs (session_id) "
    "WHERE kind = 'commit' AND status IN ('pending', 'accepted')",
)


def upgrade() -> None:
    op.execute(CREATE_MEMORY_COMMIT_JOBS)
    op.execute(CREATE_PARENT_MEMORY_SETTINGS)
    for name, table, columns in INDEXES:
        op.execute(
            f"CREATE INDEX IF NOT EXISTS {name} ON {table} ({', '.join(columns)})"
        )
    op.execute(UNIQUE_ACTIVE_COMMIT_SESSION[1])


def downgrade() -> None:
    op.execute(f"DROP INDEX IF EXISTS {UNIQUE_ACTIVE_COMMIT_SESSION[0]}")
    for name, _table, _columns in reversed(INDEXES):
        op.execute(f"DROP INDEX IF EXISTS {name}")
    op.execute("DROP TABLE IF EXISTS parent_memory_settings")
    op.execute("DROP TABLE IF EXISTS memory_commit_jobs")
