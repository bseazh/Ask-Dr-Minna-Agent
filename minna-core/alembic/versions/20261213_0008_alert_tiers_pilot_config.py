"""WP6.2b (P7/P6): alert tiers and per-school pilot configuration.

Additive only (compatibility redline: 只加列):

1. ``safety_alerts.tier`` — the Q-6 three-tier triage (``watch`` / ``followup``
   / ``urgent``). Historical rows are backfilled by the same rule the runtime
   uses (guardrail reports and the four bodily-safety reason codes are
   ``urgent``, manual ``other`` is ``followup``), so the desk sees old
   incidents ranked exactly like new ones. The column lands with a
   ``followup`` default so a future insert that forgets the tier degrades to
   the middle band instead of crashing.
2. ``schools`` pilot columns (P6 / Q-5): ``pilot_started_at`` / ``pilot_ends_at``
   (nullable until ops configures them — an unconfigured school is not gated),
   ``member_cap`` (parent-account ceiling, NULL = unlimited) and ``paused``
   (ops-only switch). Pausing or expiry blocks NEW session admits (and queue
   promotion, G-19); sessions already in flight are untouched.

Revision ID: 0008_alert_tiers_pilot_config
Revises: 0007_requests_threshold
Create Date: 2026-12-13

"""
from __future__ import annotations

from alembic import op

revision = "0008_alert_tiers_pilot_config"
down_revision = "0007_requests_threshold"
branch_labels = None
depends_on = None

ADD_TIER = (
    "ALTER TABLE safety_alerts ADD COLUMN IF NOT EXISTS tier VARCHAR(20) "
    "NOT NULL DEFAULT 'followup'"
)

# Same rule as ``tier_for`` in ``domains/safety_admin/persistence.py`` — keep
# the two in sync (a test pins the pair).
BACKFILL_TIER = (
    "UPDATE safety_alerts SET tier = CASE "
    "WHEN alert_type = 'other' AND source <> 'guardrail' THEN 'followup' "
    "ELSE 'urgent' END"
)

ADD_PILOT_STARTED = (
    "ALTER TABLE schools ADD COLUMN IF NOT EXISTS pilot_started_at DATE"
)
ADD_PILOT_ENDS = (
    "ALTER TABLE schools ADD COLUMN IF NOT EXISTS pilot_ends_at DATE"
)
ADD_MEMBER_CAP = (
    "ALTER TABLE schools ADD COLUMN IF NOT EXISTS member_cap INTEGER"
)
ADD_PAUSED = (
    "ALTER TABLE schools ADD COLUMN IF NOT EXISTS paused BOOLEAN "
    "NOT NULL DEFAULT false"
)


def upgrade() -> None:
    op.execute(ADD_TIER)
    op.execute(BACKFILL_TIER)
    op.execute(ADD_PILOT_STARTED)
    op.execute(ADD_PILOT_ENDS)
    op.execute(ADD_MEMBER_CAP)
    op.execute(ADD_PAUSED)


def downgrade() -> None:
    op.execute("ALTER TABLE schools DROP COLUMN IF EXISTS paused")
    op.execute("ALTER TABLE schools DROP COLUMN IF EXISTS member_cap")
    op.execute("ALTER TABLE schools DROP COLUMN IF EXISTS pilot_ends_at")
    op.execute("ALTER TABLE schools DROP COLUMN IF EXISTS pilot_started_at")
    op.execute("ALTER TABLE safety_alerts DROP COLUMN IF EXISTS tier")
