import asyncio
import json
import sys
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
import pytest

from inference.core.types import PluginConfig, TTSRequestConfig
from inference.plugins.tts.qwen_tts_plugin import QwenTTSPlugin


class FakeCosyVoiceWebSocket:
    def __init__(self) -> None:
        self.sent: list[dict] = []
        self.messages: asyncio.Queue[str | bytes] = asyncio.Queue()
        self.closed = False

    async def send(self, payload: str) -> None:
        event = json.loads(payload)
        self.sent.append(event)
        action = event.get("header", {}).get("action")
        if action == "run-task":
            await self.messages.put(json.dumps({"header": {"event": "task-started"}}))
        if action == "finish-task":
            pcm = np.array([0, 32767], dtype=np.int16).tobytes()
            await self.messages.put(pcm)
            await self.messages.put(
                json.dumps({"header": {"event": "task-finished"}})
            )

    async def recv(self) -> str | bytes:
        return await self.messages.get()

    async def close(self) -> None:
        self.closed = True


class FakeWebSockets:
    def __init__(self) -> None:
        self.ws = FakeCosyVoiceWebSocket()
        self.connect_url = ""
        self.connect_headers: dict[str, str] = {}

    async def connect(self, url: str, **kwargs):
        self.connect_url = url
        self.connect_headers = kwargs.get("additional_headers") or kwargs.get(
            "extra_headers",
            {},
        )
        return self.ws


@pytest.mark.asyncio
async def test_cosyvoice_model_uses_task_protocol():
    plugin = QwenTTSPlugin()
    await plugin.initialize(
        PluginConfig(
            plugin_name="tts.qwen",
            params={
                "api_key": "dashscope-key",
                "model": "qwen3-tts-flash-realtime",
                "voice": "configured-voice",
                "sample_rate": 16000,
                "target_sample_rate": 16000,
                "rechunk_samples": 2,
                "cosyvoice_ws_url": "wss://cosy.example.com/api-ws/v1/inference",
            },
        )
    )
    fake_websockets = FakeWebSockets()

    async def text_stream():
        yield "  hello  "

    with patch.dict(
        sys.modules,
        {"websockets": SimpleNamespace(connect=fake_websockets.connect)},
    ):
        chunks = [
            chunk
            async for chunk in plugin.synthesize_stream(
                text_stream(),
                TTSRequestConfig(model="cosyvoice-v3.5-flash", voice="request-voice"),
            )
        ]

    assert fake_websockets.connect_url == "wss://cosy.example.com/api-ws/v1/inference"
    assert fake_websockets.connect_headers == {"Authorization": "Bearer dashscope-key"}
    assert fake_websockets.ws.closed is True
    assert [event["header"]["action"] for event in fake_websockets.ws.sent] == [
        "run-task",
        "continue-task",
        "finish-task",
    ]
    run_payload = fake_websockets.ws.sent[0]["payload"]
    assert run_payload["model"] == "cosyvoice-v3.5-flash"
    assert run_payload["parameters"]["voice"] == "request-voice"
    assert run_payload["parameters"]["format"] == "pcm"
    assert fake_websockets.ws.sent[1]["payload"]["input"]["text"] == "hello"

    assert len(chunks) == 1
    assert chunks[0].sample_rate == 16000
    np.testing.assert_allclose(
        np.frombuffer(chunks[0].data, dtype=np.float32),
        np.array([0.0, 32767 / 32768], dtype=np.float32),
    )


@pytest.mark.asyncio
@pytest.mark.parametrize('rate', [0.49, 2.01, float('nan')])
async def test_minna_speech_rate_rejects_invalid_configuration(rate):
    """TC-V: Reject unsupported rates before opening a provider connection."""
    plugin = QwenTTSPlugin()
    with pytest.raises(ValueError, match='speech_rate'):
        await plugin.initialize(PluginConfig(plugin_name='tts.qwen', params={'speech_rate': rate}))


@pytest.mark.asyncio
async def test_minna_qwen_session_transmits_configured_voice_and_rate():
    """TC-V: Keep the configured speaking rate on the Qwen wire protocol."""
    plugin = QwenTTSPlugin()
    await plugin.initialize(PluginConfig(plugin_name='tts.qwen', params={'voice': 'Maia', 'speech_rate': 1.15}))
    ws = FakeCosyVoiceWebSocket()
    await ws.messages.put(json.dumps({'type': 'session.updated'}))
    await plugin._configure_session(ws, plugin.voice)
    assert ws.sent[0]['session']['voice'] == 'Maia'
    assert ws.sent[0]['session']['speech_rate'] == 1.15
