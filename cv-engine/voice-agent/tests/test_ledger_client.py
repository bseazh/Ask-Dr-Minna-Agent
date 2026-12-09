"""Phase 6 (FR-027 / FR-028) unit tests: the voice-agent's ledger reporter.

Mirrors the engine's ``minna_core_hooks.go`` semantics — the same billing
clock (first utterance starts it, pauses are excluded, ceil to the started
second), the same token gate (no ``MINNA_CORE_INTERNAL_TOKEN`` = zero HTTP
calls), and the same idempotency latches. HTTP behaviour runs against an
``httpx.MockTransport`` recorder so no real minna-core is needed.
"""
from __future__ import annotations

import sys
from pathlib import Path

import httpx2 as httpx
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import ledger_client
from ledger_client import (
    ConversationLedger,
    ConversationOwner,
    LedgerClock,
    ReminderSpeaker,
    fetch_conversation_owner,
)

OWNER = ConversationOwner(user_id="user-1", school_id="sz_pilot", mode="audio_only")


class _Recorder:
    """Record every request; answer with canned JSON per path."""

    def __init__(self, responses: dict[str, dict] | None = None, status: int = 200):
        self.requests: list[httpx.Request] = []
        self.responses = responses or {}
        self.status = status

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        path = request.url.path
        payload = self.responses.get(path, {})
        return httpx.Response(self.status, json=payload)

    def bodies(self, path_suffix: str) -> list[dict]:
        return [
            __import__("json").loads(r.content)
            for r in self.requests
            if r.url.path.endswith(path_suffix)
        ]


@pytest.fixture()
def recorder(monkeypatch):
    def _install(responses: dict[str, dict] | None = None, status: int = 200) -> _Recorder:
        rec = _Recorder(responses, status)
        real_client = httpx.AsyncClient

        def factory(*args, **kwargs):
            kwargs.setdefault("transport", httpx.MockTransport(rec))
            return real_client(*args, **kwargs)

        monkeypatch.setattr(ledger_client.httpx, "AsyncClient", factory)
        monkeypatch.setenv("MINNA_CORE_INTERNAL_TOKEN", "test-token")
        return rec

    return _install


@pytest.fixture()
def no_token(monkeypatch):
    monkeypatch.delenv("MINNA_CORE_INTERNAL_TOKEN", raising=False)


# ---------------------------------------------------------------------------
# LedgerClock — mirrors the Go engine's billableSeconds
# ---------------------------------------------------------------------------


class TestLedgerClock:
    def test_zero_before_first_utterance(self):
        clock = LedgerClock()
        assert clock.billable_seconds(now=1000.0) == 0

    def test_first_utterance_starts_the_clock_and_ceils(self):
        clock = LedgerClock()
        assert clock.mark_first_utterance(now=1000.0) is True
        # 60.4s elapsed -> the started second counts (round up), like the engine.
        assert clock.billable_seconds(now=1060.4) == 61
        assert clock.mark_first_utterance(now=1001.0) is False

    def test_pause_excludes_the_interval(self):
        clock = LedgerClock()
        clock.mark_first_utterance(now=0.0)
        assert clock.pause(now=100.0) is True
        assert clock.billable_seconds(now=200.0) == 100  # frozen while paused
        assert clock.resume(now=150.0) is True
        assert clock.billable_seconds(now=200.0) == 150  # 200 - 50 paused

    def test_resume_without_pause_is_a_no_op(self):
        clock = LedgerClock()
        clock.mark_first_utterance(now=0.0)
        assert clock.resume(now=10.0) is True
        assert clock.billable_seconds(now=100.0) == 100

    def test_never_negative(self):
        clock = LedgerClock()
        clock.mark_first_utterance(now=100.0)
        clock.pause(now=200.0)
        assert clock.billable_seconds(now=10.0) == 0


# ---------------------------------------------------------------------------
# ConversationLedger — token gate, latches, payloads
# ---------------------------------------------------------------------------


class TestConversationLedgerTokenGate:
    async def test_silent_without_internal_token(self, no_token):
        """Without the token the reporter is fully inert: no clock, no HTTP,
        nothing reported — the pre-Phase-6 behaviour exactly (engine redline)."""
        ledger = ConversationLedger("ses-x", OWNER)
        assert ledger.enabled() is False
        assert await ledger.first_utterance() is False
        await ledger.pause()
        await ledger.resume()
        outcome = await ledger.tick()
        assert outcome.two_minute_reminder is None
        assert await ledger.finish("user_hangup") is False


class TestConversationLedgerHttp:
    async def test_first_utterance_posts_once_and_starts_tick(self, recorder):
        rec = recorder()
        ledger = ConversationLedger("ses-x", OWNER)
        assert await ledger.first_utterance() is True
        assert await ledger.first_utterance() is False
        bodies = rec.bodies("first-utterance")
        assert len(bodies) == 1
        assert bodies[0] == {"session_id": "ses-x", "user_id": "user-1"}

    async def test_pause_and_resume_post_their_events(self, recorder):
        rec = recorder()
        ledger = ConversationLedger("ses-x", OWNER)
        await ledger.pause()
        await ledger.resume()
        assert len(rec.bodies("pause")) == 1
        assert len(rec.bodies("resume")) == 1

    async def test_tick_returns_the_server_verdict(self, recorder):
        recorder(
            {
                "/api/v1/internal/sessions/ses-x/tick": {
                    "projected_remaining_seconds": 100,
                    "two_minute_reminder": "还剩两分钟",
                    "degrade_to_audio": False,
                    "audio_continue_copy": None,
                    "status": "active",
                }
            }
        )
        ledger = ConversationLedger("ses-x", OWNER)
        ledger.clock.mark_first_utterance(now=0.0)
        outcome = await ledger.tick()
        assert outcome.two_minute_reminder == "还剩两分钟"
        assert outcome.degrade_to_audio is False

    async def test_finish_settles_billable_seconds_once(self, recorder):
        rec = recorder()
        now = [100.0]
        ledger = ConversationLedger("ses-x", OWNER, now_fn=lambda: now[0])
        ledger.clock.mark_first_utterance(now=100.0)
        now[0] = 100.0  # immediate finish
        assert await ledger.finish("user_hangup") is True
        assert await ledger.finish("user_hangup") is False
        bodies = rec.bodies("finish")
        assert len(bodies) == 1
        assert bodies[0]["billable_seconds"] == 0  # immediate finish after start
        assert bodies[0]["end_reason"] == "user_hangup"

    async def test_finish_with_real_elapsed_carries_the_clock(self, recorder):
        rec = recorder()
        now = [100.0]
        ledger = ConversationLedger("ses-x", OWNER, now_fn=lambda: now[0])
        ledger.clock.mark_first_utterance(now=100.0)
        ledger.clock.pause(now=110.0)
        now[0] = 160.0
        ledger.clock.resume(now=160.0)
        now[0] = 200.0
        assert await ledger.finish("engine_teardown") is True
        assert rec.bodies("finish")[0]["billable_seconds"] == 50  # 100s wall - 50s paused


# ---------------------------------------------------------------------------
# fetch_conversation_owner — the trusted identity (FR-020 / D-05)
# ---------------------------------------------------------------------------


class TestFetchConversationOwner:
    async def test_parses_the_owner_payload(self, recorder):
        recorder(
            {
                "/api/v1/internal/sessions/ses-x/owner": {
                    "session_id": "ses-x",
                    "user_id": "user-9",
                    "school_id": "sz_pilot",
                    "mode": "audio_only",
                    "channel": "voice",
                    "status": "ready",
                }
            }
        )
        owner = await fetch_conversation_owner("ses-x")
        assert owner is not None
        assert owner.user_id == "user-9"
        assert owner.school_id == "sz_pilot"
        assert owner.channel == "voice"

    async def test_none_without_token(self, no_token):
        assert await fetch_conversation_owner("ses-x") is None

    async def test_none_on_http_error(self, recorder):
        recorder(status=404)
        assert await fetch_conversation_owner("ses-x") is None

    async def test_none_when_user_id_missing(self, recorder):
        recorder({"/api/v1/internal/sessions/ses-x/owner": {"session_id": "ses-x"}})
        assert await fetch_conversation_owner("ses-x") is None


# ---------------------------------------------------------------------------
# ReminderSpeaker — FR-028: 只提醒一次
# ---------------------------------------------------------------------------


class TestReminderSpeaker:
    def test_speaks_exactly_once(self):
        speaker = ReminderSpeaker()
        outcome = ledger_client._TickOutcome(two_minute_reminder="还剩两分钟")
        assert speaker.observe(outcome) == "还剩两分钟"
        assert speaker.observe(outcome) is None
        assert speaker.observe(ledger_client._TickOutcome(two_minute_reminder="还剩两分钟")) is None

    def test_silent_until_the_server_says_so(self):
        speaker = ReminderSpeaker()
        assert speaker.observe(ledger_client._TickOutcome()) is None
        assert speaker.spoken is False
