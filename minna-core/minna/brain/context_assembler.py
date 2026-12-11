"""Brain-owned online dialogue context for the Dr Minna brain (Phase 3, D-4).

Why: the client (frontend / engine) owns the turn window today, so a brain
restart forgets everything the client does not resend. This module keeps the
FULL per-session context in the brain process instead:

- every valid turn appends one parent line and one minna line;
- the budget is ``MINNA_CONTEXT_MAX_CHARS`` (default 5000) counted over the
  message bodies; when it overflows the EARLIEST turns are dropped (never the
  newest);
- the LLM still receives the Wave-16 window contract — the LAST 16 messages
  (8 turns) with 400-char tails — so the prompt window stays flat over long
  sessions; the rest rides the structured profile/memory blocks;
- on a cold start (brain restart) the context refills from the business API's
  internal read-only transcript interface; when that is unavailable it
  degrades to the client window and the app logs a reason code (never text).

Hard boundaries:
- The summary leg (``X-Minna-Channel: summary``) bypasses this store entirely
  — it reads the client-provided transcript verbatim.
- Guard-verdict turns (noise / drift / won't-answer) never enter the store:
  the app appends only on the valid-turn path, so a noise turn can neither
  pollute the context nor consume the ask budget.
- The store keeps roles + content only, in memory, with a 2-hour idle TTL —
  the same lifecycle as the state machine's session states. Nothing is logged.
"""
from __future__ import annotations

import os
import threading
import time
from dataclasses import dataclass, field

CONTEXT_MAX_CHARS_ENV = "MINNA_CONTEXT_MAX_CHARS"
DEFAULT_CONTEXT_MAX_CHARS = 5000

# The LLM window contract (Wave 16 Layer 1) — must stay in sync with the
# sliding-window test in tests/domains/test_brain_state_machine.py.
WINDOW_MAX_MESSAGES = 16
WINDOW_MESSAGE_CHARS = 400

# One stored message never exceeds this (the archive write cap), so a single
# huge client line cannot blow the whole budget.
TURN_MAX_CHARS = 2000

# Idle TTL, mirroring the state machine (FR-021/D-06).
SESSION_TTL_SECONDS = 2 * 60 * 60

ROLE_USER = "user"
ROLE_ASSISTANT = "assistant"


def context_max_chars() -> int:
    """MINNA_CONTEXT_MAX_CHARS — read at call time so tests/env can tune it."""
    raw = os.environ.get(CONTEXT_MAX_CHARS_ENV, "").strip()
    if not raw:
        return DEFAULT_CONTEXT_MAX_CHARS
    try:
        value = int(raw)
    except ValueError:
        return DEFAULT_CONTEXT_MAX_CHARS
    return value if value > 0 else DEFAULT_CONTEXT_MAX_CHARS


@dataclass
class ContextTurn:
    role: str
    content: str
    updated_at: float = field(default_factory=time.time)


class SessionContext:
    """One session's full online context under the char budget."""

    def __init__(self, session_id: str) -> None:
        self.session_id = session_id
        self.turns: list[ContextTurn] = []
        self.updated_at = time.time()

    # -- budget ------------------------------------------------------------
    def _total_chars(self) -> int:
        return sum(len(turn.content) for turn in self.turns)

    def _trim_to_budget(self, max_chars: int) -> None:
        """Drop the earliest turns while over budget (the newest always stays)."""
        while self.turns and self._total_chars() > max_chars:
            self.turns.pop(0)

    # -- writes ------------------------------------------------------------
    def seed(self, turns: list[tuple[str, str]], max_chars: int | None = None) -> None:
        """Cold-start fill (restart refill or the client-window fallback).

        Only fills an EMPTY context — a warm session is never overwritten by
        a client resend or a second refill.
        """
        if self.turns:
            return
        budget = context_max_chars() if max_chars is None else max_chars
        for role, content in turns:
            if role not in (ROLE_USER, ROLE_ASSISTANT):
                continue
            text = (content or "").strip()
            if not text:
                continue
            self.turns.append(ContextTurn(role=role, content=text[:TURN_MAX_CHARS]))
        self._trim_to_budget(budget)
        self.updated_at = time.time()

    def append(self, role: str, content: str, max_chars: int | None = None) -> None:
        """One finished turn line (parent or minna), then enforce the budget."""
        if role not in (ROLE_USER, ROLE_ASSISTANT):
            return
        text = (content or "").strip()
        if not text:
            return
        budget = context_max_chars() if max_chars is None else max_chars
        self.turns.append(ContextTurn(role=role, content=text[:TURN_MAX_CHARS]))
        self._trim_to_budget(budget)
        self.updated_at = time.time()

    # -- reads -------------------------------------------------------------
    def window(self, *, max_messages: int = WINDOW_MAX_MESSAGES,
               per_message_chars: int = WINDOW_MESSAGE_CHARS) -> list[dict[str, str]]:
        """The LLM window: last N messages, 400-char tails (Wave 16 contract)."""
        recent = self.turns[-max_messages:]
        return [
            {"role": turn.role, "content": turn.content[-per_message_chars:]}
            for turn in recent
        ]

    def recent_lines(self, *, max_lines: int = 8, per_line_chars: int = 80) -> list[str]:
        """Short dialogue lines for the judgment prompt (Speaker: content)."""
        lines = []
        for turn in self.turns[-max_lines:]:
            speaker = "家长" if turn.role == ROLE_USER else "周博士"
            lines.append(f"{speaker}:{turn.content[:per_line_chars]}")
        return lines

    def chars(self) -> int:
        return self._total_chars()

    def is_empty(self) -> bool:
        return not self.turns


class ContextStore:
    """Process-local map of session contexts + the TTL sweep."""

    def __init__(self) -> None:
        self._contexts: dict[str, SessionContext] = {}
        self._lock = threading.Lock()

    def _sweep_locked(self) -> None:
        now = time.time()
        stale = [sid for sid, ctx in self._contexts.items()
                 if now - ctx.updated_at > SESSION_TTL_SECONDS]
        for sid in stale:
            self._contexts.pop(sid, None)

    def sweep(self) -> int:
        """Drop contexts idle beyond the TTL; returns how many."""
        with self._lock:
            before = len(self._contexts)
            self._sweep_locked()
            return before - len(self._contexts)

    def for_session(self, session_id: str) -> SessionContext:
        with self._lock:
            self._sweep_locked()
            ctx = self._contexts.get(session_id)
            if ctx is None:
                ctx = SessionContext(session_id)
                self._contexts[session_id] = ctx
            return ctx

    def has_session(self, session_id: str) -> bool:
        """True when the session already carries context in this process."""
        with self._lock:
            self._sweep_locked()
            ctx = self._contexts.get(session_id)
            return ctx is not None and not ctx.is_empty()

    def seed(self, session_id: str, turns: list[tuple[str, str]]) -> bool:
        """Cold-start fill; returns True when anything was actually seeded."""
        ctx = self.for_session(session_id)
        if ctx.is_empty():
            ctx.seed(turns)
            return not ctx.is_empty()
        return False

    def append(self, session_id: str, role: str, content: str) -> None:
        self.for_session(session_id).append(role, content)

    def window(self, session_id: str) -> list[dict[str, str]]:
        return self.for_session(session_id).window()

    def recent_lines(self, session_id: str, *, max_lines: int = 8) -> list[str]:
        return self.for_session(session_id).recent_lines(max_lines=max_lines)

    def reset_all(self) -> None:
        """Test hook: drop every context (mirrors state_machine.reset_all)."""
        with self._lock:
            self._contexts.clear()


store = ContextStore()

# Module-level facade used by the brain app (mirrors state_machine's shape).
has_session = store.has_session
seed = store.seed
append_turn = store.append
window = store.window
recent_lines = store.recent_lines
reset_all = store.reset_all


def sweep_expired() -> int:
    """Lazy TTL sweep; returns how many contexts were dropped."""
    return store.sweep()
