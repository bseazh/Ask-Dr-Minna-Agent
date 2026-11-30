"""Brain high-risk interception -> M14 safety alert bridge.

Brain (minna/brain/app.py) stays dependency-free: when its emergency regex
fires it calls `raise_alert_from_high_risk` from this Track-F-owned module to
persist an `open` alert with `delivery_confirmed=False`. Raw utterance text is
NEVER stored - only a short non-reversible hash (privacy redline, Spec 01).
"""
from __future__ import annotations

import re
from typing import Any

from minna.shared.contracts import AlertStatus, hash_text
from minna.shared.store import StateStore, new_id, utc_now_iso

# Kept in sync with the brain's own emergency interception pattern.
HIGH_RISK_PATTERN = re.compile(r"自杀|自傷|自伤|杀死|正在受虐|想死|suicide|kill myself", re.I)


def is_high_risk(text: str) -> bool:
    """Return True when the utterance matches the emergency interception list."""
    return bool(text and HIGH_RISK_PATTERN.search(text))


def create_alert(
    store: StateStore,
    *,
    user_id: str,
    school_id: str,
    session_id: str | None,
    trigger_category: str,
    source: str,
    message_hash: str | None = None,
) -> dict[str, Any]:
    """Persist one open alert; delivery_confirmed stays False until ops claims it."""
    aid = new_id("alt")
    alert = {
        "id": aid,
        "session_id": session_id,
        "user_id": user_id,
        "school_id": school_id,
        "severity": "critical",
        "trigger_category": trigger_category,
        "source": source,
        "message_hash": message_hash,
        "status": AlertStatus.OPEN.value,
        "delivery_confirmed": False,
        "handled_by": None,
        "handled_note": "",
        "created_at": utc_now_iso(),
    }
    store.safety_alerts[aid] = alert
    append_audit_log(
        store,
        actor_id="system:brain_bridge" if source != "parent_manual" else user_id,
        school_id=school_id,
        action="safety_alert_created",
        target=aid,
        detail={"source": source, "trigger_category": trigger_category},
    )
    return alert


def raise_alert_from_high_risk(
    store: StateStore,
    *,
    user_id: str,
    school_id: str,
    session_id: str | None = None,
    utterance: str = "",
    source: str = "brain_intercept",
) -> dict[str, Any] | None:
    """Entry point for the brain: create an alert only when the text is high-risk."""
    if not is_high_risk(utterance):
        return None
    return create_alert(
        store,
        user_id=user_id,
        school_id=school_id,
        session_id=session_id,
        trigger_category="self_harm_or_abuse",
        source=source,
        message_hash=hash_text(utterance) if utterance else None,
    )


def append_audit_log(
    store: StateStore,
    *,
    actor_id: str,
    school_id: str,
    action: str,
    target: str,
    detail: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Append one audit row; detail must already be PII-free (hashes/codes only)."""
    entry = {
        "id": new_id("aud"),
        "actor_id": actor_id,
        "school_id": school_id,
        "action": action,
        "target": target,
        "detail": detail or {},
        "created_at": utc_now_iso(),
    }
    store.audit_logs.append(entry)
    return entry
