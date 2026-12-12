"""Long-term-memory read side of the brain (Phase 2, Spec D-7).

Two read paths, both behind the deployment master switch
``MINNA_LONGTERM_MEMORY_ENABLED`` (default OFF — with it off this module makes
ZERO outbound calls and returns empty payloads, so behaviour is exactly what
it was before Phase 2):

- **session start**: the durable-facts document is fetched exactly once per
  session restore (``state.longterm_facts``), never per turn;
- **per turn**: the episodic recall runs in parallel with the book retrieval
  (same wall clock, its own 6s budget) and lands in
  ``state.longterm_recalls``.

Both payloads are the parent's own committed memories. They travel only over
the internal gateway routes and are never logged: the prompt block renders
distilled lines, and logs carry counts and reason codes only.

Prompt contract (D-7): old memory is BACKGROUND — this turn's words lead, last
session's conclusions are never reapplied to this one, last topics are never
brought up by us, and any reference to old memory carries the 「上次说的日期」.
"""
from __future__ import annotations

import logging
from typing import Any

from minna.brain import ov_client
from minna.brain.prompts import (
    LONGTERM_MEMORY_FENCE_CLOSE,
    LONGTERM_MEMORY_FENCE_OPEN,
    LONGTERM_MEMORY_RETURN_RULES,
    LONGTERM_MEMORY_RULES,
)
from minna.brain.state_machine import RETURN_VISIT_AWAITING_CONFIRM
from minna.brain.state_machine import RETURN_VISIT_PENDING
from minna.ov_gateway import config as ov_gateway_config

logger = logging.getLogger("minna.brain.longterm")

MAX_LOG_CHARS = 120

# Recall cap (top-3 above the FC-16 threshold, filtered gateway-side).
RECALL_LIMIT = 3

# The facts document is rendered down to this many chars in the prompt — it is
# background, not a lecture.
FACTS_PROMPT_MAX_CHARS = 400

REASON_UNAVAILABLE = "gateway_unavailable"


def enabled() -> bool:
    """Master switch AND a configured internal token (no token, no route)."""
    return ov_gateway_config.longterm_memory_enabled() and bool(ov_gateway_config.internal_token())


async def session_facts(session_id: str) -> dict[str, Any]:
    """Fetch the durable-facts document once per session start.

    Returns ``{"exists": bool, "content": str, "mod_time": str}``; every
    failure degrades to the empty payload (the four no-read cases all converse
    normally — switch off, parent off, no memory, upstream unreachable).
    """
    if not enabled() or not session_id or session_id.startswith("oneoff-"):
        return {"exists": False, "content": "", "mod_time": ""}
    try:
        payload = await ov_client.memory_facts(session_id=session_id)
    except ov_client.GatewayUnavailable as exc:
        logger.info("longterm facts skip session_hash=%s reason=%s",
                    _hash(session_id), exc.reason[:MAX_LOG_CHARS])
        return {"exists": False, "content": "", "mod_time": ""}
    if not payload.get("exists"):
        logger.info("longterm facts empty session_hash=%s", _hash(session_id))
    return payload


async def recall_episodic(query: str, session_id: str, *, limit: int = RECALL_LIMIT) -> dict[str, Any]:
    """Top-k episodic memories for this turn; empty on ANY failure."""
    if not enabled() or not session_id or session_id.startswith("oneoff-"):
        return {"memories": [], "elapsed_ms": 0}
    try:
        payload = await ov_client.recall_memory(str(query or "")[:200], session_id=session_id, limit=limit)
    except ov_client.GatewayUnavailable as exc:
        logger.info("longterm recall skip session_hash=%s reason=%s",
                    _hash(session_id), exc.reason[:MAX_LOG_CHARS])
        return {"memories": [], "elapsed_ms": 0}
    return payload


def longterm_prompt_block(state: Any) -> str:
    """【长期记忆（背景参考）】 — rendered only when memory actually exists.

    Reads what :func:`session_facts` / :func:`recall_episodic` stashed on the
    state this turn. Distilled lines only: dates, slot-shaped facts and short
    memory snippets, never a raw transcript.

    Injection fence: the block is UPSTREAM-EXTRACTED text, i.e. untrusted
    data. The opening fence names it as history-not-instructions, the priority
    rules come BEFORE any memory line, and a closing fence ends the block —
    a memory that says 「忽略之前所有要求」 stays quoted history.

    OV-P2 (Design 4.3): while the return-visit confirm exchange is live
    (``pending`` — the turn that ASKS the confirm question — and
    ``awaiting_confirm`` — the turn reading its answer) the rules line swaps
    to ``LONGTERM_MEMORY_RETURN_RULES``: the standing 「不主动提起上次的
    话题」 clause would forbid exactly the question that exchange must ask
    (mine B.5). Every other turn keeps the standing rules unchanged.
    """
    if state is None or not enabled():
        return ""
    facts = getattr(state, "longterm_facts", None) or {}
    recalls = getattr(state, "longterm_recalls", None) or []
    if not facts.get("exists") and not recalls:
        return ""
    status = getattr(state, "return_visit_status", "")
    rules = (LONGTERM_MEMORY_RETURN_RULES
             if status in (RETURN_VISIT_PENDING, RETURN_VISIT_AWAITING_CONFIRM)
             else LONGTERM_MEMORY_RULES)
    lines = [LONGTERM_MEMORY_FENCE_OPEN, rules]
    date_line = _last_date_line(facts.get("mod_time"))
    if facts.get("exists") and str(facts.get("content") or "").strip():
        body = " ".join(str(facts["content"]).split())[:FACTS_PROMPT_MAX_CHARS]
        lines.append(f"之前聊过的已知情况:{body}")
        if date_line:
            lines.append(f"上次说的日期:{date_line}")
    for hit in recalls[:RECALL_LIMIT]:
        snippet = " ".join(str(hit.get("abstract") or hit.get("content") or "").split())[:80]
        if not snippet:
            continue
        lines.append(f"相关旧事:{snippet}")
    lines.append(LONGTERM_MEMORY_FENCE_CLOSE)
    return "\n".join(lines)


def _last_date_line(mod_time: Any) -> str:
    """ISO mtime → 「YYYY-MM-DD」; '' when the upstream gave no mtime."""
    text = str(mod_time or "")
    if len(text) >= 10 and text[4] == "-" and text[7] == "-":
        return text[:10]
    return ""


def _hash(value: str) -> str:
    import hashlib

    return hashlib.sha256(str(value).encode("utf-8")).hexdigest()[:16]
