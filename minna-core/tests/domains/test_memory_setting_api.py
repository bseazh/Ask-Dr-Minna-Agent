"""WP6.1 (P3/G-18 — Spec MEM-1): the parent-facing memory switch over HTTP.

One test per contract:
- GET answers the per-parent flag (missing row = ON, Spec D-9) plus the
  deployment-wide master switch for the UI;
- PUT persists the choice and reads back;
- switching OFF cancels pending memory-commit jobs for that parent
  (``cancel_jobs_for_user`` rides the existing ``set_memory_enabled`` path);
- G-18: with the switch off, the action-plan return greeting (parent-facing
  AND the brain-internal variant) answers ``has_saved_plan=false`` — the plan
  itself is NOT deleted, it just stops being spoken.
"""
from __future__ import annotations

import pytest

from minna.db.models import MemoryCommitJob
from minna.db.session import get_session_factory

from tests.conftest import login_and_consent


def _job_count_for(user_id: str) -> int:
    with get_session_factory()() as db:
        return (
            db.query(MemoryCommitJob)
            .filter(MemoryCommitJob.user_id == user_id, MemoryCommitJob.status == "pending")
            .count()
        )


def test_get_setting_defaults_on_and_reports_deployment_switch(client):
    _, headers = login_and_consent(client, phone="+8613800177001")

    body = client.get("/api/v1/memory/setting", headers=headers).json()
    assert body["memory_enabled"] is True  # missing row means ON (Spec D-9)
    assert isinstance(body["deployment_enabled"], bool)


def test_put_persists_the_choice(client):
    _, headers = login_and_consent(client, phone="+8613800177002")

    off = client.put("/api/v1/memory/setting", json={"memory_enabled": False}, headers=headers)
    assert off.status_code == 200
    assert off.json()["memory_enabled"] is False

    assert client.get("/api/v1/memory/setting", headers=headers).json()["memory_enabled"] is False

    on = client.put("/api/v1/memory/setting", json={"memory_enabled": True}, headers=headers)
    assert on.status_code == 200
    assert client.get("/api/v1/memory/setting", headers=headers).json()["memory_enabled"] is True


@pytest.mark.parametrize(
    "payload",
    [
        {"memory_enabled": "false"},
        {"memory_enabled": "0"},
        {"memory_enabled": 0},
        {"memory_enabled": "off"},
        {"memory_enabled": None},
        {},
    ],
    ids=["str-false", "str-zero", "int-zero", "str-off", "null", "missing"],
)
def test_put_rejects_non_boolean(client, payload):
    """D-F11-5: only a real JSON boolean may flip the memory switch."""
    _, headers = login_and_consent(client, phone="+8613800177706")

    res = client.put("/api/v1/memory/setting", json=payload, headers=headers)

    assert res.status_code == 422, res.text
    # A rejected write leaves the stored choice untouched.
    assert client.get("/api/v1/memory/setting", headers=headers).json()["memory_enabled"] is True


def test_put_off_cancels_pending_memory_jobs(client, monkeypatch):
    uid, headers = login_and_consent(client, phone="+8613800177003")

    # Seed one pending commit job through the real enqueue path.
    from minna.domains.memory_commit import service as mcs

    monkeypatch.setenv("MINNA_LONGTERM_MEMORY_ENABLED", "1")
    job = mcs.enqueue_commit(
        "ses_w16_memset_cancel", reason_code=mcs.REASON_EXPLICIT_FINISH,
        user_id=uid, school_id="sz_pilot",
    )
    assert job is not None and job["status"] == "pending"
    assert _job_count_for(uid) == 1

    res = client.put("/api/v1/memory/setting", json={"memory_enabled": False}, headers=headers)
    assert res.status_code == 200
    assert _job_count_for(uid) == 0


def test_unauthenticated_requests_are_rejected(client):
    assert client.get("/api/v1/memory/setting").status_code in (401, 403)
    assert client.put("/api/v1/memory/setting", json={"memory_enabled": False}).status_code in (401, 403)


# ---------------------------------------------------------------------------
# G-18: the return greeting follows the per-parent switch, not the master one.
# The master switch stays OFF here on purpose (tests never set the env) — this
# is exactly the ruling: with memory disabled deployment-wide the per-parent
# choice is still stored and still gates the greeting endpoint.
# ---------------------------------------------------------------------------

def _save_active_plan(client, headers) -> None:
    res = client.post(
        "/api/v1/plans",
        json={
            "session_id": "ses_w16_memset_plan",
            "title": "起床小游戏",
            "detail": "猜动物叫声",
            "opt_in_confirmed": True,
        },
        headers=headers,
    )
    assert res.status_code == 200 and res.json()["saved"] is True


def test_g18_return_greeting_stops_when_parent_switch_off(client):
    _, headers = login_and_consent(client, phone="+8613800177004")
    _save_active_plan(client, headers)

    # The greeting works before the flip (master OFF must NOT block it — G-18).
    assert client.get("/api/v1/plans/return-greeting", headers=headers).json()["has_saved_plan"] is True

    off = client.put("/api/v1/memory/setting", json={"memory_enabled": False}, headers=headers)
    assert off.status_code == 200

    greeting = client.get("/api/v1/plans/return-greeting", headers=headers).json()
    assert greeting["has_saved_plan"] is False
    assert greeting["greeting_zh"] is None
    # The plan survives — the parent opted out of hearing it, not keeping it.
    assert client.get("/api/v1/plans", headers=headers).json()["plans"] != []


def test_g18_internal_greeting_stops_when_parent_switch_off(client):
    uid, headers = login_and_consent(client, phone="+8613800177005")
    _save_active_plan(client, headers)

    internal_url = f"/api/v1/internal/plans/return-greeting?user_id={uid}"
    assert client.get(internal_url).json()["has_saved_plan"] is True

    off = client.put("/api/v1/memory/setting", json={"memory_enabled": False}, headers=headers)
    assert off.status_code == 200

    assert client.get(internal_url).json() == {
        "has_saved_plan": False, "plan_title": None, "greeting_zh": None,
    }
