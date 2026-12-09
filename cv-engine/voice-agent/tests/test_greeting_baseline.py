"""Phase 6 baseline (code-align-tests): pin the voice-agent's CURRENT greeting
behavior before FR-028 moves the copy source to the business API.

The feat commit for 6.1/6.2 deliberately updates these pins: the welcome copy
starts coming from GET /api/v1/internal/spoken-copy (word-for-word identical to
the client-confirmed avatar funnel copy, D-20) and the legacy per-language
strings survive only as the fetch-failure fallback. Until then, this file is
the living record of the hard-coded opening lines in ``agent.GREETINGS`` and
the greeting-once contract in ``minna_voice``.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from agent import GREETINGS


class TestLegacyGreetingCopy:
    """Baseline: today the opening line is hard-coded per language."""

    def test_greeting_covers_exactly_the_three_supported_languages(self):
        assert set(GREETINGS.keys()) == {"zh-CN", "yue", "en"}

    def test_zh_greeting_verbatim(self):
        assert GREETINGS["zh-CN"] == "你好呀，我是周博士。今天想聊点什么，跟我说说吧。"

    def test_yue_greeting_verbatim(self):
        assert GREETINGS["yue"] == "你好呀，我係周博士。今日想傾啲咩，同我講下啦。"

    def test_en_greeting_verbatim(self):
        assert GREETINGS["en"] == "Hi there, I am Dr. Minna. What would you like to talk about today?"

    def test_every_greeting_is_a_nonempty_sentence_that_names_the_assistant(self):
        for language, line in GREETINGS.items():
            assert isinstance(line, str) and line.strip(), language
            if language == "en":
                assert "Dr. Minna" in line
            else:
                assert "周博士" in line


class TestLegacyGreetingDeliveryContract:
    """Baseline: the greeting rides the first client_media_ready event exactly
    once (greeting_sent latch in minna_voice), BEFORE any user turn exists, and
    it never touches the brain (no LLM call for the opening line)."""

    def test_greeting_is_sent_from_local_copy_not_the_brain(self):
        # The opening line lives in agent.py itself; nothing in the greeting
        # path imports the brain client. Pin the module-level constants so a
        # future brain-routed greeting shows up as a deliberate diff here.
        import inspect

        import agent

        source = inspect.getsource(agent)
        assert "GREETINGS.get(language" in source
        assert "session.say(greeting" in source
