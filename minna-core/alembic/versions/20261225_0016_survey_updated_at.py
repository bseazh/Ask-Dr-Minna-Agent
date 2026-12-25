"""RF5: survey_participations.updated_at — the regenerate-cooldown anchor.

Re-issuing a participation code rewrites the same (user_id, kind) row via
UPSERT; the 30-second regenerate cooldown (RF5) needs to know WHEN the row
was last written, so the UPSERT now stamps ``updated_at`` explicitly and the
cooldown compares it against ``now``. Pure add-column with a server default:
existing rows get ``now()`` at migration time, which only means "long ago"
for cooldown purposes — no backfill needed.

The column also feeds the truthful ``regenerated`` audit signal (the UPSERT
detects insert-vs-update via ``RETURNING (xmax = 0)``); ``created_at`` stays
the first-issuance timestamp the parent card shows.

Apply targets are the local dev/test databases only (minna_test_a /
minna_test / minna_e2e); production deploy of the branch MUST run
``alembic upgrade head`` (ledger R9).

Revision ID: 0016_survey_updated_at
Revises: 0015_users_nickname
Create Date: 2026-12-25

"""
from __future__ import annotations

from alembic import op

revision = "0016_survey_updated_at"
down_revision = "0015_users_nickname"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE survey_participations "
        "ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ NOT NULL DEFAULT now()"
    )


def downgrade() -> None:
    op.drop_column("survey_participations", "updated_at")
