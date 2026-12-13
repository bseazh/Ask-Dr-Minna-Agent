"""WP6.2c (P5/Q-4): survey entry config + anonymous participation codes.

- ``schools.pretest_url`` / ``schools.posttest_url``: the questionnaire links
  are an ops configuration item (Q-4); the real links arrive later, so the
  columns start NULL and the parent card simply hides a missing link.
- ``survey_participations``: one row per (parent, kind). Only the SHA-256 of
  the participation code is stored (Q-4: the account↔code mapping is never
  kept in plaintext); the code itself is shown to the parent exactly once, at
  generation time, and regenerating invalidates the previous code.
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0009_survey_config_codes"
down_revision = "0008_alert_tiers_pilot_config"
branch_labels = None
depends_on = None

ADD_URLS = [
    "ALTER TABLE schools ADD COLUMN IF NOT EXISTS pretest_url VARCHAR(500)",
    "ALTER TABLE schools ADD COLUMN IF NOT EXISTS posttest_url VARCHAR(500)",
]

CREATE_PARTICIPATIONS = """
CREATE TABLE IF NOT EXISTS survey_participations (
    id VARCHAR(40) PRIMARY KEY,
    school_id VARCHAR(64) NOT NULL,
    user_id VARCHAR(64) NOT NULL,
    kind VARCHAR(10) NOT NULL,
    code_hash VARCHAR(64) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT survey_participations_kind CHECK (kind IN ('pre', 'post')),
    CONSTRAINT survey_participations_user_kind_unique UNIQUE (user_id, kind)
)
"""

DROP_PARTICIPATIONS = "DROP TABLE IF EXISTS survey_participations"
DROP_URLS = [
    "ALTER TABLE schools DROP COLUMN IF EXISTS posttest_url",
    "ALTER TABLE schools DROP COLUMN IF EXISTS pretest_url",
]


def upgrade() -> None:
    for stmt in ADD_URLS:
        op.execute(stmt)
    op.execute(CREATE_PARTICIPATIONS)


def downgrade() -> None:
    op.execute(DROP_PARTICIPATIONS)
    for stmt in DROP_URLS:
        op.execute(stmt)
