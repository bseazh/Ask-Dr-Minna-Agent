"""Deterministic reverse-parser for the committed long-term facts document.

OV-P2 (Design 4.1): a new session's cold start reads the parent's committed
facts document (``profile.md``, upstream-extracted prose plus the fixed-format
「【补充】label：value」 backfill lines). This module parses it back into
slots with a STRICT label whitelist — it never invents anything: an
unrecognized line, an empty value, an internal topic-subject enum or a
placeholder is simply skipped, and the same label appearing twice means the
LAST line wins.

Two-way split (Design 4.2):
- identity slots (``child_age`` / ``caregiver_role`` / ``relation_context``)
  go back into the live state immediately — a returning parent is never
  re-asked what is already known (T-6);
- issue slots (``core_issue`` / ``topic_subject`` / ``tried_methods`` /
  ``parent_readiness``) describe the OLD problem. They are stashed as
  ``prior_issue_snapshot`` and only merged when the parent confirms they came
  back for the same thing (Design 4.3), so an old issue never pollutes a
  brand-new one (T-5).

``topic_subject`` is never read from the document — it is DERIVED from the
core-issue fragment with the state machine's rule detector, so the internal
3-enum semantics stay untouched and an enum leaked into the document can
never re-enter the state.

Redlines: pure function, no I/O, no LLM, no logging, and the raw document is
never retained beyond the parsed values.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from minna.brain.state_machine import detect_topic_subject

# Internal topic-subject enums: they are routing state, never parent-facing
# values. A document line carrying one is a leak, not a fact.
INTERNAL_TOPIC_ENUMS: frozenset[str] = frozenset(
    {"child", "family_relation", "self_emotion"}
)

# Value budget (same cap as the working-memory slots).
VALUE_MAX_CHARS = 30

# Label → (target bucket, slot key). Strict whitelist per Design 4.1; the
# aliases cover the two renderings the system itself produces (the memory
# commit's backfill labels and the profile block's render labels).
_LABEL_MAP: dict[str, tuple[str, str]] = {
    "核心困扰": ("issue", "core_issue"),
    "主要困扰": ("issue", "core_issue"),
    "孩子年龄": ("identity", "child_age"),
    "年龄": ("identity", "child_age"),
    "主要带养人": ("identity", "caregiver_role"),
    "照顾人身份": ("identity", "caregiver_role"),
    "家庭情况": ("identity", "relation_context"),
    "关系背景": ("identity", "relation_context"),
    "试过的方法": ("issue", "tried_methods"),
    "已试过的方法": ("issue", "tried_methods"),
    "试过": ("issue", "tried_methods"),
    "准备程度": ("issue", "parent_readiness"),
    "对方状态": ("issue", "parent_readiness"),
}

# Values that mean "nothing was said yet" — the extraction's own placeholder
# prose, never a fact.
_PLACEHOLDER_VALUES: frozenset[str] = frozenset({
    "无", "沒有", "没有", "暂无", "暫無", "未知", "不知道", "还没说到",
    "還沒說到", "还没说", "還沒說", "还没聊到", "未提供", "待补充", "待補充",
})
_PLACEHOLDER_NOTE_RE = re.compile(r"还没(?:说到|说|聊到)|還沒(?:說到|說|聊到)|对方还没|對方還沒")

# One label:value line. The separator tolerates the full/half-width colon;
# markdown list/heading/bold markers are formatting, not content.
_LIST_MARKER_RE = re.compile(r"^\s*(?:[-*•·]|\d+[.)])\s*")
_HEADING_RE = re.compile(r"^\s*#{1,6}\s*")
_BOLD_RE = re.compile(r"\*+")


@dataclass(frozen=True)
class ParsedLongtermFacts:
    """The reverse-parsed document: identity vs old-issue slots."""

    identity_slots: dict[str, str] = field(default_factory=dict)
    issue_slots: dict[str, str] = field(default_factory=dict)


def parse_longterm_facts(content: str) -> ParsedLongtermFacts:
    """Parse the committed facts document into (identity, old-issue) slots.

    Never raises and never fabricates: only whitelisted label lines with a
    real value land in the result; everything else is dropped.
    """
    identity: dict[str, str] = {}
    issue: dict[str, str] = {}
    for raw_line in str(content or "").splitlines():
        line = _clean_line(raw_line)
        if not line:
            continue
        parsed = _split_label_value(line)
        if parsed is None:
            continue
        label, value = parsed
        target = _LABEL_MAP.get(label)
        if target is None:
            continue
        value = _clean_value(value)
        if not _usable_value(value):
            continue
        bucket, key = target
        holder = issue if bucket == "issue" else identity
        # Last line wins: the document is ordered newest-last by the commit.
        holder[key] = value
    core_issue = issue.get("core_issue", "")
    if core_issue:
        subject = detect_topic_subject(core_issue)
        if subject:
            issue["topic_subject"] = subject
    return ParsedLongtermFacts(identity_slots=identity, issue_slots=issue)


def _clean_line(raw_line: str) -> str:
    """Strip list/heading markers, bold emphasis and the backfill prefix."""
    line = str(raw_line or "").strip()
    line = _HEADING_RE.sub("", line)
    line = _LIST_MARKER_RE.sub("", line)
    line = _BOLD_RE.sub("", line)
    line = line.strip()
    if line.startswith("【补充】"):
        line = line[len("【补充】"):]
    return line.strip()


def _split_label_value(line: str) -> tuple[str, str] | None:
    """First colon splits label from value; no colon = prose, not a fact."""
    parts = re.split(r"[：:]", line, maxsplit=1)
    if len(parts) != 2:
        return None
    label = parts[0].strip()
    if not label:
        return None
    return label, parts[1]


def _clean_value(value: str) -> str:
    """Trim, drop wrapping quotes and trailing sentence marks, cap length."""
    text = str(value or "").strip()
    text = text.strip("「」\"'“”‘’")
    text = text.strip()
    text = text.rstrip("。．.？?！!；;、,，")
    return text.strip()[:VALUE_MAX_CHARS]


def _usable_value(value: str) -> bool:
    """A value is usable when it is neither empty, a placeholder, an internal
    enum, nor pure punctuation."""
    if not value:
        return False
    if value in _PLACEHOLDER_VALUES or value.lower() in INTERNAL_TOPIC_ENUMS:
        return False
    if _PLACEHOLDER_NOTE_RE.search(value):
        return False
    return bool(re.search(r"[一-鿿0-9A-Za-z]", value))
