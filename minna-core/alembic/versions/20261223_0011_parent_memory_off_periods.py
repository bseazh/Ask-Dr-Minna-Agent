"""F11 (D-F11-1): record the stretches a parent kept long-term memory OFF.

Why this table exists: a conversation that ENDS while the parent's memory
switch is off leaves no ``memory_commit_jobs`` row at all (``enqueue_commit``
refuses while the switch is off). The ended-session backfill — the safety net
for a missed explicit finish — selects exactly those conversations: recently
ended, no commit-job row. So once the parent turned the switch back on, every
conversation that had ended during the closed stretch was committed as if it
had merely been "missed".

The backfill cannot tell a missed commit from a deliberately uncommitted one
unless the closed stretches are on record. Each switch flip now writes the
period here: ``off_at`` when the parent switches off, ``on_at`` when they
switch back on (NULL while the switch is still off). The backfill then skips
every conversation whose ``ended_at`` falls inside any ``[off_at, on_at)``
period and keeps working for all the others.

Only timestamps and ids are stored — never conversation or memory content.
Additive only: one new table plus its lookup index and its school index.

Revision ID: 0011_parent_memory_off_periods
Revises: 0010_member_cap_default_50
Create Date: 2026-12-23

"""
from __future__ import annotations

from alembic import op

revision = "0011_parent_memory_off_periods"
down_revision = "0010_member_cap_default_50"
branch_labels = None
depends_on = None

CREATE_OFF_PERIODS = """
CREATE TABLE IF NOT EXISTS parent_memory_off_periods (
    id VARCHAR(40) NOT NULL PRIMARY KEY,
    school_id VARCHAR(40) NOT NULL DEFAULT 'sz_pilot',
    user_id VARCHAR(40) NOT NULL,
    off_at TIMESTAMPTZ NOT NULL,
    on_at TIMESTAMPTZ NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    FOREIGN KEY (user_id) REFERENCES users (id)
)
"""

# The backfill asks "does this parent have a period covering this ended_at?"
# for every ended conversation: the lookup goes by (user_id, off_at).
CREATE_OFF_PERIODS_INDEX = (
    "CREATE INDEX IF NOT EXISTS ix_parent_memory_off_periods_user_off "
    "ON parent_memory_off_periods (user_id, off_at)"
)

# Repo convention (WP6.1 / DB-2): every business table that carries school_id
# has its single-column ix_<table>_school index, like the 19 tables of 0007.
CREATE_OFF_PERIODS_SCHOOL_INDEX = (
    "CREATE INDEX IF NOT EXISTS ix_parent_memory_off_periods_school "
    "ON parent_memory_off_periods (school_id)"
)

DROP_OFF_PERIODS_SCHOOL_INDEX = "DROP INDEX IF EXISTS ix_parent_memory_off_periods_school"
DROP_OFF_PERIODS_INDEX = "DROP INDEX IF EXISTS ix_parent_memory_off_periods_user_off"
DROP_OFF_PERIODS = "DROP TABLE IF EXISTS parent_memory_off_periods"


def upgrade() -> None:
    op.execute(CREATE_OFF_PERIODS)
    op.execute(CREATE_OFF_PERIODS_INDEX)
    op.execute(CREATE_OFF_PERIODS_SCHOOL_INDEX)


def downgrade() -> None:
    op.execute(DROP_OFF_PERIODS_SCHOOL_INDEX)
    op.execute(DROP_OFF_PERIODS_INDEX)
    op.execute(DROP_OFF_PERIODS)
