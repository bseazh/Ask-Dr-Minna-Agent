"""Fixed spoken copy served to the engine (FR-003 / FR-028, decision D-20).

The engine speaks these lines verbatim on the paid avatar funnel without
going through the Brain, so the wording can never drift with a prompt edit
and the billing clock never starts on them.

Source of ``_DEFAULT_WELCOME_TEXT``: transcribed from the approved prototype
welcome audio (``frontend-prototype/prototype/Ask-Dr-Minna-final-
requirements-prototype-v1.13.html``, element ``#welcome-audio``). The repo
holds the audio but no verbatim transcript, so punctuation here follows the
transcription and MUST be confirmed word-for-word by the client before the
pilot (see ``docs/refactor-spec.md`` 待确认问题). Override without a deploy
via ``MINNA_WELCOME_TEXT``.
"""
from __future__ import annotations

import os

WELCOME_TEXT_ENV = "MINNA_WELCOME_TEXT"

_DEFAULT_WELCOME_TEXT = (
    "你好，我是 Dr Minna 的 AI 分身。"
    "第一次跟 AI 聊育儿，可能觉得有点不习惯。愿意试着开口，需要一点勇气。"
    "谢谢你愿意来。"
    "你可以像平时和 Dr Minna 面对面聊天那样慢慢说，不用先把事情理清楚。"
    "聊完后你可以选一件自己想试着做的事。"
    "如果你希望下次接着聊，可以让我记下来，也可以选择不保存。"
    "最近有什么事让你担心？我们可以从你最想聊的那件事说起。"
)


def welcome_text() -> str:
    """Return the confirmed welcome copy (env override wins)."""
    override = os.environ.get(WELCOME_TEXT_ENV, "").strip()
    return override or _DEFAULT_WELCOME_TEXT


def spoken_copy() -> dict[str, str]:
    """Payload served by the internal read-only endpoint (FR-003)."""
    return {"welcome_text": welcome_text()}
