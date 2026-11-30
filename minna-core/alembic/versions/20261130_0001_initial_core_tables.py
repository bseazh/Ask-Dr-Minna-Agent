"""initial core tables: 16 business tables + job_queue + append-only ledger trigger

Revision ID: 0001_initial_core
Revises:
Create Date: 2026-11-30

"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision = "0001_initial_core"
down_revision = None
branch_labels = None
depends_on = None

SCHOOLS_SEED = [
    {"id": "sz_pilot", "code": "sz_pilot", "name": "深圳试点学校"},
    {"id": "mo_pilot", "code": "mo_pilot", "name": "澳门试点学校"},
]


def _school_id_column():
    return sa.Column("school_id", sa.String(40), nullable=True)


def upgrade() -> None:
    op.create_table(
        "schools",
        sa.Column("id", sa.String(40), primary_key=True),
        sa.Column("code", sa.String(40), nullable=False, unique=True),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_table(
        "users",
        sa.Column("id", sa.String(40), primary_key=True),
        sa.Column("school_id", sa.String(40), sa.ForeignKey("schools.id"), nullable=False, server_default="sz_pilot"),
        sa.Column("phone_e164", sa.String(20), unique=True),
        sa.Column("role", sa.String(20), nullable=False, server_default="parent"),
        sa.Column("consent_version", sa.String(40)),
        sa.Column("status", sa.String(20), nullable=False, server_default="active"),
        sa.Column("token_invalid_before", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_table(
        "user_identities",
        sa.Column("id", sa.String(40), primary_key=True),
        sa.Column("school_id", sa.String(40), sa.ForeignKey("schools.id"), server_default="sz_pilot"),
        sa.Column("user_id", sa.String(40), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("provider", sa.String(20), nullable=False),
        sa.Column("provider_uid", sa.String(160), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.UniqueConstraint("provider", "provider_uid", name="uq_identity_provider_uid"),
    )
    op.create_table(
        "consent_records",
        sa.Column("id", sa.String(40), primary_key=True),
        sa.Column("school_id", sa.String(40), sa.ForeignKey("schools.id"), server_default="sz_pilot"),
        sa.Column("user_id", sa.String(40), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("policy_version", sa.String(40), nullable=False),
        sa.Column("action", sa.String(20), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_table(
        "deletion_requests",
        sa.Column("id", sa.String(40), primary_key=True),
        sa.Column("school_id", sa.String(40), sa.ForeignKey("schools.id"), server_default="sz_pilot"),
        sa.Column("user_id", sa.String(40), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("trigger", sa.String(40), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="pending"),
        sa.Column("requested_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("completed_at", sa.DateTime(timezone=True)),
    )
    op.create_table(
        "knowledge_assets",
        sa.Column("id", sa.String(40), primary_key=True),
        sa.Column("school_id", sa.String(40)),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("asset_type", sa.String(20), nullable=False),
        sa.Column("current_version_id", sa.String(40)),
        sa.Column("created_by", sa.String(40), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_table(
        "knowledge_versions",
        sa.Column("id", sa.String(40), primary_key=True),
        sa.Column("school_id", sa.String(40)),
        sa.Column("asset_id", sa.String(40), sa.ForeignKey("knowledge_assets.id"), nullable=False),
        sa.Column("version_no", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("license_source", sa.String(300), nullable=False),
        sa.Column("storage_key", sa.String(300)),
        sa.Column("checksum_sha256", sa.String(64)),
        sa.Column("source_filename", sa.String(200)),
        sa.Column("ov_resource_uri", sa.String(300)),
        sa.Column("parse_status", sa.String(20), nullable=False, server_default="ready"),
        sa.Column("publish_status", sa.String(20), nullable=False, server_default="pending_review"),
        sa.Column("extracted_preview", sa.Text(), nullable=False, server_default=""),
        sa.Column("uploader_id", sa.String(40), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_index("ix_knowledge_versions_publish_status", "knowledge_versions", ["publish_status"])
    op.create_table(
        "knowledge_reviews",
        sa.Column("id", sa.String(40), primary_key=True),
        sa.Column("school_id", sa.String(40)),
        sa.Column("version_id", sa.String(40), sa.ForeignKey("knowledge_versions.id"), nullable=False),
        sa.Column("reviewer_id", sa.String(40), nullable=False),
        sa.Column("decision", sa.String(20), nullable=False),
        sa.Column("comment", sa.Text(), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_table(
        "media_catalog_items",
        sa.Column("id", sa.String(40), primary_key=True),
        sa.Column("school_id", sa.String(40)),
        sa.Column("section", sa.String(30), nullable=False),
        sa.Column("category_code", sa.String(40), nullable=False),
        sa.Column("category_label_zh", sa.String(60), server_default=""),
        sa.Column("title_zh", sa.String(200), nullable=False),
        sa.Column("title_en", sa.String(200), server_default=""),
        sa.Column("duration_sec", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("cos_key", sa.String(300)),
        sa.Column("printable_cos_key", sa.String(300)),
        sa.Column("is_published", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_table(
        "chat_sessions",
        sa.Column("id", sa.String(40), primary_key=True),
        sa.Column("school_id", sa.String(40), nullable=False, server_default="sz_pilot"),
        sa.Column("user_id", sa.String(40), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("mode", sa.String(20), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="ready"),
        sa.Column("queued_position", sa.Integer()),
        sa.Column("engine_room_id", sa.String(80)),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("first_utterance_at", sa.DateTime(timezone=True)),
        sa.Column("ended_at", sa.DateTime(timezone=True)),
        sa.Column("billable_seconds", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("free_audio_offered", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.create_index("ix_chat_sessions_user_mode", "chat_sessions", ["user_id", "mode"])
    op.create_table(
        "chat_messages",
        sa.Column("id", sa.String(40), primary_key=True),
        sa.Column("school_id", sa.String(40), nullable=False, server_default="sz_pilot"),
        sa.Column("session_id", sa.String(40), sa.ForeignKey("chat_sessions.id"), nullable=False),
        sa.Column("user_id", sa.String(40), nullable=False),
        sa.Column("role", sa.String(20), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_table(
        "action_plans",
        sa.Column("id", sa.String(40), primary_key=True),
        sa.Column("school_id", sa.String(40), nullable=False, server_default="sz_pilot"),
        sa.Column("user_id", sa.String(40), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("session_id", sa.String(40)),
        sa.Column("title", sa.String(120), nullable=False),
        sa.Column("detail", sa.Text(), nullable=False, server_default=""),
        sa.Column("opt_in_confirmed", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("status", sa.String(20), nullable=False, server_default="active"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_table(
        "session_reports",
        sa.Column("id", sa.String(40), primary_key=True),
        sa.Column("school_id", sa.String(40), nullable=False, server_default="sz_pilot"),
        sa.Column("user_id", sa.String(40), nullable=False),
        sa.Column("session_id", sa.String(40)),
        sa.Column("report_status", sa.String(20), nullable=False, server_default="generating"),
        sa.Column("content", sa.Text(), nullable=False, server_default=""),
        sa.Column("style_check_passed", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_table(
        "minute_ledger",
        sa.Column("id", sa.String(40), primary_key=True),
        sa.Column("school_id", sa.String(40), nullable=False, server_default="sz_pilot"),
        sa.Column("user_id", sa.String(40), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("delta_seconds", sa.Integer(), nullable=False),
        sa.Column("balance_after_seconds", sa.Integer(), nullable=False),
        sa.Column("event_type", sa.String(40), nullable=False),
        sa.Column("ref_id", sa.String(80)),
        sa.Column("idempotency_key", sa.String(120), nullable=False, unique=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_index("ix_minute_ledger_user_created", "minute_ledger", ["user_id", "created_at"])
    op.create_table(
        "payment_proofs",
        sa.Column("id", sa.String(40), primary_key=True),
        sa.Column("school_id", sa.String(40), nullable=False, server_default="sz_pilot"),
        sa.Column("user_id", sa.String(40), nullable=False),
        sa.Column("plan_code", sa.String(40)),
        sa.Column("proof_type", sa.String(30), nullable=False, server_default="screenshot"),
        sa.Column("storage_key", sa.String(300)),
        sa.Column("declared_seconds", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("status", sa.String(20), nullable=False, server_default="pending"),
        sa.Column("reviewed_by", sa.String(40)),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("reviewed_at", sa.DateTime(timezone=True)),
    )
    op.create_table(
        "safety_alerts",
        sa.Column("id", sa.String(40), primary_key=True),
        sa.Column("school_id", sa.String(40), nullable=False, server_default="sz_pilot"),
        sa.Column("user_id", sa.String(40), nullable=False),
        sa.Column("session_id", sa.String(40)),
        sa.Column("alert_type", sa.String(40), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="open"),
        sa.Column("delivery_status", sa.String(20), nullable=False, server_default="pending"),
        sa.Column("notified_channels", JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("acknowledged_at", sa.DateTime(timezone=True)),
        sa.Column("resolved_at", sa.DateTime(timezone=True)),
    )
    op.create_table(
        "audit_logs",
        sa.Column("id", sa.String(40), primary_key=True),
        sa.Column("school_id", sa.String(40)),
        sa.Column("actor_id", sa.String(40)),
        sa.Column("action", sa.String(60), nullable=False),
        sa.Column("target_type", sa.String(40)),
        sa.Column("target_id", sa.String(40)),
        sa.Column("detail", JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_table(
        "job_queue",
        sa.Column("id", sa.String(40), primary_key=True),
        sa.Column("school_id", sa.String(40)),
        sa.Column("job_type", sa.String(60), nullable=False),
        sa.Column("payload", JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("status", sa.String(20), nullable=False, server_default="queued"),
        sa.Column("run_key", sa.String(120), unique=True),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("max_attempts", sa.Integer(), nullable=False, server_default="5"),
        sa.Column("locked_by", sa.String(80)),
        sa.Column("locked_at", sa.DateTime(timezone=True)),
        sa.Column("last_error", sa.Text()),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
    )
    op.create_index("ix_job_queue_claim", "job_queue", ["status", "created_at"])

    # Redline: the minute ledger is append-only. Enforce at the database level so a
    # rogue code path can never rewrite billing history.
    op.execute(
        """
        CREATE FUNCTION minute_ledger_append_only_guard() RETURNS trigger AS $$
        BEGIN
            RAISE EXCEPTION 'minute_ledger is append-only: % blocked', TG_OP;
        END;
        $$ LANGUAGE plpgsql;
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_minute_ledger_append_only
        BEFORE UPDATE OR DELETE ON minute_ledger
        FOR EACH ROW EXECUTE FUNCTION minute_ledger_append_only_guard();
        """
    )

    for row in SCHOOLS_SEED:
        op.execute(
            "INSERT INTO schools (id, code, name) VALUES ('{id}', '{code}', '{name}') "
            "ON CONFLICT (id) DO NOTHING".format(**row)
        )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_minute_ledger_append_only ON minute_ledger")
    op.execute("DROP FUNCTION IF EXISTS minute_ledger_append_only_guard()")
    # Indexes are dropped together with their tables by PostgreSQL.
    for table in (
        "job_queue",
        "audit_logs",
        "safety_alerts",
        "payment_proofs",
        "minute_ledger",
        "session_reports",
        "action_plans",
        "chat_messages",
        "chat_sessions",
        "media_catalog_items",
        "knowledge_reviews",
        "knowledge_versions",
        "knowledge_assets",
        "deletion_requests",
        "consent_records",
        "user_identities",
        "users",
        "schools",
    ):
        op.drop_table(table)
