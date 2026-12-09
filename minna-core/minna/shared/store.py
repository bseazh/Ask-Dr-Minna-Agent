"""Scratch ledger container retained for the offline ledger audit tool.

Phase 4 / FR-016 removed the in-memory store backend: every domain reads and
writes PostgreSQL, so nothing here is a persistence backend any more.

What is left is deliberately tiny and has exactly one consumer: the offline
``reconcile_ledger`` script builds a synthetic ledger in ``default_store`` when
it is run with ``--backend memory`` to audit ledger arithmetic without touching
a database. ``get_store``/``StateStore`` also survive as the dependency seam the
routers already thread through; they no longer carry data.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from threading import RLock
from typing import Any
from uuid import uuid4


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid4().hex[:12]}"


@dataclass
class StateStore:
    """Resettable scratch ledger (audit tool only — never a persistence backend)."""

    lock: RLock = field(default_factory=RLock, repr=False, compare=False)
    users: dict[str, dict[str, Any]] = field(default_factory=dict)
    tokens: dict[str, str] = field(default_factory=dict)
    action_plans: dict[str, dict[str, Any]] = field(default_factory=dict)
    minute_ledger: list[dict[str, Any]] = field(default_factory=list)
    ledger_idempotency: set[str] = field(default_factory=set)

    def reset(self) -> None:
        self.users.clear()
        self.tokens.clear()
        self.action_plans.clear()
        self.minute_ledger.clear()
        self.ledger_idempotency.clear()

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
        """Append-only idempotent scratch write used by the audit tool's tests."""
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


default_store = StateStore()
