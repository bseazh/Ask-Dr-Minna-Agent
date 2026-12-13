"""school invites: invite-code registration (WP2 step 6 / A9-4, A9-5)

Additive only (compatibility redline: 只加表、只加列):

1. New ``school_invites`` table: one school's invite codes with the per-code
   quota (``max_uses`` / ``used_count``), an optional ``expires_at`` and the
   ``active`` / ``disabled`` status. Old codes stay as records forever — only
   their status changes.
2. ``users`` gains a nullable ``invite_id`` pointing at the invite that
   admitted the account (NULL for accounts created before invites existed).

The unique ``code`` plus the CHECK on the counter back the atomic
conditional-UPDATE redeem (``used_count < max_uses``); concurrency is settled
by the row lock that UPDATE takes, not by the schema alone.

Revision ID: 0005_school_invites
Revises: 0004_memory_commit
Create Date: 2026-12-12

"""
from __future__ import annotations

from alembic import op

revision = "0005_school_invites"
down_revision = "0004_memory_commit"
branch_labels = None
depends_on = None

CREATE_SCHOOL_INVITES = """
CREATE TABLE IF NOT EXISTS school_invites (
    id VARCHAR(40) NOT NULL PRIMARY KEY,
    school_id VARCHAR(40) NOT NULL,
    code VARCHAR(16) NOT NULL UNIQUE,
    max_uses INTEGER NOT NULL,
    used_count INTEGER NOT NULL DEFAULT 0,
    expires_at TIMESTAMPTZ NULL,
    status VARCHAR(20) NOT NULL DEFAULT 'active',
    created_by VARCHAR(40) NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT ck_invites_used_within_quota CHECK (used_count >= 0 AND used_count <= max_uses)
)
"""

ADD_INVITE_ID = "ALTER TABLE users ADD COLUMN IF NOT EXISTS invite_id VARCHAR(40)"

FK_INVITE_ID = (
    "ALTER TABLE users ADD CONSTRAINT fk_users_invite_id "
    "FOREIGN KEY (invite_id) REFERENCES school_invites (id)"
)

INDEXES: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    ("ix_school_invites_school_status", "school_invites", ("school_id", "status")),
)


def upgrade() -> None:
    op.execute(CREATE_SCHOOL_INVITES)
    op.execute(ADD_INVITE_ID)
    op.execute(FK_INVITE_ID)
    for name, table, columns in INDEXES:
        op.execute(
            f'CREATE INDEX IF NOT EXISTS "{name}" '
            f'ON "{table}" ({", ".join(columns)})'
        )


def downgrade() -> None:
    op.execute("ALTER TABLE users DROP CONSTRAINT IF EXISTS fk_users_invite_id")
    for name, _, _ in reversed(INDEXES):
        op.execute(f'DROP INDEX IF EXISTS "{name}"')
    op.execute("ALTER TABLE users DROP COLUMN IF EXISTS invite_id")
    op.execute("DROP TABLE IF EXISTS school_invites")
