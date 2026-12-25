"""SQLAlchemy ORM models for the 16 business tables + job_queue (Spec 01).

Conventions (redlines):
- Every business table carries ``school_id`` for tenant isolation (sz_pilot / mo_pilot).
- ``minute_ledger`` is append-only: the initial migration installs a trigger that
  rejects UPDATE/DELETE at the database level.
- ``job_queue`` replaces Redis: workers claim rows via
  ``SELECT ... FOR UPDATE SKIP LOCKED``.
"""
from __future__ import annotations

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    text as sa_text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class School(Base):
    __tablename__ = "schools"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    code: Mapped[str] = mapped_column(String(40), unique=True)
    name: Mapped[str] = mapped_column(String(120))
    # WP6.1 (P11): open-alert threshold for the per-school summary; NULL means
    # the ops default (3). Purely a display/worklist knob — no engine gates on it.
    alert_threshold: Mapped[int | None] = mapped_column(Integer)
    # WP6.2b (P6/Q-5): pilot window and capacity. Dates stay nullable — an
    # unconfigured school is not gated; the ops pilot-config endpoint enforces
    # "both required" at save time instead. ``member_cap`` counts parent
    # accounts (NULL = unlimited); ``paused`` is the ops-only kill switch that
    # blocks NEW admits (and queue promotion, G-19), never live sessions.
    pilot_started_at: Mapped[object | None] = mapped_column(Date)
    pilot_ends_at: Mapped[object | None] = mapped_column(Date)
    member_cap: Mapped[int | None] = mapped_column(Integer)
    paused: Mapped[bool] = mapped_column(Boolean, default=False)
    # WP6.2c (P5/Q-4): the pre/post questionnaire links are an ops config
    # item; NULL until the real links arrive and the parent card hides them.
    pretest_url: Mapped[str | None] = mapped_column(String(500))
    posttest_url: Mapped[str | None] = mapped_column(String(500))
    created_at: Mapped[object] = mapped_column(DateTime(timezone=True), server_default=func.now())


class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    school_id: Mapped[str] = mapped_column(
        String(40), ForeignKey("schools.id"), default="sz_pilot"
    )
    phone_e164: Mapped[str | None] = mapped_column(String(20), unique=True)
    role: Mapped[str] = mapped_column(String(20), default="parent")
    consent_version: Mapped[str | None] = mapped_column(String(40))
    # B3 (UI 对齐 2026-12-24): 「你希望 AI 分身怎么称呼你？」 — optional ≤12-char
    # answer captured at the consent gate (migration 0015). NULL = never set.
    nickname: Mapped[str | None] = mapped_column(String(40))
    status: Mapped[str] = mapped_column(String(20), default="active")
    # WP2 step 6: the invite that admitted this account (NULL for accounts
    # created before invite-code registration existed).
    invite_id: Mapped[str | None] = mapped_column(
        String(40), ForeignKey("school_invites.id")
    )
    token_invalid_before: Mapped[object | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[object] = mapped_column(DateTime(timezone=True), server_default=func.now())


class SchoolInvite(Base):
    """One school's invite code (WP2 step 6): quota + validity + status.

    Redeem is an atomic conditional UPDATE (``used_count < max_uses``, active,
    not expired); disabled/superseded codes stay as records — nothing here is
    ever deleted.
    """

    __tablename__ = "school_invites"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    school_id: Mapped[str] = mapped_column(
        String(40), ForeignKey("schools.id")
    )
    code: Mapped[str] = mapped_column(String(16), unique=True)
    max_uses: Mapped[int] = mapped_column(Integer)
    used_count: Mapped[int] = mapped_column(Integer, default=0)
    expires_at: Mapped[object | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(20), default="active")  # active / disabled
    created_by: Mapped[str | None] = mapped_column(String(40))
    created_at: Mapped[object] = mapped_column(DateTime(timezone=True), server_default=func.now())


class UserIdentity(Base):
    __tablename__ = "user_identities"
    __table_args__ = (UniqueConstraint("provider", "provider_uid", name="uq_identity_provider_uid"),)

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    school_id: Mapped[str] = mapped_column(String(40), ForeignKey("schools.id"), default="sz_pilot")
    user_id: Mapped[str] = mapped_column(String(40), ForeignKey("users.id"))
    provider: Mapped[str] = mapped_column(String(20))  # phone / wechat / email
    provider_uid: Mapped[str] = mapped_column(String(160))
    created_at: Mapped[object] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ConsentRecord(Base):
    __tablename__ = "consent_records"  # append-only by contract

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    school_id: Mapped[str] = mapped_column(String(40), ForeignKey("schools.id"), default="sz_pilot")
    user_id: Mapped[str] = mapped_column(String(40), ForeignKey("users.id"))
    policy_version: Mapped[str] = mapped_column(String(40))
    action: Mapped[str] = mapped_column(String(20))  # accepted / withdrawn
    created_at: Mapped[object] = mapped_column(DateTime(timezone=True), server_default=func.now())


class DeletionRequest(Base):
    __tablename__ = "deletion_requests"
    # F14 (D-F14-1): at most one OPEN parent data-request per (parent, type).
    # The SELECT-then-INSERT in parent_requests.service cannot see a row a
    # concurrent submitter is about to commit — this partial unique index
    # (installed by migration 0012, same shape as 0004's active-job guard)
    # is what actually forbids the duplicate. The ``trigger`` filter keeps
    # the legacy withdraw_consent pipeline and terminal (purged/completed)
    # rows out of the constraint.
    __table_args__ = (
        Index(
            "uq_deletion_requests_open_parent",
            "user_id",
            "request_type",
            unique=True,
            postgresql_where=sa_text(
                "trigger = 'parent_request' "
                "AND status IN ('submitted', 'accepted')"
            ),
        ),
    )

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    school_id: Mapped[str] = mapped_column(String(40), ForeignKey("schools.id"), default="sz_pilot")
    user_id: Mapped[str] = mapped_column(String(40), ForeignKey("users.id"))
    trigger: Mapped[str] = mapped_column(String(40))
    status: Mapped[str] = mapped_column(String(20), default="pending")
    # WP6.1 (P4/G-13): ``delete`` (purge my data) vs ``export`` (give me a
    # copy). Consent-withdrawal rows keep the legacy ``delete`` default; the
    # parent-submitted pipeline starts at ``submitted`` and only an ops
    # ``accept`` hands a delete request to the purge worker.
    request_type: Mapped[str] = mapped_column(String(20), default="delete")
    requested_at: Mapped[object] = mapped_column(DateTime(timezone=True), server_default=func.now())
    completed_at: Mapped[object | None] = mapped_column(DateTime(timezone=True))


class KnowledgeAsset(Base):
    __tablename__ = "knowledge_assets"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    school_id: Mapped[str | None] = mapped_column(String(40))  # NULL = global library
    title: Mapped[str] = mapped_column(String(200))
    asset_type: Mapped[str] = mapped_column(String(20))  # pdf / docx / audio / video / tool
    current_version_id: Mapped[str | None] = mapped_column(String(40))
    created_by: Mapped[str] = mapped_column(String(40))
    created_at: Mapped[object] = mapped_column(DateTime(timezone=True), server_default=func.now())


class KnowledgeVersion(Base):
    __tablename__ = "knowledge_versions"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    school_id: Mapped[str | None] = mapped_column(String(40))
    asset_id: Mapped[str] = mapped_column(String(40), ForeignKey("knowledge_assets.id"))
    version_no: Mapped[int] = mapped_column(Integer, default=1)
    license_source: Mapped[str] = mapped_column(String(300))  # mandatory (C11)
    storage_key: Mapped[str | None] = mapped_column(String(300))
    checksum_sha256: Mapped[str | None] = mapped_column(String(64))
    source_filename: Mapped[str | None] = mapped_column(String(200))
    ov_resource_uri: Mapped[str | None] = mapped_column(String(300))
    parse_status: Mapped[str] = mapped_column(String(20), default="ready")
    publish_status: Mapped[str] = mapped_column(String(20), default="pending_review")
    extracted_preview: Mapped[str] = mapped_column(Text, default="")
    uploader_id: Mapped[str] = mapped_column(String(40))
    created_at: Mapped[object] = mapped_column(DateTime(timezone=True), server_default=func.now())


class KnowledgeReview(Base):
    __tablename__ = "knowledge_reviews"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    school_id: Mapped[str | None] = mapped_column(String(40))
    version_id: Mapped[str] = mapped_column(String(40), ForeignKey("knowledge_versions.id"))
    reviewer_id: Mapped[str] = mapped_column(String(40))  # must differ from uploader (D-3)
    decision: Mapped[str] = mapped_column(String(20))
    comment: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[object] = mapped_column(DateTime(timezone=True), server_default=func.now())


class MediaCatalogItem(Base):
    __tablename__ = "media_catalog_items"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    school_id: Mapped[str | None] = mapped_column(String(40))
    section: Mapped[str] = mapped_column(String(30))  # video_library / audio_calm / toolbox
    category_code: Mapped[str] = mapped_column(String(40))
    category_label_zh: Mapped[str] = mapped_column(String(60), default="")
    title_zh: Mapped[str] = mapped_column(String(200))
    title_en: Mapped[str] = mapped_column(String(200), default="")
    duration_sec: Mapped[int] = mapped_column(Integer, default=0)
    cos_key: Mapped[str | None] = mapped_column(String(300))
    printable_cos_key: Mapped[str | None] = mapped_column(String(300))
    # Spec 16 M-C1: rich micro-lesson extras (cover image key + 30-char blurbs).
    cover_key: Mapped[str | None] = mapped_column(String(300))
    summary_zh: Mapped[str] = mapped_column(String(300), default="")
    summary_en: Mapped[str] = mapped_column(String(300), default="")
    is_published: Mapped[bool] = mapped_column(Boolean, default=True)
    # WP3a content review (C1/C2): no column default — every writer sets the
    # status explicitly so a forgotten assignment can never auto-publish.
    # Pre-review rows were backfilled to 'approved' by migration 0006.
    review_status: Mapped[str | None] = mapped_column(String(20))  # pending_review/approved/rejected
    uploader_id: Mapped[str | None] = mapped_column(String(40))
    reviewer_id: Mapped[str | None] = mapped_column(String(40))
    reviewed_at: Mapped[object] = mapped_column(DateTime(timezone=True), nullable=True)
    review_comment: Mapped[str | None] = mapped_column(String(300))  # rejection reason
    self_review: Mapped[bool | None] = mapped_column(Boolean)  # ops super-admin reviewed own upload
    # WP3b articles (C3/C4): 'media' rows backfilled by migration 0006; articles
    # are written explicitly and never rendered in the home three blocks.
    content_type: Mapped[str | None] = mapped_column(String(20))  # media/article
    body_zh: Mapped[str | None] = mapped_column(Text)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[object] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ChatSession(Base):
    __tablename__ = "chat_sessions"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    school_id: Mapped[str] = mapped_column(String(40), default="sz_pilot")
    user_id: Mapped[str] = mapped_column(String(40), ForeignKey("users.id"))
    mode: Mapped[str] = mapped_column(String(20))  # text / audio_only / avatar_video
    status: Mapped[str] = mapped_column(String(20), default="ready")
    queued_position: Mapped[int | None] = mapped_column(Integer)
    engine_room_id: Mapped[str | None] = mapped_column(String(80))
    created_at: Mapped[object] = mapped_column(DateTime(timezone=True), server_default=func.now())
    # Billing timer only starts at the first spoken utterance (Spec 05).
    first_utterance_at: Mapped[object | None] = mapped_column(DateTime(timezone=True))
    ended_at: Mapped[object | None] = mapped_column(DateTime(timezone=True))
    billable_seconds: Mapped[int] = mapped_column(Integer, default=0)
    free_audio_offered: Mapped[bool] = mapped_column(Boolean, default=False)
    # Phase 4: formerly added at runtime by persistence.ensure_schema().
    started_at: Mapped[object | None] = mapped_column(DateTime(timezone=True))
    warning_2min_sent: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=sa_text("false")
    )
    # Phase 5 (FR-019): the session center owns the conversation. ``channel``
    # is where the parent currently is (text / voice / avatar) and moves on a
    # cross-channel switch; ``last_active_at`` drives the 2-hour idle end
    # (D-06) and ``end_reason`` records WHY a session ended (user_hangup /
    # engine_teardown / idle_timeout). All three are additive: existing rows
    # keep NULL until the session center touches them.
    channel: Mapped[str | None] = mapped_column(String(20))
    last_active_at: Mapped[object | None] = mapped_column(DateTime(timezone=True))
    end_reason: Mapped[str | None] = mapped_column(String(40))


class ChatMessage(Base):
    __tablename__ = "chat_messages"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    school_id: Mapped[str] = mapped_column(String(40), default="sz_pilot")
    session_id: Mapped[str] = mapped_column(String(40), ForeignKey("chat_sessions.id"))
    user_id: Mapped[str] = mapped_column(String(40))
    role: Mapped[str] = mapped_column(String(20))  # parent / minna
    content: Mapped[str] = mapped_column(Text)
    created_at: Mapped[object] = mapped_column(DateTime(timezone=True), server_default=func.now())
    # Phase 5 (FR-022) session-archive fields, written server-side via the
    # internal messages interface. Timing/citation columns stay nullable so
    # legacy rows and channels without the metric keep inserting fine.
    turn_no: Mapped[int | None] = mapped_column(Integer)
    asr_ms: Mapped[int | None] = mapped_column(Integer)
    first_token_ms: Mapped[int | None] = mapped_column(Integer)
    tts_first_chunk_ms: Mapped[int | None] = mapped_column(Integer)
    total_ms: Mapped[int | None] = mapped_column(Integer)
    citations: Mapped[dict | None] = mapped_column(JSONB)
    model_version: Mapped[str | None] = mapped_column(String(80))
    language: Mapped[str | None] = mapped_column(String(20))


class SessionMemory(Base):
    """Durable conversation memory (FR-021 / D-21): the brain's dialogue stage
    and distilled facts survive a process restart. One row per session,
    written through the business API's internal interface only — the table is
    never touched by the engine or other services. ``expires_at`` slides
    forward on every write and the retention purge deletes expired rows."""

    __tablename__ = "session_memory"

    session_id: Mapped[str] = mapped_column(
        String(40), ForeignKey("chat_sessions.id"), primary_key=True
    )
    school_id: Mapped[str] = mapped_column(String(40), default="sz_pilot")
    stage: Mapped[str | None] = mapped_column(String(40))
    facts: Mapped[dict] = mapped_column(JSONB, default=dict)
    summary: Mapped[str] = mapped_column(Text, default="")
    updated_at: Mapped[object] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    expires_at: Mapped[object] = mapped_column(DateTime(timezone=True))


class ActionPlan(Base):
    __tablename__ = "action_plans"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    school_id: Mapped[str] = mapped_column(String(40), default="sz_pilot")
    user_id: Mapped[str] = mapped_column(String(40), ForeignKey("users.id"))
    session_id: Mapped[str | None] = mapped_column(String(40))
    title: Mapped[str] = mapped_column(String(120))
    detail: Mapped[str] = mapped_column(Text, default="")
    opt_in_confirmed: Mapped[bool] = mapped_column(Boolean, default=False)
    status: Mapped[str] = mapped_column(String(20), default="active")
    created_at: Mapped[object] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[object] = mapped_column(DateTime(timezone=True), server_default=func.now())


class SessionReport(Base):
    __tablename__ = "session_reports"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    school_id: Mapped[str] = mapped_column(String(40), default="sz_pilot")
    user_id: Mapped[str] = mapped_column(String(40))
    session_id: Mapped[str | None] = mapped_column(String(40))
    report_status: Mapped[str] = mapped_column(String(20), default="generating")
    content: Mapped[str] = mapped_column(Text, default="")
    style_check_passed: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[object] = mapped_column(DateTime(timezone=True), server_default=func.now())


class MinuteLedger(Base):
    """Append-only billing ledger. UPDATE/DELETE blocked by trigger + app contract."""

    __tablename__ = "minute_ledger"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    school_id: Mapped[str] = mapped_column(String(40), default="sz_pilot")
    user_id: Mapped[str] = mapped_column(String(40), ForeignKey("users.id"))
    delta_seconds: Mapped[int] = mapped_column(Integer)
    balance_after_seconds: Mapped[int] = mapped_column(Integer)
    event_type: Mapped[str] = mapped_column(String(40))
    ref_id: Mapped[str | None] = mapped_column(String(80))
    idempotency_key: Mapped[str] = mapped_column(String(120), unique=True)
    created_at: Mapped[object] = mapped_column(DateTime(timezone=True), server_default=func.now())


class PaymentProof(Base):
    __tablename__ = "payment_proofs"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    school_id: Mapped[str] = mapped_column(String(40), default="sz_pilot")
    user_id: Mapped[str] = mapped_column(String(40))
    plan_code: Mapped[str | None] = mapped_column(String(40))
    proof_type: Mapped[str] = mapped_column(String(30), default="screenshot")
    storage_key: Mapped[str | None] = mapped_column(String(300))
    declared_seconds: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(20), default="pending")  # pending/verified/rejected
    reviewed_by: Mapped[str | None] = mapped_column(String(40))
    created_at: Mapped[object] = mapped_column(DateTime(timezone=True), server_default=func.now())
    reviewed_at: Mapped[object | None] = mapped_column(DateTime(timezone=True))
    # Phase 4: formerly added at runtime by persistence.ensure_schema().
    checksum_sha256: Mapped[str | None] = mapped_column(String(64))
    note_fp: Mapped[str | None] = mapped_column(String(64))


class SafetyAlert(Base):
    __tablename__ = "safety_alerts"
    # F18 (D-F18-4): at most one UNARCHIVED alert per (session, reason code).
    # ``insert_alert`` repeats report the same emergency line as five
    # identical rows without it; the partial predicate keeps only the two
    # unarchived statuses in the constraint (migration 0014, same shape as
    # 0012), so archiving (resolved) releases the slot and a re-trigger after
    # a human closed the incident opens a legitimately new alert. Rows with
    # ``session_id IS NULL`` (manual registrations) never conflict — Postgres
    # treats NULLs as distinct — which is the intended manual-path behaviour.
    __table_args__ = (
        Index(
            "uq_safety_alerts_open_session",
            "session_id",
            "alert_type",
            unique=True,
            postgresql_where=sa_text("status IN ('open', 'acknowledged')"),
        ),
    )

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    school_id: Mapped[str] = mapped_column(String(40), default="sz_pilot")
    user_id: Mapped[str] = mapped_column(String(40))
    session_id: Mapped[str | None] = mapped_column(String(40))
    alert_type: Mapped[str] = mapped_column(String(40))
    status: Mapped[str] = mapped_column(String(20), default="open")  # open/acknowledged/resolved
    delivery_status: Mapped[str] = mapped_column(String(20), default="pending")  # pending/delivered/failed
    notified_channels: Mapped[dict] = mapped_column(JSONB, default=dict)
    created_at: Mapped[object] = mapped_column(DateTime(timezone=True), server_default=func.now())
    acknowledged_at: Mapped[object | None] = mapped_column(DateTime(timezone=True))
    resolved_at: Mapped[object | None] = mapped_column(DateTime(timezone=True))
    # Phase 4: formerly added at runtime by persistence.ensure_schema().
    source: Mapped[str | None] = mapped_column(String(30))
    acknowledged_by: Mapped[str | None] = mapped_column(String(40))
    handled_note: Mapped[str | None] = mapped_column(String(300))
    # WP6.2b (P7/Q-6): triage tier — watch / followup / urgent. Written by
    # ``tier_for`` at insert time; the column default (followup) is only a
    # safety net for inserts that bypass it.
    tier: Mapped[str] = mapped_column(String(20), default="followup")


class AuditLog(Base):
    __tablename__ = "audit_logs"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    school_id: Mapped[str | None] = mapped_column(String(40))
    actor_id: Mapped[str | None] = mapped_column(String(40))
    action: Mapped[str] = mapped_column(String(60))
    target_type: Mapped[str | None] = mapped_column(String(40))
    target_id: Mapped[str | None] = mapped_column(String(40))
    detail: Mapped[dict] = mapped_column(JSONB, default=dict)
    created_at: Mapped[object] = mapped_column(DateTime(timezone=True), server_default=func.now())


class JobQueue(Base):
    """PG-backed async job queue (replaces Redis). Claimed via FOR UPDATE SKIP LOCKED."""

    __tablename__ = "job_queue"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    school_id: Mapped[str | None] = mapped_column(String(40))
    job_type: Mapped[str] = mapped_column(String(60))
    payload: Mapped[dict] = mapped_column(JSONB, default=dict)
    status: Mapped[str] = mapped_column(String(20), default="queued")  # queued/running/done/failed
    run_key: Mapped[str | None] = mapped_column(String(120), unique=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, default=5)
    locked_by: Mapped[str | None] = mapped_column(String(80))
    locked_at: Mapped[object | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[object] = mapped_column(DateTime(timezone=True), server_default=func.now())
    finished_at: Mapped[object | None] = mapped_column(DateTime(timezone=True))


class MemoryCommitJob(Base):
    """OpenViking long-term-memory commit state machine (Spec D-6, Phase 2).

    One row per commit cycle: the worker claims ``pending`` rows, syncs only
    the turns past ``synced_turns`` (watermark), fires the two-phase commit
    and tracks the upstream task id. ``kind`` distinguishes commit jobs from
    ``purge`` jobs — a deferred OpenViking deletion queued when consent was
    withdrawn while upstream was unreachable (Spec N-6: registered and
    queryable, never silent). No transcript or memory text is stored here:
    ids, counts, reason codes and timestamps only.
    """

    __tablename__ = "memory_commit_jobs"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    school_id: Mapped[str] = mapped_column(String(40), default="sz_pilot")
    kind: Mapped[str] = mapped_column(String(20), default="commit")  # commit / purge
    # No FK on session_id on purpose: a kind='purge' job (consent withdrawal)
    # deliberately outlives the locally deleted chat_sessions row so the
    # upstream deletion can still be retried after the local purge.
    session_id: Mapped[str | None] = mapped_column(String(40))
    # Queue-style table (no FKs, like ``job_queue``): a kind='purge' job must
    # outlive both the conversation row and the user row it refers to.
    user_id: Mapped[str] = mapped_column(String(40))
    status: Mapped[str] = mapped_column(String(20), default="pending")
    # pending / accepted / completed / skipped / failed / cancelled
    upstream_task_id: Mapped[str | None] = mapped_column(String(80))
    archive_uri: Mapped[str | None] = mapped_column(String(300))
    synced_turns: Mapped[int] = mapped_column(Integer, default=0)
    total_turns: Mapped[int] = mapped_column(Integer, default=0)
    archive_retry_used: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=sa_text("false")
    )
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    reason_code: Mapped[str | None] = mapped_column(String(60))
    not_before: Mapped[object | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[object] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[object] = mapped_column(DateTime(timezone=True), server_default=func.now())
    finished_at: Mapped[object | None] = mapped_column(DateTime(timezone=True))


class ParentMemorySetting(Base):
    """Per-parent long-term-memory switch (Spec D-9 read side).

    Missing row == memory ON for that parent; an explicit row with
    ``memory_enabled=False`` turns reads and commits off for that user only.
    ``last_commit_at`` backs the retention-expiry sweep, which only runs when
    ``MINNA_MEMORY_RETENTION_DAYS`` is configured (default: disabled).
    """

    __tablename__ = "parent_memory_settings"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    school_id: Mapped[str] = mapped_column(String(40), default="sz_pilot")
    user_id: Mapped[str] = mapped_column(String(40), ForeignKey("users.id"), unique=True)
    memory_enabled: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default=sa_text("true")
    )
    last_commit_at: Mapped[object | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[object] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[object] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ParentMemoryOffPeriod(Base):
    """F11 (D-F11-1): one row per stretch a parent kept long-term memory OFF.

    ``off_at`` opens the stretch when the parent switches off; ``on_at`` closes
    it when they switch back on and stays NULL while the switch is still off.
    The ended-session backfill skips every conversation whose ``ended_at``
    falls inside any ``[off_at, on_at)`` period: a conversation that ended
    while the switch was off was deliberately not committed, not "missed".
    Timestamps and ids only — no conversation or memory content.
    """

    __tablename__ = "parent_memory_off_periods"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    school_id: Mapped[str] = mapped_column(String(40), default="sz_pilot")
    user_id: Mapped[str] = mapped_column(String(40), ForeignKey("users.id"))
    off_at: Mapped[object] = mapped_column(DateTime(timezone=True))
    on_at: Mapped[object | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[object] = mapped_column(DateTime(timezone=True), server_default=func.now())


class SurveyParticipation(Base):
    """WP6.2c (P5/Q-4): parent ↔ survey participation code mapping.

    One row per (parent, kind) — ``pre`` / ``post``. Only the SHA-256 of the
    participation code is stored (Q-4: the mapping is never kept in
    plaintext); the code itself is shown to the parent exactly once at
    generation time and regenerating invalidates the previous code. The
    evaluation-data export never includes these rows.
    """

    __tablename__ = "survey_participations"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    school_id: Mapped[str] = mapped_column(String(40), ForeignKey("schools.id"))
    user_id: Mapped[str] = mapped_column(String(40), ForeignKey("users.id"))
    kind: Mapped[str] = mapped_column(String(10))
    code_hash: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[object] = mapped_column(DateTime(timezone=True), server_default=func.now())
    # 0016 (RF5): last-write stamp, set explicitly by the issue_code UPSERT —
    # the 30s regenerate-cooldown anchor (the cooldown compares it to now).
    updated_at: Mapped[object] = mapped_column(DateTime(timezone=True), server_default=func.now())


# ---------------------------------------------------------------------------
# Performance indexes installed by the initial migration but not previously
# declared on the models. Declaring them keeps ``alembic check`` honest: the
# autogenerate diff must be empty, not "drop every hand-made index".
# ---------------------------------------------------------------------------
Index("ix_chat_sessions_user_mode", ChatSession.user_id, ChatSession.mode)
Index("ix_minute_ledger_user_created", MinuteLedger.user_id, MinuteLedger.created_at)
Index("ix_knowledge_versions_publish_status", KnowledgeVersion.publish_status)
Index("ix_job_queue_claim", JobQueue.status, JobQueue.created_at)
# FR-021/FR-022: the retention purge deletes expired memory and >90-day
# archive rows by these columns on every worker tick.
Index("ix_session_memory_expires", SessionMemory.expires_at)
Index("ix_chat_messages_session_created", ChatMessage.session_id, ChatMessage.created_at)
# Phase 2 (Spec D-6): the worker claims pending commit jobs by status+debounce
# and the retention sweep walks parent_memory_settings by last_commit_at.
Index("ix_memory_commit_jobs_claim", MemoryCommitJob.status, MemoryCommitJob.not_before)
Index("ix_memory_commit_jobs_session", MemoryCommitJob.session_id)
Index("ix_memory_commit_jobs_user", MemoryCommitJob.user_id)
Index("ix_parent_memory_settings_expiry", ParentMemorySetting.last_commit_at)
# F11 (D-F11-1): the ended-session backfill asks, per ended conversation,
# whether its parent has an off period covering that ended_at.
Index("ix_parent_memory_off_periods_user_off", ParentMemoryOffPeriod.user_id, ParentMemoryOffPeriod.off_at)
# WP6.2c: status lookups go by (user, kind); regenerating rewrites that row.
Index("ix_survey_participations_user_kind", SurveyParticipation.user_id, SurveyParticipation.kind)
# F14 D-F14-2 (0013): deletion_block_reason filters deletion_requests by
# user_id on EVERY authenticated request (get_current_actor, the engine-facing
# verify_parent_token and OTP login all call it); the 0012 partial unique index
# only covers the two OPEN statuses, so the purged arm full-scanned. Installed
# by migration 0013 with the same name.
Index("ix_deletion_requests_user", DeletionRequest.user_id)

# WP6.1 (DB-1/P13): every business table carries school_id but none of them
# had an index on it — tenant-scoped listing queries (review queues, school
# summaries, per-school exports) full-scanned. One single-column index per
# table; ``media_catalog_items`` / ``school_invites`` are skipped here because
# their existing composite indexes already lead with school_id. Installed by
# migration 0007 with the same names.
SCHOOL_ID_INDEX_TABLES: tuple[type, ...] = (
    User,
    UserIdentity,
    ConsentRecord,
    DeletionRequest,
    KnowledgeAsset,
    KnowledgeVersion,
    KnowledgeReview,
    ChatSession,
    ChatMessage,
    SessionMemory,
    ActionPlan,
    SessionReport,
    MinuteLedger,
    PaymentProof,
    SafetyAlert,
    AuditLog,
    JobQueue,
    MemoryCommitJob,
    ParentMemorySetting,
    # Added with its table in migration 0011 (not 0007).
    ParentMemoryOffPeriod,
)
for _model in SCHOOL_ID_INDEX_TABLES:
    Index(f"ix_{_model.__tablename__}_school", _model.school_id)
