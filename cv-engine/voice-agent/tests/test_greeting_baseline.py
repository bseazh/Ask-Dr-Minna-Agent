"""Phase 6 (FR-028 / D-20): the voice-agent's greeting copy.

The opening line is the CLIENT-CONFIRMED welcome copy served by the business
API's read-only spoken-copy endpoint (``GET /api/v1/internal/spoken-copy``) —
verbatim on every funnel, so a prompt edit can never drift the wording. The
legacy per-language lines (``agent.GREETINGS``) survive ONLY as the
fetch-failure fallback: an API outage degrades the greeting to the previous
lines instead of silence. The baseline commit of this file pinned those
legacy strings as the primary contract; the Phase 6 feat moved them to the
fallback pin below (declared in that commit message).
"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import agent
from agent import GREETINGS, fetch_welcome_copy, greeting_for


class TestLegacyGreetingFallback:
    """Fallback contract: the hard-coded per-language lines only apply when
    the confirmed copy cannot be fetched (no token / API down)."""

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


class TestConfirmedWelcomeCopy:
    """FR-028: the opening line comes from the business API, verbatim."""

    @pytest.fixture(autouse=True)
    def _reset_cache(self):
        agent._WELCOME_COPY_CACHE.clear()
        yield
        agent._WELCOME_COPY_CACHE.clear()

    @pytest.fixture()
    def _copy_api(self, monkeypatch):
        """Point the spoken-copy endpoint at a canned response."""
        monkeypatch.setenv("MINNA_CORE_INTERNAL_TOKEN", "test-token")
        calls = {"count": 0}

        class _Response:
            status_code = 200

            def raise_for_status(self):
                pass

            def json(self):
                calls["count"] += 1
                return {"welcome_text": "你好，我是 Dr Minna 的 AI 分身。最近有什么事让你担心？"}

        class _Client:
            def __init__(self, *args, **kwargs):
                pass

            async def __aenter__(self):
                return self

            async def __aexit__(self, *exc):
                return False

            async def get(self, url, headers=None):
                assert headers == {"X-Internal-Token": "test-token"}
                return _Response()

        monkeypatch.setattr(agent.httpx, "AsyncClient", _Client)
        return calls

    async def test_welcome_copy_fetched_from_the_business_api(self, _copy_api):
        assert await fetch_welcome_copy() == "你好，我是 Dr Minna 的 AI 分身。最近有什么事让你担心？"
        assert _copy_api["count"] == 1

    async def test_welcome_copy_is_cached_for_the_process(self, _copy_api):
        await fetch_welcome_copy()
        await fetch_welcome_copy()
        assert _copy_api["count"] == 1  # one fetch per successful response

    @pytest.mark.parametrize("language", ["zh-CN", "yue", "en"])
    async def test_every_language_speaks_the_same_confirmed_copy(self, _copy_api, language):
        """FR-028 bullet 3: the free-voice opening is the SAME welcome copy."""
        assert await greeting_for(language) == "你好，我是 Dr Minna 的 AI 分身。最近有什么事让你担心？"

    @pytest.mark.parametrize("language", ["zh-CN", "yue", "en"])
    async def test_fetch_failure_degrades_to_the_legacy_line(self, monkeypatch, language):
        """An API outage must degrade, never silence: the legacy line speaks."""
        monkeypatch.setenv("MINNA_CORE_INTERNAL_TOKEN", "test-token")

        class _Broken:
            def __init__(self, *args, **kwargs):
                pass

            async def __aenter__(self):
                raise ConnectionError("api down")

            async def __aexit__(self, *exc):
                return False

        monkeypatch.setattr(agent.httpx, "AsyncClient", _Broken)
        assert await greeting_for(language) == GREETINGS[language]

    async def test_no_internal_token_falls_back_immediately(self, monkeypatch):
        """Without the internal token the fetch never happens (zero HTTP)."""
        monkeypatch.delenv("MINNA_CORE_INTERNAL_TOKEN", raising=False)
        assert await fetch_welcome_copy() is None
        assert await greeting_for("zh-CN") == GREETINGS["zh-CN"]


class TestGreetingDeliveryContract:
    """The greeting still rides the first client_media_ready event exactly
    once (greeting_sent latch in minna_voice), BEFORE any user turn, and it
    comes from ``greeting_for`` — the server copy with the legacy fallback."""

    def test_greeting_is_sourced_from_greeting_for_not_the_brain(self):
        import inspect

        source = inspect.getsource(agent)
        assert "greeting = await greeting_for(language)" in source
        assert "session.say(greeting" in source
