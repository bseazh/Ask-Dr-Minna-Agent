"""Perf: index deletion_requests(user_id) — deletion_block_reason is hot.

Why this index exists: ``minna.shared.identity.deletion_block_reason`` (F14
D-F14-2, Task 9) runs on EVERY authenticated request — ``get_current_actor``,
the engine-facing ``verify_parent_token`` and the OTP login all call it — and
its query filters ``deletion_requests`` by ``user_id`` (plus trigger/type/
status). The partial unique index from 0012 only covers the two OPEN
statuses, so the ``purged`` arm (and every non-open lookup) full-scanned the
table once per request. This add-only index gives that probe a user-id path.

Add-only: no column or row changes, ``IF NOT EXISTS`` keeps re-runs idempotent,
and the legacy ``trigger='withdraw_consent'`` pipeline is untouched.

Revision ID: 0013_deletion_requests_user_idx
Revises: 0012_deletion_open_unique
Create Date: 2026-12-23

"""
from __future__ import annotations

from alembic import op

revision = "0013_deletion_requests_user_idx"
down_revision = "0012_deletion_open_unique"
branch_labels = None
depends_on = None

# Same shape as the other single-column helper indexes (0004/0007/0011):
# declared on the ORM model too (models.py bottom index block) so an
# autogenerate diff stays empty.
IX_DELETION_REQUESTS_USER = (
    "ix_deletion_requests_user",
    "CREATE INDEX IF NOT EXISTS ix_deletion_requests_user "
    "ON deletion_requests (user_id)",
)

DROP_IX_DELETION_REQUESTS_USER = "DROP INDEX IF EXISTS ix_deletion_requests_user"


def upgrade() -> None:
    op.execute(IX_DELETION_REQUESTS_USER[1])


def downgrade() -> None:
    op.execute(DROP_IX_DELETION_REQUESTS_USER)
