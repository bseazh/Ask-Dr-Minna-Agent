"""Spec 17 BE-2/BE-4: MiniMax TTS plugin voice routing + safety logging.

Covers the dual clone-voice contract (request_config.voice wins, default is
minna_cn_clone03), the speech-rate pass-through and the zero-plaintext safety
log (voice_id + first_chunk_ms only, never the synthesized text).
"""
import asyncio
import logging
from unittest.mock import patch

import pytest

from inference.core.types import TTSRequestConfig
from inference.plugins.tts.minimax_tts_plugin import (
    DEFAULT_MINIMAX_VOICE,
    MiniMaxTTSPlugin,
)

SAMPLE_TEXT = "这句原文绝不能出现在任何日志里"


class _FakeResponse:
    def __init__(self, body: dict) -> None:
        self._body = body

    def json(self) -> dict:
        return self._body


class _FakeMiniMaxClient:
    """REST-transport stand-in recording every request payload."""

    requests: list[dict] = []
    body: dict = {"data": {"audio": "0000ff00"}, "base_resp": {"status_code": 0}}

    def __init__(self, *args, **kwargs) -> None:
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc) -> bool:
        return False

    async def post(self, url, headers=None, json=None):
        type(self).requests.append(json)
        return _FakeResponse(type(self).body)


async def _text_stream(text: str = SAMPLE_TEXT):
    yield text


def _rest_plugin() -> MiniMaxTTSPlugin:
    plugin = MiniMaxTTSPlugin()
    plugin.api_key = "test-key-not-a-real-credential"
    plugin.transport = "rest"
    return plugin


async def _collect(plugin, config=None):
    chunks = []
    async for chunk in plugin.synthesize_stream(_text_stream(), config):
        chunks.append(chunk)
    return chunks


@pytest.fixture()
def fake_client():
    _FakeMiniMaxClient.requests = []
    with patch(
        "inference.plugins.tts.minimax_tts_plugin.httpx.AsyncClient",
        _FakeMiniMaxClient,
    ):
        yield _FakeMiniMaxClient


def test_default_voice_is_cn_clone03():
    assert DEFAULT_MINIMAX_VOICE == "minna_cn_clone03"
    assert MiniMaxTTSPlugin().voice == "minna_cn_clone03"


@pytest.mark.asyncio
async def test_request_config_voice_routes_payload(fake_client):
    """Spec 17: the per-session tts_voice (gRPC TTSRequestConfig.voice) wins."""
    plugin = _rest_plugin()
    await _collect(plugin, TTSRequestConfig(voice="minna_yue_clone01"))
    payload = fake_client.requests[0]
    assert payload["voice_setting"]["voice_id"] == "minna_yue_clone01"


@pytest.mark.asyncio
async def test_missing_voice_is_rejected(fake_client):
    plugin = _rest_plugin()
    plugin.voice = ""
    with pytest.raises(ValueError):
        await _collect(plugin, TTSRequestConfig(voice=""))


@pytest.mark.asyncio
async def test_speech_rate_default_and_override(fake_client):
    plugin = _rest_plugin()
    plugin.speech_rate = 1.0
    await _collect(plugin, TTSRequestConfig(voice="minna_cn_clone03"))
    assert fake_client.requests[0]["voice_setting"]["speed"] == 1.0

    fake_client.requests = []
    await _collect(plugin, TTSRequestConfig(voice="minna_cn_clone03", speech_rate=1.1))
    assert fake_client.requests[0]["voice_setting"]["speed"] == pytest.approx(1.1)


@pytest.mark.asyncio
async def test_first_chunk_log_carries_voice_only(fake_client, caplog):
    """Safety redline: the synthesis log has voice_id/transport/first_chunk_ms
    and never the synthesized text or the api key."""
    caplog.set_level(logging.INFO, logger="inference.plugins.tts.minimax_tts_plugin")
    plugin = _rest_plugin()
    await _collect(plugin, TTSRequestConfig(voice="minna_cn_clone03"))
    hits = [r.message for r in caplog.records if "minimax_tts voice_id=" in r.message]
    assert hits, "expected the first-chunk safety log line"
    line = hits[0]
    assert "voice_id=minna_cn_clone03" in line
    assert "first_chunk_ms=" in line
    assert SAMPLE_TEXT not in line
    assert "test-key" not in line


@pytest.mark.asyncio
async def test_empty_audio_warning_has_no_text(fake_client, caplog):
    caplog.set_level(logging.WARNING, logger="inference.plugins.tts.minimax_tts_plugin")
    fake_client.body = {"base_resp": {"status_code": 0}}
    plugin = _rest_plugin()
    chunks = await _collect(plugin, TTSRequestConfig(voice="minna_cn_clone03"))
    assert chunks == []
    hits = [r.getMessage() for r in caplog.records if "text_len=" in r.getMessage()]
    assert hits, "expected the empty-audio warning with length only"
    assert SAMPLE_TEXT not in hits[0]
