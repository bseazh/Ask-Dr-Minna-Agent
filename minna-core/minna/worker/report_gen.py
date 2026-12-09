"""Session-report generator (Spec 06 Step 2, M8).

Phase 4 / FR-018: the report is produced **on the spot when the call ends**, so
the hangup response already carries the summary. There is no report queue any
more — ``minna/worker/queue.py`` is the single queue in the codebase (FR-017).

Generation is deliberately deterministic (no LLM call): replay the session
``chat_messages``, redact PII, and compose the three-part Dr Minna summary
(core concern / empathy affirmation / next step to try) which is then scored by
``minna.brain.prompts.style_check``. Any failure marks the report row ``failed``
and returns the soft notice — a reporting bug must never surface to the parent
or fail the hangup request.

Privacy redlines: report rows carry the sanitized summary only; logs carry ids
and statuses, never raw utterance text.
"""
from __future__ import annotations

import logging
import re
from typing import Any

from minna.brain.prompts import style_check
from minna.domains.plans_reports import service
from minna.shared.contracts import hash_text

logger = logging.getLogger("minna.worker.report_gen")

CONCERN_MAX_CHARS = 60
TOTAL_HAN_BUDGET = 190

_REDACTED = "[已脱敏]"
_PII_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("mobile", re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)")),
    ("landline", re.compile(r"(?<!\d)0\d{2,4}-?\d{6,8}(?!\d)")),
    ("id_card", re.compile(r"(?<!\d)\d{17}[0-9Xx](?!\d)")),
    ("email", re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")),
    ("long_digits", re.compile(r"(?<!\d)\d{7,}(?!\d)")),
)

EMPATHY_LINE = "我听得出来，你一直在用心想办法，这件事确实不容易。"
QUESTION_LINE = "你更想先从哪一件小事开始？"
DEFAULT_CONCERN = "这次你想聊的事情，我们还没有来得及展开。"
DEFAULT_NEXT_STEP = "先挑一件最小的、今天就能开始的小事试一试。"
FAILURE_PAYLOAD = {
    "summary_zh": "这份记录没有生成完整，我们下次再帮你补上。",
    "core_concern": None,
    "empathy_affirmation": None,
    "next_step_try": None,
    "failure_reason": "report_generation_failed",
}


# ---------------------------------------------------------------------------
# PII redaction (privacy redline: zero raw transcript in reports)
# ---------------------------------------------------------------------------


def redact_pii(text: str) -> str:
    """Mask phone numbers, emails, id-like digit runs before anything persists."""
    cleaned = text or ""
    for _name, pattern in _PII_RULES:
        cleaned = pattern.sub(_REDACTED, cleaned)
    return cleaned


# ---------------------------------------------------------------------------
# Deterministic, sanitized summary
# ---------------------------------------------------------------------------


def _shorten(text: str, limit: int) -> str:
    cleaned = (text or "").strip()
    if len(cleaned) <= limit:
        return cleaned
    return cleaned[:limit].rstrip() + "…"


def _parent_lines(messages: list[dict[str, Any]]) -> list[str]:
    lines: list[str] = []
    for message in messages:
        role = str(message.get("role") or "")
        if role not in ("parent", "user"):
            continue
        content = redact_pii(str(message.get("content") or "")).strip()
        if content:
            lines.append(content)
    return lines


def _next_step_line(user_id: str) -> str:
    plan = service.latest_active_plan(user_id)
    if plan and (plan.get("title") or "").strip():
        return f"可以先从「{plan['title'].strip()}」开始试一次。"
    return DEFAULT_NEXT_STEP


def _compose_summary(user_id: str, messages: list[dict[str, Any]]) -> dict[str, Any]:
    """Build the sanitized three-part summary plus the style-checked text."""
    parents = _parent_lines(messages)
    concern = _shorten(parents[0] if parents else DEFAULT_CONCERN, CONCERN_MAX_CHARS)
    next_step = _shorten(_next_step_line(user_id), CONCERN_MAX_CHARS)
    summary = {
        "summary_zh": "",
        "core_concern": concern,
        "empathy_affirmation": EMPATHY_LINE,
        "next_step_try": next_step,
        "style_reasons": [],
        "failure_reason": None,
    }
    budget = TOTAL_HAN_BUDGET
    empathy = summary["empathy_affirmation"]
    spoken = (
        f"{empathy}这一次你最关心的是：{concern}下一次可以试一试：{next_step}{QUESTION_LINE}"
    )
    # Keep the composed spoken text inside the 150-200 character style band.
    overflow = len(spoken) - budget
    if overflow > 0:
        trimmed = _shorten(concern, max(10, len(concern) - overflow))
        summary["core_concern"] = trimmed
        spoken = f"{empathy}这一次你最关心的是：{trimmed}下一次可以试一试：{next_step}{QUESTION_LINE}"
    check = style_check(spoken)
    summary["summary_zh"] = spoken
    summary["style_reasons"] = check["reasons"]
    summary["style_check_passed"] = bool(check["passed"])
    return summary


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def generate_report(
    *,
    report_id: str,
    session_id: str,
    user_id: str,
) -> dict[str, Any]:
    """Produce one report row from the session transcript (deterministic)."""
    messages = service.fetch_chat_messages(session_id)
    summary = _compose_summary(user_id, messages)
    passed = bool(summary.pop("style_check_passed"))
    service.finish_report(
        report_id,
        status=service.REPORT_READY,
        payload=summary,
        style_check_passed=passed,
    )
    logger.info(
        "report ready id=%s session_sha=%s style=%s",
        report_id,
        hash_text(session_id),
        passed,
    )
    return {
        "report_id": report_id,
        "report_status": service.REPORT_READY,
        "summary_zh": summary["summary_zh"],
        "core_concern": summary["core_concern"],
        "empathy_affirmation": summary["empathy_affirmation"],
        "next_step_try": summary["next_step_try"],
        "style_check_passed": passed,
        "style_reasons": summary["style_reasons"],
    }


def fail_report(report_id: str, session_id: str = "") -> dict[str, Any]:
    """Fall back to the soft notice: the parent never sees an error surface."""
    service.finish_report(
        report_id,
        status=service.REPORT_FAILED,
        payload=dict(FAILURE_PAYLOAD),
        style_check_passed=False,
    )
    return {
        "queued": False,
        "report_id": report_id,
        "session_id": session_id,
        "report_status": service.REPORT_FAILED,
        "summary_zh": FAILURE_PAYLOAD["summary_zh"],
        "core_concern": None,
        "empathy_affirmation": None,
        "next_step_try": None,
        "style_check_passed": False,
        "style_reasons": [],
    }
