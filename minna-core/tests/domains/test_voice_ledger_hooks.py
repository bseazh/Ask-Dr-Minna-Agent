"""Phase 6 (FR-027 / FR-028): the voice-agent's internal ledger surface.

The browser no longer reports duration — the voice-agent does, on its own
billing clock (mirroring the engine's ``minna_core_hooks.go``). These tests
pin the internal surface the voice-agent calls:

- internal tick evaluates the 2-minute reminder with the SAME decision block
  as the parent-facing tick, latching ``warning_2min_sent`` exactly once
  (FR-028: 只提醒一次);
- the reminder / degrade verdict is L3-only: a free-voice conversation never
  gets a reminder and never degrades, whatever the elapsed report says;
- the surface stays closed without the internal token (Spec 05 redline).
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from minna.api.app import create_app
from minna.shared.contracts import TWO_MINUTE_REMINDER_COPY

from tests.conftest import login_and_consent


@pytest.fixture()
def client() -> TestClient:
    return TestClient(create_app())


@pytest.fixture()
def internal_headers(monkeypatch) -> dict[str, str]:
    monkeypatch.setenv("MINNA_CORE_INTERNAL_TOKEN", "test-internal-token")
    return {"X-Internal-Token": "test-internal-token"}


def _admit(client: TestClient, headers: dict, mode: str) -> str:
    res = client.post("/api/v1/sessions/admit", json={"mode": mode}, headers=headers)
    assert res.status_code == 200, res.text
    return res.json()["session_id"]


def _tick(client: TestClient, internal_headers: dict, sid: str, user_id: str, elapsed: int) -> dict:
    res = client.post(
        f"/api/v1/internal/sessions/{sid}/tick",
        json={"session_id": sid, "user_id": user_id, "elapsed_seconds": elapsed},
        headers=internal_headers,
    )
    assert res.status_code == 200, res.text
    return res.json()


class TestInternalUsageTick:
    def test_avatar_reminder_fires_once_then_latches(self, client, internal_headers):
        """Same verdict as the parent tick, same single-shot latch."""
        user_id, headers = login_and_consent(client)
        sid = _admit(client, headers, "avatar_video")
        assert (
            client.post(
                f"/api/v1/internal/sessions/{sid}/first-utterance",
                json={"session_id": sid, "user_id": user_id},
                headers=internal_headers,
            ).status_code
            == 200
        )

        early = _tick(client, internal_headers, sid, user_id, 1000)
        assert early["projected_remaining_seconds"] == 200
        assert early["two_minute_reminder"] is None

        warned = _tick(client, internal_headers, sid, user_id, 1100)
        assert warned["projected_remaining_seconds"] == 100
        assert warned["two_minute_reminder"] == TWO_MINUTE_REMINDER_COPY

        from db_helpers import db_scalar

        assert db_scalar(
            "SELECT warning_2min_sent FROM chat_sessions WHERE id = :sid", {"sid": sid}
        ) is True

        again = _tick(client, internal_headers, sid, user_id, 1150)
        assert again["two_minute_reminder"] is None

    def test_free_voice_never_gets_a_reminder_or_degrades(self, client, internal_headers):
        """The reminder/degrade verdict is L3-only (FR-028 bullet 2). A free
        voice conversation stays free whatever the elapsed report claims."""
        user_id, headers = login_and_consent(client)
        sid = _admit(client, headers, "audio_only")
        assert (
            client.post(
                f"/api/v1/internal/sessions/{sid}/first-utterance",
                json={"session_id": sid, "user_id": user_id},
                headers=internal_headers,
            ).status_code
            == 200
        )
        res = _tick(client, internal_headers, sid, user_id, 1200)
        assert res["two_minute_reminder"] is None
        assert res["degrade_to_audio"] is False
        assert res["status"] == "active"

    def test_rejects_a_foreign_owner(self, client, internal_headers):
        """_load_internal_session: the row owner must match the reporter."""
        _, headers_a = login_and_consent(client, phone="+8613700001001")
        user_b, headers_b = login_and_consent(client, phone="+8613700001002")
        sid_b = _admit(client, headers_b, "audio_only")
        user_a = _resolve_other_user(client, headers_a)
        res = client.post(
            f"/api/v1/internal/sessions/{sid_b}/tick",
            json={"session_id": sid_b, "user_id": user_a, "elapsed_seconds": 10},
            headers=internal_headers,
        )
        assert res.status_code == 404
        assert user_a != user_b

    def test_closed_without_internal_token(self, client, monkeypatch):
        """Unset MINNA_CORE_INTERNAL_TOKEN keeps the surface closed (503)."""
        monkeypatch.delenv("MINNA_CORE_INTERNAL_TOKEN", raising=False)
        user_id, headers = login_and_consent(client)
        sid = _admit(client, headers, "audio_only")
        res = client.post(
            f"/api/v1/internal/sessions/{sid}/tick",
            json={"session_id": sid, "user_id": user_id, "elapsed_seconds": 1},
        )
        assert res.status_code == 503


def _resolve_other_user(client: TestClient, headers: dict) -> str:
    """A second parent's id, read from the masked /auth/me profile."""
    res = client.get("/api/v1/auth/me", headers=headers)
    assert res.status_code == 200, res.text
    return res.json()["user_id"]
