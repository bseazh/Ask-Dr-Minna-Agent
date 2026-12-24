"""F18 D-F18-4: one open alert per (session, reason code).

Five 「想死」 triggers in one session used to open five identical
``safety_alerts`` rows — ``insert_alert`` is a plain INSERT and the table
carried no unique constraint (audit D-F18-4) — burying the on-call desk in
noise exactly when focus matters. Migration ``0014_alert_dedup`` adds the
partial unique index ``uq_safety_alerts_open_session``:

- dedup key is ``(session_id, alert_type)`` — ``alert_type`` is the column
  the internal-report endpoint stores ``reason_code`` in;
- the predicate restricts it to the UNARCHIVED statuses
  (``open`` / ``acknowledged``): archiving (``resolved``) releases the slot,
  so a re-trigger after a human closed the incident is a legitimately new
  alert (pinned below);
- rows with ``session_id IS NULL`` (manual registrations without a session)
  never conflict (Postgres treats NULLs as distinct) — the manual path keeps
  one alert per trigger, on purpose;
- a deduplicated insert returns the EXISTING open row (its id/status ride
  back to the brain instead of a phantom new id).

Privacy redline: these tests use ids and codes only, never utterance text.
"""
from __future__ import annotations

from tests.db_helpers import db_rows

from minna.domains.safety_admin import persistence
from minna.shared.store import new_id

INTERNAL_HEADERS = {"X-Internal-Token": "core-internal-token"}


def _insert(
    user_id: str = "usr_dedup",
    session_id: str | None = "ses_dedup",
    school_id: str = "sz_pilot",
    reason: str = "self_harm_or_abuse",
    source: str = "brain_internal",
) -> dict:
    return persistence.insert_alert(
        alert_id=new_id("alt"),
        school_id=school_id,
        user_id=user_id,
        session_id=session_id,
        alert_type=reason,
        source=source,
    )


def _report(client, session_id="ses_dedup", user_id="usr_dedup") -> dict:
    res = client.post(
        "/api/v1/admin/alerts/internal-report",
        json={
            "user_id": user_id,
            "session_id": session_id,
            "school_id": "sz_pilot",
            "reason_code": "self_harm_or_abuse",
        },
        headers=INTERNAL_HEADERS,
    )
    assert res.status_code == 200, res.text
    return res.json()


def test_repeated_emergency_in_session_dedups_alert():
    """Five same-session triggers -> exactly ONE safety_alerts row; every
    repeat answers with the first row's id (what the brain would see)."""
    first = _insert()
    assert first["id"], "the first trigger opens an alert"
    assert first["status"] == "open"
    for _ in range(4):
        again = _insert()
        assert again["id"] == first["id"], "repeats must return the open row"
    rows = db_rows("safety_alerts", order_by="created_at, id")
    assert len(rows) == 1, f"5 triggers must land as 1 row, got {len(rows)}"
    assert rows[0]["id"] == first["id"]


def test_archived_alert_allows_new_trigger_in_same_session():
    """Archive (resolved) releases the dedup slot: the same session triggering
    again after a human closed the incident is a NEW alert (2 rows)."""
    first = _insert()
    persistence.update_alert(
        alert_id=first["id"],
        status="resolved",
        handled_by="ops-1",
        handled_note="closed by on-call",
    )
    second = _insert()
    assert second["id"] != first["id"], "post-archive re-trigger is a new alert"
    rows = db_rows("safety_alerts", order_by="created_at, id")
    assert len(rows) == 2, f"archive must release the slot, got {len(rows)} rows"
    assert rows[0]["id"] == first["id"] and rows[0]["status"] == "resolved"
    assert rows[1]["id"] == second["id"] and rows[1]["status"] == "open"


def test_acknowledged_alert_still_suppresses_repeats():
    """claimed-but-unarchived (acknowledged) is still open for dedup: an
    on-call who claimed the alert must not see a second row for repeats."""
    first = _insert()
    persistence.update_alert(
        alert_id=first["id"],
        status="acknowledged",
        handled_by="ops-1",
        handled_note="claimed",
    )
    again = _insert()
    assert again["id"] == first["id"]
    assert len(db_rows("safety_alerts")) == 1


def test_other_sessions_still_get_their_own_alert():
    """Dedup is per (session, reason): a second session in the same school is
    never suppressed by the first session's open alert."""
    a = _insert(session_id="ses_aaa")
    b = _insert(session_id="ses_bbb")
    assert a["id"] != b["id"]
    assert len(db_rows("safety_alerts")) == 2


def test_same_session_different_reason_code_still_creates():
    """Dedup is per (session, reason): a different reason code in the same
    session is a distinct incident."""
    a = _insert(reason="self_harm_or_abuse")
    b = _insert(reason="child_at_risk")
    assert a["id"] != b["id"]
    assert len(db_rows("safety_alerts")) == 2


def test_manual_alert_without_session_is_never_deduped():
    """``session_id IS NULL`` (manual trigger without a session) never
    collides under the partial index — one row per manual registration."""
    a = _insert(session_id=None, source="parent_trigger")
    b = _insert(session_id=None, source="parent_trigger")
    assert a["id"] != b["id"]
    assert len(db_rows("safety_alerts")) == 2


def test_internal_report_endpoint_returns_existing_alert_id(client, monkeypatch):
    """Wiring: repeated brain reports through the token-gated endpoint keep
    answering with the SAME alert_id/status instead of minting new rows."""
    monkeypatch.setenv("MINNA_CORE_INTERNAL_TOKEN", "core-internal-token")
    seen_ids = {_report(client)["alert_id"] for _ in range(3)}
    assert len(seen_ids) == 1
    rows = db_rows("safety_alerts")
    assert len(rows) == 1
    assert rows[0]["source"] == "brain_internal"
    assert rows[0]["delivery_status"] == "pending", "dedup must not confirm delivery"
