"""In-memory state store mirroring the 16-table PostgreSQL skeleton.

Each domain operates on this store through clean methods so domain tests run
independently without an external DB, and PostgreSQL repositories can drop in
without changing router or service contracts.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from threading import RLock
from typing import Any
from uuid import uuid4

from minna.shared.contracts import MONTHLY_DEFAULT_SECONDS, SessionStatus


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid4().hex[:12]}"


@dataclass
class StateStore:
    """Resettable domain store with school_id reserved on every business entity.

    ``lock`` guards the multi-step in-memory mutations whose check-then-act
    window must never race (M9 avatar cap, ledger idempotency, proof claim).
    Postgres mode enforces the same invariants with row locks / unique keys;
    this lock only serialises the in-process backend.
    """

    lock: RLock = field(default_factory=RLock, repr=False, compare=False)
    max_concurrent_avatar: int = 2
    users: dict[str, dict[str, Any]] = field(default_factory=dict)
    phone_index: dict[str, str] = field(default_factory=dict)
    identity_index: dict[tuple[str, str], str] = field(default_factory=dict)
    consent_records: list[dict[str, Any]] = field(default_factory=list)
    deletion_requests: list[dict[str, Any]] = field(default_factory=list)
    tokens: dict[str, str] = field(default_factory=dict)
    # Scratch space for cross-cutting registries (e.g. JWT jti index in memory mode).
    extra: dict[str, Any] = field(default_factory=dict)

    catalog_items: list[dict[str, Any]] = field(default_factory=list)

    knowledge_assets: dict[str, dict[str, Any]] = field(default_factory=dict)
    knowledge_versions: dict[str, dict[str, Any]] = field(default_factory=dict)
    knowledge_reviews: list[dict[str, Any]] = field(default_factory=list)

    sessions: dict[str, dict[str, Any]] = field(default_factory=dict)
    session_queue: list[str] = field(default_factory=list)
    chat_messages: list[dict[str, Any]] = field(default_factory=list)
    minute_ledger: list[dict[str, Any]] = field(default_factory=list)
    ledger_idempotency: set[str] = field(default_factory=set)

    action_plans: dict[str, dict[str, Any]] = field(default_factory=dict)
    session_reports: dict[str, dict[str, Any]] = field(default_factory=dict)

    payment_proofs: dict[str, dict[str, Any]] = field(default_factory=dict)
    safety_alerts: dict[str, dict[str, Any]] = field(default_factory=dict)
    audit_logs: list[dict[str, Any]] = field(default_factory=list)

    def __post_init__(self) -> None:
        if not self.catalog_items:
            self._seed_catalog()

    def reset(self) -> None:
        self.users.clear()
        self.phone_index.clear()
        self.identity_index.clear()
        self.consent_records.clear()
        self.deletion_requests.clear()
        self.tokens.clear()
        self.extra.clear()
        self.catalog_items.clear()
        self.knowledge_assets.clear()
        self.knowledge_versions.clear()
        self.knowledge_reviews.clear()
        self.sessions.clear()
        self.session_queue.clear()
        self.chat_messages.clear()
        self.minute_ledger.clear()
        self.ledger_idempotency.clear()
        self.action_plans.clear()
        self.session_reports.clear()
        self.payment_proofs.clear()
        self.safety_alerts.clear()
        self.audit_logs.clear()
        self._seed_catalog()

    def _seed_catalog(self) -> None:
        """Seed prototype v1.13 sample video/audio/toolbox catalog items."""
        self.catalog_items = [
            {
                "id": "vid_01",
                "section": "video_library",
                "category_code": "emotion_behavior",
                "category_label_zh": "情绪与行为",
                "title_zh": "孩子发脾气时，我可以怎样陪他？",
                "title_en": "How to stay with my child during a tantrum?",
                "duration_sec": 200,
                "cos_key": "catalog/videos/emotion_01.mp4",
                "printable_cos_key": None,
                "is_published": True,
            },
            {
                "id": "aud_01",
                "section": "audio_calm",
                "category_code": "tired_parent",
                "category_label_zh": "给疲惫的你",
                "title_zh": "当你觉得自己快撑不下去时",
                "title_en": "When you feel you can barely hold on",
                "duration_sec": 245,
                "cos_key": "catalog/audio/calm_01.mp3",
                "printable_cos_key": None,
                "is_published": True,
            },
            {
                "id": "tool_01",
                "section": "toolbox",
                "category_code": "morning_routine",
                "category_label_zh": "工具箱",
                "title_zh": "视觉时间表",
                "title_en": "Visual Schedule",
                "duration_sec": 150,
                "cos_key": "catalog/tools/visual_schedule_demo.mp4",
                "printable_cos_key": "catalog/tools/visual_schedule_printable.pdf",
                "is_published": True,
            },
        ]

    def get_balance_seconds(self, user_id: str) -> int:
        with self.lock:
            entries = [e for e in self.minute_ledger if e["user_id"] == user_id]
            if not entries:
                return 0
            return entries[-1]["balance_after_seconds"]

    def append_ledger(
        self,
        *,
        user_id: str,
        school_id: str,
        delta_seconds: int,
        event_type: str,
        ref_id: str,
        idempotency_key: str,
    ) -> dict[str, Any]:
        """Append-only idempotent ledger write; never updates or deletes rows.

        The whole duplicate-key check -> balance read -> append runs under
        ``self.lock`` so concurrent finish callbacks / proof verifications
        (Wave 5 M2 20-way stress) deduct or credit exactly once.
        """
        with self.lock:
            if idempotency_key in self.ledger_idempotency:
                for row in self.minute_ledger:
                    if row["idempotency_key"] == idempotency_key:
                        return row
            current = self.get_balance_seconds(user_id)
            new_balance = max(0, current + delta_seconds)
            row = {
                "id": new_id("ldg"),
                "user_id": user_id,
                "school_id": school_id,
                "delta_seconds": delta_seconds,
                "balance_after_seconds": new_balance,
                "event_type": event_type,
                "ref_id": ref_id,
                "idempotency_key": idempotency_key,
                "created_at": utc_now_iso(),
            }
            self.minute_ledger.append(row)
            self.ledger_idempotency.add(idempotency_key)
            return row

    def admit_or_queue_avatar_session(
        self,
        *,
        user_id: str,
        school_id: str,
        mode: str,
        language: str,
        cap: int,
        session_id: str | None = None,
    ) -> dict[str, Any]:
        """One atomic L3 admission decision: duplicate / queued / ready + insert.

        The duplicate check, cap comparison, queue append and READY session
        insert share a single critical section, so any number of concurrent
        admits can never oversubscribe ``cap`` (M9 redline, Wave 5 M2 stress).
        ``session_id`` lets the engine-hook endpoint keep its own row id.
        """
        with self.lock:
            active = self.active_avatar_sessions()
            if any(s["user_id"] == user_id for s in active):
                return {"decision": "duplicate"}
            if len(active) >= cap:
                if user_id not in self.session_queue:
                    self.session_queue.append(user_id)
                return {
                    "decision": "queued",
                    "session_id": session_id,
                    "queue_position": self.session_queue.index(user_id) + 1,
                }
            if user_id in self.session_queue:
                # A freed slot serves this parent first; drop the stale queue
                # slot so later positions never count them twice.
                self.session_queue.remove(user_id)
            sid = session_id or new_id("ses")
            session = {
                "id": sid,
                "user_id": user_id,
                "school_id": school_id,
                "mode": mode,
                "language": language,
                "status": SessionStatus.READY.value,
                "timer_running": False,
                "first_utterance_at": None,
                "billable_seconds": 0,
                "warning_2min_sent": False,
                "created_at": utc_now_iso(),
                "ended_at": None,
            }
            self.sessions[sid] = session
            return {"decision": "ready", "session_id": sid, "session": session}

    def grant_initial_minutes(self, user_id: str, school_id: str) -> dict[str, Any]:
        return self.append_ledger(
            user_id=user_id,
            school_id=school_id,
            delta_seconds=MONTHLY_DEFAULT_SECONDS,
            event_type="monthly_grant",
            ref_id="initial_grant",
            idempotency_key=f"grant:{user_id}:initial",
        )

    def published_ov_uris(self) -> set[str]:
        """Return the whitelist of OpenViking URIs allowed for brain retrieval."""
        return {
            v["ov_resource_uri"]
            for v in self.knowledge_versions.values()
            if v["publish_status"] == "published" and v.get("ov_resource_uri")
        }

    def active_avatar_sessions(self) -> list[dict[str, Any]]:
        return [
            s
            for s in self.sessions.values()
            if s["mode"] == "avatar_video"
            and s["status"] in ("ready", "active", "paused")
        ]


default_store = StateStore()
