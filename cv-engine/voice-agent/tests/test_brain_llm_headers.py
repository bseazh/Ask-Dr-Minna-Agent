"""Phase 5 baseline (FR-020): the voice agent's brain-request headers BEFORE
the session-center refactor.

Frozen BEFORE Phase 5 lands so the identity change is a deliberate diff:

- the brain LLM client currently pins ``X-Minna-Language`` /
  ``X-Minna-Session-ID`` / ``X-Minna-Channel`` and forwards the internal
  token when configured, but carries NO parent identity header —
  FR-020 makes the agent resolve the parent server-side and send
  ``X-Parent-User-Id`` on every brain call;
- the parent id may come from room/participant metadata (forward-compatible
  with the Phase 6 room contract) or from a session-center owner lookup;
  today ``extract_session_meta`` returns neither field.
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


def test_no_parent_identity_header_yet(recorder_llm):
    agent_module.build_brain_llm(language="zh-CN", session_id="sess-abc-2")
    assert "X-Parent-User-Id" not in recorder_llm.last_kwargs["extra_headers"]


def test_internal_token_forwarded_when_configured(monkeypatch, recorder_llm):
    monkeypatch.setenv("BRAIN_INTERNAL_TOKEN", "tok-123")
    agent_module.build_brain_llm(language="en", session_id="sess-abc-3")
    headers = recorder_llm.last_kwargs["extra_headers"]
    assert headers["X-Minna-Internal-Token"] == "tok-123"


def test_no_internal_token_header_when_unset(monkeypatch, recorder_llm):
    agent_module.build_brain_llm(language="en", session_id="sess-abc-4")
    assert "X-Minna-Internal-Token" not in recorder_llm.last_kwargs["extra_headers"]


def test_session_meta_has_no_parent_field_yet():
    meta = extract_session_meta(
        "minna-voice-sess-9",
        room_metadata='{"session_id": "sess-9", "language": "zh-CN"}',
        participant_metadata=None,
    )
    assert meta["session_id"] == "sess-9"
    assert "parent_user_id" not in meta
