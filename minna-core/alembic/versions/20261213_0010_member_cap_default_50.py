"""F19 close-out (Q-5): the pilot member cap defaults to 50.

Q-5 wording: 「人数上限默认 50、可改」. WP6.2b shipped the cap as
NULL = unlimited, which matched neither the default nor the spirit of a
bounded pilot. ``SET DEFAULT 50`` only affects school rows inserted from now
on — existing rows (and any row explicitly set back to NULL by ops, which
still means unlimited) keep their current behaviour, so this is purely
additive and backwards compatible.
"""
from __future__ import annotations

from alembic import op

revision = "0010_member_cap_default_50"
down_revision = "0009_survey_config_codes"
branch_labels = None
depends_on = None

SET_DEFAULT = "ALTER TABLE schools ALTER COLUMN member_cap SET DEFAULT 50"
DROP_DEFAULT = "ALTER TABLE schools ALTER COLUMN member_cap DROP DEFAULT"


def upgrade() -> None:
    op.execute(SET_DEFAULT)


def downgrade() -> None:
    op.execute(DROP_DEFAULT)
