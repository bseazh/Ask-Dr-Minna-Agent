"""Voice-agent ledger reporter (Phase 6 / FR-027, free-voice slice first).

Mirrors the Go engine's ``minna_core_hooks.go`` lifecycle onto the business
API so the minute-ledger row stays complete even when the browser page dies
mid-call:

    first-utterance (clock starts) -> tick (2-minute reminder / degrade) -> finish

Trust model (same as Phase 5 / FR-020): client metadata is only a HINT. The
trusted conversation id + parent identity come from the session center's
owner lookup (``GET /api/v1/internal/sessions/{id}/owner``); lifecycle events
are reported ONLY for conversations whose owner resolves server-side.

Redline (mirrors the engine hooks): without ``MINNA_CORE_INTERNAL_TOKEN`` the
whole surface is globally disabled and makes ZERO HTTP calls, so local and
test deployments keep behaving exactly as before. Every call is fire-and-
forget with a short timeout: a ledger failure never breaks the conversation,
and logs carry event names and session ids only — never user content.

Billing clock (mirrors ``minnaCoreHookState``): first utterance starts the
clock, pause/resume accumulate excluded intervals, ``billable_seconds`` is
``ceil(elapsed - paused)`` floored at zero ("a started second counts").
"""
from __future__ import annotations

import logging
import os
import time
from dataclasses import dataclass, field

import httpx2 as httpx

logger = logging.getLogger("minna-voice-agent")

LEDGER_TIMEOUT_S = 3.0
DEFAULT_CORE_BASE_URL = "http://127.0.0.1:18110"

END_REASON_USER_HANGUP = "user_hangup"
END_REASON_ENGINE_TEARDOWN = "engine_teardown"
END_REASON_IDLE_TIMEOUT = "idle_timeout"


def core_base_url() -> str:
    base = os.getenv("MINNA_CORE_API_BASE", DEFAULT_CORE_BASE_URL)
    return base.rstrip("/")


def internal_token() -> str:
    return os.getenv("MINNA_CORE_INTERNAL_TOKEN", "").strip()


@dataclass(frozen=True)
class ConversationOwner:
    """The trusted identity bound to a conversation id (FR-020 / D-05)."""

    user_id: str
    school_id: str
    mode: str = ""
    channel: str = ""
    status: str = ""


async def fetch_conversation_owner(
    session_id: str, client: httpx.AsyncClient | None = None
) -> ConversationOwner | None:
    """Resolve the parent identity a conversation id belongs to.

    Returns None when the internal token is unset, the conversation does not
    exist, or the lookup fails for any reason — callers then skip the whole
    ledger surface (degraded continuity, never a forged identity).
    """
    token = internal_token()
    if not token or not session_id:
        return None
    url = f"{core_base_url()}/api/v1/internal/sessions/{session_id}/owner"
    try:
        if client is not None:
            r = await client.get(url, headers={"X-Internal-Token": token})
        else:
            async with httpx.AsyncClient(timeout=LEDGER_TIMEOUT_S, trust_env=False) as owned:
                r = await owned.get(url, headers={"X-Internal-Token": token})
        r.raise_for_status()
        payload = r.json()
    except Exception:
        return None
    user_id = str(payload.get("user_id") or "").strip()
    if not user_id:
        return None
    return ConversationOwner(
        user_id=user_id,
        school_id=str(payload.get("school_id") or "").strip(),
        mode=str(payload.get("mode") or "").strip(),
        channel=str(payload.get("channel") or "").strip(),
        status=str(payload.get("status") or "").strip(),
    )


class LedgerClock:
    """The voice-agent's billing clock — pure state, no I/O, mirrors the Go
    engine's per-session hook state so both funnels settle the same way."""

    def __init__(self) -> None:
        self.first_utterance_at: float | None = None
        self._paused_at: float | None = None
        self._paused_total_s: float = 0.0
        self.timer_running: bool = False

    def mark_first_utterance(self, now: float | None = None) -> bool:
        """Start the billing clock once. Returns True on the first call."""
        if self.first_utterance_at is not None:
            return False
        self.first_utterance_at = now if now is not None else time.time()
        self.timer_running = True
        return True

    def pause(self, now: float | None = None) -> bool:
        if not self.timer_running:
            return False
        at = now if now is not None else time.time()
        if self._paused_at is None:
            self._paused_at = at
        self.timer_running = False
        return True

    def resume(self, now: float | None = None) -> bool:
        at = now if now is not None else time.time()
        if self._paused_at is not None:
            self._paused_total_s += at - self._paused_at
            self._paused_at = None
        if self.first_utterance_at is not None:
            self.timer_running = True
            return True
        return False

    def billable_seconds(self, now: float | None = None) -> int:
        """``ceil(elapsed - paused)`` floored at zero; 0 before first utterance.

        Paused intervals never extend the billable time (a backward ``now``
        cannot manufacture a credit), and the result never goes negative —
        the same clamp as the engine's ``billableSeconds``.
        """
        if self.first_utterance_at is None:
            return 0
        at = now if now is not None else time.time()
        paused = max(0.0, self._paused_total_s)
        if self._paused_at is not None:
            paused += max(0.0, at - self._paused_at)
        billable = at - self.first_utterance_at - paused
        if billable <= 0:
            return 0
        return max(0, int(-(-billable // 1.0)))  # ceil: the started second counts


@dataclass
class _TickOutcome:
    """Server verdict for one usage tick (FR-028 reminder / degrade)."""

    two_minute_reminder: str | None = None
    degrade_to_audio: bool = False
    audio_continue_copy: str | None = None
    projected_remaining_seconds: int | None = None


class ConversationLedger:
    """Reports one conversation's lifecycle to the business API.

    The instance is created only when the conversation owner resolved, so
    every method can assume a trusted (conversation id, parent identity) pair.
    ``enabled()`` is still checked per call: without the internal token the
    reporter stays silent (zero HTTP calls) — same redline as the engine.
    """

    def __init__(
        self,
        session_id: str,
        owner: ConversationOwner,
        clock: LedgerClock | None = None,
        now_fn=None,
    ) -> None:
        self.session_id = session_id
        self.owner = owner
        self.clock = clock or LedgerClock()
        self._now = now_fn or time.time
        self._first_utterance_sent = False
        self._finished = False

    def enabled(self) -> bool:
        return bool(internal_token())

    async def _post(self, event: str, payload: dict) -> dict | None:
        if not self.enabled():
            return None
        path = f"/api/v1/internal/sessions/{self.session_id}/{event}"
        body = {"session_id": self.session_id, "user_id": self.owner.user_id, **payload}
        try:
            async with httpx.AsyncClient(timeout=LEDGER_TIMEOUT_S, trust_env=False) as client:
                r = await client.post(
                    f"{core_base_url()}{path}",
                    headers={"X-Internal-Token": internal_token()},
                    json=body,
                )
                r.raise_for_status()
                return r.json()
        except Exception as exc:
            logger.warning(
                "ledger %s failed session=%s: %s", event, self.session_id, type(exc).__name__
            )
            return None

    async def first_utterance(self) -> bool:
        """Hook ②: the parent's first valid ASR final starts the server clock.

        Without the internal token the reporter is fully inert — no clock, no
        HTTP, no True (the pre-Phase-6 behaviour exactly).
        """
        if not self.enabled():
            return False
        if not self.clock.mark_first_utterance(self._now()):
            return False
        if self._first_utterance_sent:
            return False
        self._first_utterance_sent = True
        await self._post("first-utterance", {})
        return True

    async def pause(self) -> None:
        if not self.enabled():
            return
        self.clock.pause(self._now())
        await self._post("pause", {})

    async def resume(self) -> None:
        if not self.enabled():
            return
        self.clock.resume(self._now())
        await self._post("resume", {})

    async def tick(self) -> _TickOutcome:
        """Hook ②.5: report elapsed and fetch the server's reminder verdict."""
        payload = await self._post(
            "tick", {"elapsed_seconds": self.clock.billable_seconds(self._now())}
        )
        if not payload:
            return _TickOutcome()
        return _TickOutcome(
            two_minute_reminder=payload.get("two_minute_reminder") or None,
            degrade_to_audio=bool(payload.get("degrade_to_audio")),
            audio_continue_copy=payload.get("audio_continue_copy") or None,
            projected_remaining_seconds=payload.get("projected_remaining_seconds"),
        )

    async def finish(self, end_reason: str = END_REASON_ENGINE_TEARDOWN) -> bool:
        """Hook ④: settle the real billable seconds once (idempotent latch)."""
        if self._finished:
            return False
        if not self.enabled():
            return False
        self._finished = True
        await self._post(
            "finish",
            {
                "billable_seconds": self.clock.billable_seconds(self._now()),
                "end_reason": end_reason,
            },
        )
        return True


@dataclass
class ReminderSpeaker:
    """Speak-once latch for the two-minute reminder (FR-028: 只提醒一次)."""

    spoken: bool = False
    pending: str | None = field(default=None)

    def observe(self, outcome: _TickOutcome) -> str | None:
        """Returns the reminder copy exactly once, when the server says so."""
        if self.spoken:
            return None
        copy = outcome.two_minute_reminder
        if not copy:
            return None
        self.spoken = True
        return copy
