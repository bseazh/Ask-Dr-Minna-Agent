"""F18 (D-F18-4): at most one UNARCHIVED alert per (session, reason code).

Why this index exists: ``insert_alert`` is a plain INSERT and
``safety_alerts`` carried no unique constraint, so five 「想死」 triggers in
one session opened five identical rows (audit D-F18-4) and buried the
on-call desk in noise. The partial unique index
``uq_safety_alerts_open_session`` collapses repeats while the earlier alert
is still live; ``insert_alert`` answers them with the existing row
(INSERT ... ON CONFLICT ... DO NOTHING -> re-read).

The filter is deliberate, mirroring the alert lifecycle
(open -> acknowledged -> resolved, ``update_alert``):
- ``open`` / ``acknowledged`` are the UNARCHIVED statuses — both suppress
  repeats (a claimed alert must not spawn a duplicate for the same line);
- ``resolved`` releases the slot — a re-trigger after a human archived the
  incident is a legitimately NEW alert;
- the key is ``(session_id, alert_type)`` — ``alert_type`` is where the
  internal-report endpoint stores ``reason_code``; cross-session alerts and
  different reason codes never collide, and rows with ``session_id IS NULL``
  (manual registrations without a session) never conflict at all (Postgres
  treats NULLs as distinct), which is the intended manual-path behaviour.

IF PRODUCTION ALREADY HOLDS DUPLICATE OPEN (session, reason) ALERTS,
CREATING THIS INDEX FAILS LOUDLY (duplicate-key error) and the migration
aborts — same policy as 0012: merge the duplicates by hand (acknowledge or
resolve all but one) BEFORE shipping; do not weaken the index to dodge the
failure. Add-only: no column or row changes, ``IF NOT EXISTS`` keeps re-runs
idempotent, and the ORM model declares the same index (models.py) so an
autogenerate diff stays empty.

Revision ID: 0014_alert_dedup
Revises: 0013_deletion_requests_user_idx
Create Date: 2026-12-24

"""
from __future__ import annotations

from alembic import op

revision = "0014_alert_dedup"
down_revision = "0013_deletion_requests_user_idx"
branch_labels = None
depends_on = None

# Same shape as the open-parent-request guard of 0012: the app-level
# SELECT-then-INSERT (if any) cannot close a concurrent-writer race on its
# own; the partial unique index can.
UNIQUE_OPEN_ALERT_PER_SESSION_REASON = (
    "uq_safety_alerts_open_session",
    "CREATE UNIQUE INDEX IF NOT EXISTS uq_safety_alerts_open_session "
    "ON safety_alerts (session_id, alert_type) "
    "WHERE status IN ('open', 'acknowledged')",
)

DROP_UNIQUE_OPEN_ALERT_PER_SESSION = "DROP INDEX IF EXISTS uq_safety_alerts_open_session"


def upgrade() -> None:
    op.execute(UNIQUE_OPEN_ALERT_PER_SESSION_REASON[1])


def downgrade() -> None:
    op.execute(DROP_UNIQUE_OPEN_ALERT_PER_SESSION)
