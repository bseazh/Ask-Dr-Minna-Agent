"""F14 (D-F14-1): at most one OPEN parent data-request per (parent, type).

Why this index exists: ``submit_request`` guards duplicates with a
SELECT-then-INSERT. Under READ COMMITTED two concurrent same-type
submissions can both run the SELECT (finding nothing), both pass it, and
both INSERT — the parent sees two 201s for one "delete my data" tap. The
SELECT-then-INSERT cannot see the row a concurrent submitter is about to
commit; this partial unique index is what actually forbids the second row.

The filter is deliberate: only ``trigger='parent_request'`` rows in the two
OPEN statuses (``submitted`` / ``accepted``) are unique. A parent may hold a
``delete`` and an ``export`` request at once (the open-check is per type),
the legacy ``trigger='withdraw_consent'`` pipeline and historical
``purged`` / completed rows keep as many rows as they already have, and a
parent may re-submit after a request reaches a terminal state. The wp6.1
delivery note worried a unique index would clash with the legacy withdraw
path — the ``trigger`` predicate is exactly what keeps the two pipelines
independent.

IF PRODUCTION ALREADY HOLDS DUPLICATE OPEN REQUESTS, CREATING THIS INDEX
FAILS LOUDLY (duplicate-key error) AND THE MIGRATION ABORTS. That failure is
deliberate: silently keeping one of the duplicates would mean an unreviewed
deletion or export request disappears from the ops worklist. Merge the
duplicates by hand (accept/complete or delete one) BEFORE shipping the
migration; do not weaken the index to dodge the failure.

Revision ID: 0012_deletion_open_unique
Revises: 0011_parent_memory_off_periods
Create Date: 2026-12-23

"""
from __future__ import annotations

from alembic import op

# NOTE: alembic's version_num column is varchar(32); the natural id
# "0012_deletion_request_open_unique" is 33 chars and cannot be recorded,
# so the revision id drops the "request_" segment. The file name and the
# index name carry the full wording instead.
revision = "0012_deletion_open_unique"
down_revision = "0011_parent_memory_off_periods"
branch_labels = None
depends_on = None

# Same shape as the active-commit-job guard of 0004: a SELECT-then-INSERT
# cannot close the race window on its own; the partial unique index can.
UNIQUE_OPEN_PARENT_REQUEST = (
    "uq_deletion_requests_open_parent",
    "CREATE UNIQUE INDEX IF NOT EXISTS uq_deletion_requests_open_parent "
    "ON deletion_requests (user_id, request_type) "
    "WHERE trigger = 'parent_request' AND status IN ('submitted', 'accepted')",
)

DROP_UNIQUE_OPEN_PARENT_REQUEST = "DROP INDEX IF EXISTS uq_deletion_requests_open_parent"


def upgrade() -> None:
    op.execute(UNIQUE_OPEN_PARENT_REQUEST[1])


def downgrade() -> None:
    op.execute(DROP_UNIQUE_OPEN_PARENT_REQUEST)
