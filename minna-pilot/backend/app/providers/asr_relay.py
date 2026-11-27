"""Browser-direct ASR relay: browser mic PCM ↔ DashScope qwen3-asr-flash-realtime.

The direct avatar variant renders lips with the Anam engine but takes user
speech from the same 百炼 ASR the SFU version uses in production (zh/yue
proven). The API key stays server-side; the browser only ever talks to this
relay over our own domain.
"""

from __future__ import annotations

import asyncio
import base64
import json

import websockets

DASH_ASR_WS = (
    "wss://dashscope.aliyuncs.com/api-ws/v1/realtime?model=qwen3-asr-flash-realtime"
)


class AsrRelaySession:
    """One browser WS connection = one relay session against DashScope."""

    def __init__(self, api_key: str, silence_ms: int = 1000) -> None:
        self.api_key = api_key
        self.silence_ms = silence_ms
        self.dash = None

    async def open_dash(self) -> None:
        import sys
        try:
            self.dash = await websockets.connect(
                DASH_ASR_WS,
                additional_headers={"Authorization": f"Bearer {self.api_key}"},
                max_size=None,
            )
        except TypeError:
            self.dash = await websockets.connect(
                DASH_ASR_WS,
                extra_headers={"Authorization": f"Bearer {self.api_key}"},
                max_size=None,
            )
        print("[asr-relay] dash opened, sending session.update", flush=True)
        await self.dash.send(
            json.dumps(
                {
                    "type": "session.update",
                    "event_id": "session",
                    "session": {
                        "input_audio_format": "pcm",
                        "sample_rate": 16000,
                        "input_audio_transcription": {},
                        "turn_detection": {
                            "type": "server_vad",
                            "threshold": 0.5,
                            "silence_duration_ms": self.silence_ms,
                        },
                    },
                }
            )
        )

    async def feed_audio(self, pcm_bytes: bytes) -> None:
        b64 = base64.b64encode(pcm_bytes).decode("ascii")
        await self.dash.send(
            json.dumps({"type": "input_audio_buffer.append", "event_id": "a", "audio": b64})
        )

    async def recv_event(self, timeout: float) -> dict | None:
        raw = await asyncio.wait_for(self.dash.recv(), timeout=timeout)
        try:
            event = json.loads(raw)
            import sys
            et = event.get("type", "")
            if et != "conversation.item.input_audio_transcription.text":
                print(f"[asr-relay] dash event: {et}", file=sys.stderr, flush=True)
            return event
        except Exception as e:
            print(f"[asr-relay] dash parse error: {e}", file=sys.stderr, flush=True)
            return None

    async def close(self) -> None:
        if self.dash is not None:
            try:
                await self.dash.close()
            except Exception:
                pass
            self.dash = None
