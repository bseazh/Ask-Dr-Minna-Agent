"""B3 (UI 对齐 2026-12-24): users.nickname — how the AI avatar should address the parent.

The consent gate (07_WEBSITE d08/m05) asks 「你希望 AI 分身怎么称呼你？」 as an
optional, ≤12-char input captured alongside the consent acceptance. The answer
has to survive the session (B8 我的计划 greets the parent by it), so it lives
on ``users`` — the row that already carries ``consent_version`` — rather than
on the append-only ``consent_records`` ledger (which must stay an audit trail:
id / school / user / policy_version / action / created_at only).

Nullable with no default: the field is optional (the avatar can fall back to a
neutral address), NULL means "never set", and re-consent simply overwrites it.
Pure add-column: no backfill, no index, no constraint beyond the length
validated at the API layer (trim + ≤12 chars — the column keeps headroom at
VARCHAR(40) so a later policy can relax the input limit without a migration).

Apply targets are the local dev/test databases only (minna_test / minna_e2e);
production deploy of the branch MUST run ``alembic upgrade head`` (ledger R9).

Revision ID: 0015_users_nickname
Revises: 0014_alert_dedup
Create Date: 2026-12-24

"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0015_users_nickname"
down_revision = "0014_alert_dedup"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column("nickname", sa.String(40), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("users", "nickname")
