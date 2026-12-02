import asyncio
import base64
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


class FakeQwenRealtimeWebSocket:
    """Scripted DashScope Qwen-TTS Realtime server for protocol regression."""

    def __init__(self, events: list[dict]) -> None:
        self.sent: list[dict] = []
        self.inbox: asyncio.Queue[str] = asyncio.Queue()
        for event in events:
            self.inbox.put_nowait(json.dumps(event))
        self.closed = False

    async def send(self, payload: str) -> None:
        event = json.loads(payload)
        self.sent.append(event)
        if event.get("type") == "session.finish":
            self.inbox.put_nowait(json.dumps({"type": "session.finished"}))

    async def recv(self) -> str:
        return await self.inbox.get()

    async def close(self) -> None:
        self.closed = True


@pytest.mark.asyncio
async def test_minna_qwen_session_update_carries_official_params_only():
    """Realtime protocol: no speech_rate in session.update (server rejects unknown
    fields — root cause of session 2a1bf6fb), greeting session.created must be
    skipped and only session.updated confirms the session."""
    plugin = QwenTTSPlugin()
    await plugin.initialize(
        PluginConfig(plugin_name="tts.qwen", params={"voice": "Maia", "speech_rate": 1.15})
    )
    ws = FakeQwenRealtimeWebSocket(
        [
            {"type": "session.created"},
            {"type": "session.updated"},
        ]
    )
    await plugin._configure_session(ws, plugin.voice)
    session = ws.sent[0]["session"]
    assert session["voice"] == "Maia"
    assert "speech_rate" not in session
    assert session["response_format"] == "pcm"
    assert session["mode"] == "server_commit"
    assert session["sample_rate"] == plugin.sample_rate


@pytest.mark.asyncio
async def test_minna_qwen_session_rejection_raises_with_details():
    """A server error event in response to session.update must surface instead
    of synthesis starting against an unconfirmed/rejected session."""
    plugin = QwenTTSPlugin()
    await plugin.initialize(PluginConfig(plugin_name="tts.qwen", params={}))
    ws = FakeQwenRealtimeWebSocket(
        [
            {"type": "session.created"},
            {"type": "error", "code": "invalid_parameter", "message": "unknown field"},
        ]
    )
    with pytest.raises(RuntimeError, match="Qwen TTS session error"):
        await plugin._configure_session(ws, plugin.voice)


@pytest.mark.asyncio
async def test_minna_qwen_stream_decodes_deltas_and_finishes_session():
    """Full realtime turn: audio deltas decode to PCM chunks, the turn ends with
    an explicit session.finish (no abrupt disconnect) and a clean close."""
    plugin = QwenTTSPlugin()
    await plugin.initialize(
        PluginConfig(
            plugin_name="tts.qwen",
            params={
                "api_key": "dashscope-key",
                "voice": "Maia",
                "sample_rate": 16000,
                "target_sample_rate": 16000,
                "rechunk_samples": 2,
                "model": "qwen3-tts-flash-realtime",
            },
        )
    )
    pcm = np.array([100, -100, 300, -300], dtype=np.int16).tobytes()
    ws = FakeQwenRealtimeWebSocket([])

    async def fake_connect(url: str, **kwargs):
        return ws

    async def scripted_send(payload: str) -> None:
        event = json.loads(payload)
        ws.sent.append(event)
        if event["type"] == "session.update":
            ws.inbox.put_nowait(json.dumps({"type": "session.created"}))
            ws.inbox.put_nowait(json.dumps({"type": "session.updated"}))
        elif event["type"] == "input_text_buffer.commit":
            ws.inbox.put_nowait(
                json.dumps({"type": "response.audio.delta", "delta": base64.b64encode(pcm).decode()})
            )
            ws.inbox.put_nowait(json.dumps({"type": "response.audio.done"}))
            ws.inbox.put_nowait(json.dumps({"type": "response.done"}))
        elif event["type"] == "session.finish":
            ws.inbox.put_nowait(json.dumps({"type": "session.finished"}))

    ws.send = scripted_send  # type: ignore[method-assign]

    async def text_stream():
        yield "  你好  "

    with patch.dict(
        sys.modules,
        {"websockets": SimpleNamespace(connect=fake_connect)},
    ):
        chunks = [chunk async for chunk in plugin.synthesize_stream(text_stream())]

    assert [c.sample_rate for c in chunks] == [16000, 16000]
    np.testing.assert_allclose(
        np.frombuffer(chunks[0].data, dtype=np.float32), [100 / 32768, -100 / 32768], atol=1e-6
    )
    np.testing.assert_allclose(
        np.frombuffer(chunks[1].data, dtype=np.float32), [300 / 32768, -300 / 32768], atol=1e-6
    )
    sent_types = [event["type"] for event in ws.sent]
    assert sent_types[0] == "session.update"
    assert "input_text_buffer.append" in sent_types
    assert sent_types[-1] == "session.finish"
    assert ws.closed is True


@pytest.mark.asyncio
async def test_minna_qwen_bad_delta_aborts_turn_instead_of_silence(caplog):
    """A corrupt audio delta must abort the turn with a structured, allowlisted
    log line (minna_log tts_failed). Swallowing every delta produced zero audio
    and the robotic client-side speechSynthesis fallback (session 2a1bf6fb)."""
    import logging

    plugin = QwenTTSPlugin()
    await plugin.initialize(
        PluginConfig(
            plugin_name="tts.qwen",
            params={
                "api_key": "dashscope-key",
                "voice": "Maia",
                "sample_rate": 16000,
                "target_sample_rate": 16000,
                "rechunk_samples": 3200,
                "model": "qwen3-tts-flash-realtime",
            },
        )
    )
    ws = FakeQwenRealtimeWebSocket([])

    async def fake_connect(url: str, **kwargs):
        return ws

    async def scripted_send(payload: str) -> None:
        event = json.loads(payload)
        ws.sent.append(event)
        if event["type"] == "session.update":
            ws.inbox.put_nowait(json.dumps({"type": "session.created"}))
            ws.inbox.put_nowait(json.dumps({"type": "session.updated"}))
        elif event["type"] == "input_text_buffer.commit":
            ws.inbox.put_nowait(json.dumps({"type": "response.audio.delta", "delta": "!!!not-base64!!!"}))
            ws.inbox.put_nowait(json.dumps({"type": "response.audio.delta", "delta": ""}))
            ws.inbox.put_nowait(json.dumps({"type": "response.done"}))

    ws.send = scripted_send  # type: ignore[method-assign]

    async def text_stream():
        yield "你好"

    with (
        patch.dict(sys.modules, {"websockets": SimpleNamespace(connect=fake_connect)}),
        caplog.at_level(logging.ERROR, logger="inference.plugins.tts.qwen_tts_plugin"),
    ):
        with pytest.raises(RuntimeError, match="Qwen TTS decode failed"):
            async for _ in plugin.synthesize_stream(text_stream()):
                pass

    assert any("Qwen TTS decode failed" in record.message for record in caplog.records)


@pytest.mark.asyncio
async def test_minna_qwen_resamples_without_scipy():
    """Servers without scipy must still produce real audio: the resample
    fallback is plain numpy linear interpolation (no silent zero output)."""
    audio = np.sin(np.linspace(0.0, np.pi, 48)).astype(np.float32)  # 24k -> 16k
    with patch.dict(sys.modules, {"scipy": None, "scipy.signal": None}):
        resampled = QwenTTSPlugin._resample(audio, 24000, 16000)
    assert resampled.dtype == np.float32
    assert len(resampled) == 32  # round(48 * 16000 / 24000)
    # Continuous sine survives interpolation (no discontinuities / zeros).
    assert np.all(np.abs(np.diff(resampled)) < 0.2)
