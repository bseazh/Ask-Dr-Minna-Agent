"""content review + articles: pending-review gate on media_catalog_items (WP3a/WP3b)

Additive only (compatibility redline: 只加列，不改不删):

1. Review columns on ``media_catalog_items``: ``review_status`` /
   ``uploader_id`` / ``reviewer_id`` / ``reviewed_at`` / ``review_comment`` /
   ``self_review``. ``review_status`` has NO column default on purpose —
   every writer sets it explicitly, so a forgotten assignment can never
   auto-publish. Existing rows (and the startup sample seed) were all live
   published content before this change, so they are backfilled to
   'approved' in the same migration; new uploads go through 'pending_review'
   and stay invisible to parents until a reviewer approves.
2. Article columns (Q-3: 图文页): ``content_type`` ('media' backfill /
   'article') and ``body_zh``. Articles reuse the signed-URL plumbing via
   ``cover_key`` and are excluded from the home three blocks.
3. ``school_id`` composite index (P13): review-queue and parent listing
   filters both drive off (school_id, review_status).

Old code against the new database keeps working: the legacy reader only
checks ``is_published`` and never references the new columns.

Revision ID: 0006_content_review
Revises: 0005_school_invites
Create Date: 2026-12-13

"""
from __future__ import annotations

from alembic import op

revision = "0006_content_review"
down_revision = "0005_school_invites"
branch_labels = None
depends_on = None

ADD_COLUMNS = (
    "review_status VARCHAR(20) NULL",
    "uploader_id VARCHAR(40) NULL",
    "reviewer_id VARCHAR(40) NULL",
    "reviewed_at TIMESTAMPTZ NULL",
    "review_comment VARCHAR(300) NULL",
    "self_review BOOLEAN NULL",
    "content_type VARCHAR(20) NULL",
    "body_zh TEXT NULL",
)

BACKFILL = (
    # Everything that existed before the review gate was live published
    # content: keep it visible under the stricter reader too.
    "UPDATE media_catalog_items SET review_status = 'approved' WHERE review_status IS NULL",
    "UPDATE media_catalog_items SET content_type = 'media' WHERE content_type IS NULL",
)

INDEXES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("ix_media_catalog_school_review", ("school_id", "review_status")),
    ("ix_media_catalog_school_type", ("school_id", "content_type")),
)


def upgrade() -> None:
    for column in ADD_COLUMNS:
        op.execute(f"ALTER TABLE media_catalog_items ADD COLUMN IF NOT EXISTS {column}")
    for statement in BACKFILL:
        op.execute(statement)
    for name, columns in INDEXES:
        op.execute(
            f'CREATE INDEX IF NOT EXISTS "{name}" '
            f'ON "media_catalog_items" ({", ".join(columns)})'
        )


def downgrade() -> None:
    for name, _ in reversed(INDEXES):
        op.execute(f'DROP INDEX IF EXISTS "{name}"')
    for column in reversed(ADD_COLUMNS):
        name = column.split(" ")[0]
        op.execute(f"ALTER TABLE media_catalog_items DROP COLUMN IF EXISTS {name}")
