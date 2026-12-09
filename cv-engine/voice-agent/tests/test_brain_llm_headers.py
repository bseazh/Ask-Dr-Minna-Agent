"""Voice agent brain-request headers (FR-020 contract).

This file froze the PRE-refactor headers first (commit 78924e9: no parent
identity at all) and was then deliberately updated to the Phase 5 contract:

- the agent now sends ``X-Parent-User-Id`` on every brain call WHEN the
  identity was resolved server-side (room metadata hint, then the session
  center owner lookup);
- with no resolvable owner the header stays OFF — degraded continuity,
  never a forged identity;
- ``extract_session_meta`` parses the ``parent_user_id`` hint from
  room/participant metadata (forward-compatible with the Phase 6 room
  contract).
"""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import agent as agent_module
from agent import extract_session_meta


class _RecorderLLM:
    """Captures the kwargs ``build_brain_llm`` hands to the LLM wrapper."""

    last_kwargs: dict = {}

    def __init__(self, **kwargs):
        type(self).last_kwargs = dict(kwargs)


@pytest.fixture()
def recorder_llm(monkeypatch):
    monkeypatch.setattr(agent_module, "_BrainLLM", _RecorderLLM)
    monkeypatch.delenv("BRAIN_INTERNAL_TOKEN", raising=False)
    _RecorderLLM.last_kwargs = {}
    return _RecorderLLM


def test_headers_pin_language_session_and_channel(recorder_llm):
    agent_module.build_brain_llm(language="yue", session_id="sess-abc-1")
    headers = recorder_llm.last_kwargs["extra_headers"]
    assert headers["X-Minna-Language"] == "yue"
    assert headers["X-Minna-Session-ID"] == "sess-abc-1"
    assert headers["X-Minna-Channel"] == "voice"


def test_parent_identity_rides_when_resolved(recorder_llm):
    # Phase 5 (FR-020): the resolved parent identity travels on every call.
    agent_module.build_brain_llm(language="zh-CN", session_id="sess-abc-2", parent_user_id="usr_7")
    assert recorder_llm.last_kwargs["extra_headers"]["X-Parent-User-Id"] == "usr_7"


def test_no_identity_header_when_owner_unresolved(recorder_llm):
    # Degraded, never forged: no resolvable owner -> no identity header.
    agent_module.build_brain_llm(language="zh-CN", session_id="sess-abc-2b")
    assert "X-Parent-User-Id" not in recorder_llm.last_kwargs["extra_headers"]
    agent_module.build_brain_llm(language="zh-CN", session_id="sess-abc-2c", parent_user_id="")
    assert "X-Parent-User-Id" not in recorder_llm.last_kwargs["extra_headers"]


def test_internal_token_forwarded_when_configured(monkeypatch, recorder_llm):
    monkeypatch.setenv("BRAIN_INTERNAL_TOKEN", "tok-123")
    agent_module.build_brain_llm(language="en", session_id="sess-abc-3")
    headers = recorder_llm.last_kwargs["extra_headers"]
    assert headers["X-Minna-Internal-Token"] == "tok-123"


def test_no_internal_token_header_when_unset(monkeypatch, recorder_llm):
    agent_module.build_brain_llm(language="en", session_id="sess-abc-4")
    assert "X-Minna-Internal-Token" not in recorder_llm.last_kwargs["extra_headers"]


def test_session_meta_parses_parent_hint_from_metadata():
    # Phase 5 (FR-020): the room contract may carry a parent_user_id hint;
    # the trusted value still comes from the session center owner lookup.
    meta = extract_session_meta(
        "minna-voice-sess-9",
        room_metadata='{"session_id": "sess-9", "language": "zh-CN", '
                      '"parent_user_id": "usr_hint"}',
        participant_metadata=None,
    )
    assert meta["session_id"] == "sess-9"
    assert meta["parent_user_id"] == "usr_hint"
    absent = extract_session_meta(
        "minna-voice-sess-10",
        room_metadata='{"session_id": "sess-10"}',
        participant_metadata=None,
    )
    assert absent["parent_user_id"] == ""


def test_resolve_parent_identity_prefers_metadata_and_fails_soft(monkeypatch):
    # The owner lookup is server-side and best effort: no token -> no lookup.
    import asyncio

    monkeypatch.delenv("MINNA_CORE_INTERNAL_TOKEN", raising=False)
    assert asyncio.run(agent_module.resolve_parent_identity("sess-x")) == ""



def test_brain_session_key_is_the_session_center_conversation(recorder_llm):
    """Phase 6 (FR-019 / ACC-P5-08): when the room carries the page's
    session-center conversation id and its owner resolved, the BRAIN key
    switches to that conversation — text -> voice continues the same dialogue
    state. minna_voice computes ``brain_session_id = conversation_id or room
    session id``; this pin freezes the header contract for that value."""
    agent_module.build_brain_llm(language="zh-CN", session_id="ses-biz-conversation")
    headers = recorder_llm.last_kwargs["extra_headers"]
    assert headers["X-Minna-Session-ID"] == "ses-biz-conversation"
    assert headers["X-Minna-Channel"] == "voice"
