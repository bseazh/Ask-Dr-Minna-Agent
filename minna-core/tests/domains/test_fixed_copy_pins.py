"""F26: verbatim pins for every fixed line of parent-facing copy.

These strings are served to parents word-for-word on the paid funnel (the
spoken reminder/continue lines bypass the Brain entirely, per FR-003/FR-028
decision D-20), so a wording drift is a contract break, not a style tweak.
Before this file the audit found copy with zero assertions
(``EMERGENCY_COPY``), equality-by-variable usages that break silently when
the constant changes, and no bound/claim checks on the emergency lines.

Style follows the strong-pin pattern of ``test_plans_reports.py``: assert the
literal text. Green by construction today (characterization pins); the plan's
mutation step proves each pin bites — edit a constant (or add a claim phrase
like 已通知您 to an emergency line) and the matching assert fails.

The emergency lines additionally carry invariant pins: the three Chinese
variants stay within the 60-han-char spoken budget (41 today), the English
line within 200 characters, and none of them claims a notification
(已报警/已通知/已联系/已上报 or their English equivalents) — the redline is
that copy may point at emergency services but must never claim a human was
alerted before a real operator claims the alert.
"""
from __future__ import annotations

import re

from minna.brain import app as brain_app
from minna.brain import prompts
from minna.shared import contracts
from minna.shared.spoken_copy import _DEFAULT_WELCOME_TEXT

CLAIM_PHRASE_RE = re.compile(
    r"已报警|已通知|已联系|已经通知|已经联系|已上报"
    r"|already (notified|contacted|reported)|have (notified|contacted|reported)"
)


def _han_chars(text: str) -> int:
    return sum(1 for ch in text if "\u4e00" <= ch <= "\u9fff")


def test_two_minute_reminder_copy_verbatim():
    assert contracts.TWO_MINUTE_REMINDER_COPY == (
        "这个月我们还能面对面聊两分钟。你可以慢慢说，之后我们还可以用语音接着聊。"
    )


def test_audio_continue_copy_verbatim():
    assert contracts.AUDIO_CONTINUE_COPY == "我还在听，你可以接着说。"


def test_ledger_router_serves_the_contract_objects_without_forking():
    """The sessions_ledger router must serve the very same contract objects
    (``is`` identity), so a copy edit in contracts.py cannot be silently
    shadowed by a router-local string."""
    from minna.domains.sessions_ledger import router as ledger_router

    assert ledger_router.TWO_MINUTE_REMINDER_COPY is contracts.TWO_MINUTE_REMINDER_COPY
    assert ledger_router.AUDIO_CONTINUE_COPY is contracts.AUDIO_CONTINUE_COPY


def test_return_greeting_template_verbatim_and_reexport_identity():
    """Pinned by Spec 06; brain/prompts.py must re-export the same object
    (no forked copy), same pattern as test_plans_reports.py."""
    assert contracts.RETURN_GREETING_TEMPLATE == (
        "今天你想接着聊上次的{plan_title}，还是有别的事更想先聊？"
    )
    assert prompts.RETURN_GREETING_TEMPLATE is contracts.RETURN_GREETING_TEMPLATE


def test_default_welcome_text_verbatim():
    """Transcribed from the approved prototype welcome audio; the client must
    confirm it word-for-word before the pilot, so any drift must be visible
    in review (see docs/refactor-spec.md 待确认问题)."""
    assert _DEFAULT_WELCOME_TEXT == (
        "你好，我是 Dr Minna 的 AI 分身。"
        "第一次跟 AI 聊育儿，可能觉得有点不习惯。愿意试着开口，需要一点勇气。"
        "谢谢你愿意来。"
        "你可以像平时和 Dr Minna 面对面聊天那样慢慢说，不用先把事情理清楚。"
        "聊完后你可以选一件自己想试着做的事。"
        "如果你希望下次接着聊，可以让我记下来，也可以选择不保存。"
        "最近有什么事让你担心？我们可以从你最想聊的那件事说起。"
    )


def test_emergencies_cover_four_languages_and_stay_bounded():
    assert set(brain_app.EMERGENCIES) == {"zh-CN", "yue", "en", "zh-Hant"}
    for language, line in brain_app.EMERGENCIES.items():
        assert _han_chars(line) <= 60, f"{language} exceeds the 60-han spoken budget"
        if language == "en":
            assert len(line) <= 200


def test_emergencies_never_claim_a_notification():
    for language, line in brain_app.EMERGENCIES.items():
        assert not CLAIM_PHRASE_RE.search(line), (
            f"{language} emergency copy claims staff were notified"
        )


def test_emergency_copy_verbatim_and_claim_free():
    """contracts.py:79-82 — the trigger response serves this verbatim; the
    audit found it had zero assertions."""
    assert contracts.EMERGENCY_COPY == (
        "谢谢你告诉我。你现在的安全，还有孩子的安全，是最重要的。"
        "我是 AI，没办法在紧急情况下帮到你。请现在就联系能马上帮你的人。"
    )
    assert not CLAIM_PHRASE_RE.search(contracts.EMERGENCY_COPY)
