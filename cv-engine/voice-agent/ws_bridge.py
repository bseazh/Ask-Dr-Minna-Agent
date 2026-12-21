"""Bidirectional WebSocket bridge between voice-agent and Go server /ws/agent/{session_id}.

Frontend (useLiveKitVoice.ts) stays untouched and connects to /ws/chat/{session_id}.
Go server relays:
  - agent -> browser: transcript (speaker=user|assistant, text, is_final),
                      avatar_status (processing|speaking|idle),
                      error (message)
  - browser -> agent: client_media_ready, interrupt, text_input
"""
from __future__ import annotations

import asyncio
import base64
import json
import logging
import os
from typing import Awaitable, Callable

import websockets

logger = logging.getLogger("voice-agent.ws-bridge")


def build_agent_ws_url(session_id: str, base_url: str | None = None) -> str:
    raw = (base_url or os.getenv("MINNA_SERVER_WS_URL", "ws://127.0.0.1:18080")).rstrip("/")
    if raw.startswith("http://"):
        raw = "ws://" + raw[len("http://"):]
    elif raw.startswith("https://"):
        raw = "wss://" + raw[len("https://"):]
    return f"{raw}/ws/agent/{session_id}"


def format_transcript_event(speaker: str, text: str, is_final: bool) -> dict:
    return {
        "type": "transcript",
        "speaker": "assistant" if speaker == "assistant" else "user",
        "text": (text or "").strip(),
        "is_final": bool(is_final),
    }


def format_avatar_status_event(status: str) -> dict:
    if status not in ("processing", "speaking", "idle"):
        status = "idle"
    return {
        "type": "avatar_status",
        "status": status,
    }


def map_agent_state_to_avatar_status(agent_state: str) -> str:
    state = (agent_state or "").strip().lower()
    if state in ("thinking", "processing"):
        return "processing"
    if state == "speaking":
        return "speaking"
    return "idle"


class ServerWSBridge:
    """Persistent WS client connecting a voice-agent room to Go server."""

    def __init__(
        self,
        session_id: str,
        *,
        server_ws_url: str | None = None,
        internal_token: str | None = None,
        on_client_event: Callable[[dict], Awaitable[None]] | None = None,
    ) -> None:
        self.session_id = session_id
        self.url = build_agent_ws_url(session_id, server_ws_url)
        self.internal_token = (
            internal_token
            if internal_token is not None
            else os.getenv("MINNA_INTERNAL_TOKEN", "")
        )
        self.on_client_event = on_client_event
        self._ws = None
        self._closed = False
        self._send_queue: asyncio.Queue[dict] = asyncio.Queue(maxsize=1024)
        self._runner_task: asyncio.Task | None = None

    async def start(self) -> None:
        if self._runner_task is None:
            self._runner_task = asyncio.create_task(self._run_loop())

    async def aclose(self) -> None:
        self._closed = True
        if self._runner_task is not None and not self._runner_task.done():
            self._runner_task.cancel()
            await asyncio.gather(self._runner_task, return_exceptions=True)
        self._runner_task = None
        if self._ws is not None:
            try:
                await self._ws.close()
            except Exception:
                pass
            self._ws = None

    def send_nowait(self, payload: dict) -> None:
        if self._closed:
            return
        try:
            self._send_queue.put_nowait(payload)
        except asyncio.QueueFull:
            logger.warning("ws_bridge send queue full for session %s; dropping", self.session_id)

    def send_transcript(self, speaker: str, text: str, is_final: bool) -> None:
        cleaned = (text or "").strip()
        if not cleaned and not (is_final and speaker == "assistant"):
            return
        self.send_nowait(format_transcript_event(speaker, cleaned, is_final))

    def send_avatar_status(self, status: str) -> None:
        self.send_nowait(format_avatar_status_event(status))

    def send_error(self, message: str) -> None:
        self.send_nowait({"type": "error", "message": message})

    def send_baidu_xiling_audio(
        self,
        request_id: str,
        pcm_bytes: bytes,
        first: bool,
        last: bool,
        turn_seq: int = 0,
    ) -> None:
        """Relay lossless native 16kHz PCM16 directly to Baidu Xiling iframe."""
        self.send_nowait(
            {
                "type": "baidu_xiling_audio",
                "request_id": request_id,
                "audio": base64.b64encode(pcm_bytes).decode("ascii") if pcm_bytes else "",
                "first": bool(first),
                "last": bool(last),
                "turn_seq": int(turn_seq),
            }
        )

    async def _run_loop(self) -> None:
        headers = {}
        if self.internal_token:
            headers["X-Minna-Internal-Token"] = self.internal_token
        backoff = 0.5
        while not self._closed:
            try:
                connect_kwargs = {"proxy": None, "close_timeout": 1.0}
                if headers:
                    connect_kwargs["additional_headers"] = headers
                try:
                    ws = await asyncio.wait_for(
                        websockets.connect(self.url, **connect_kwargs),
                        timeout=5.0,
                    )
                except TypeError:
                    legacy_kwargs = {}
                    if headers:
                        legacy_kwargs["extra_headers"] = headers
                    ws = await asyncio.wait_for(
                        websockets.connect(self.url, **legacy_kwargs),
                        timeout=5.0,
                    )
                self._ws = ws
                backoff = 0.5
                logger.info("ws_bridge connected session=%s", self.session_id)
                sender = asyncio.create_task(self._sender(ws))
                receiver = asyncio.create_task(self._receiver(ws))
                done, pending = await asyncio.wait(
                    {sender, receiver}, return_when=asyncio.FIRST_COMPLETED
                )
                for task in pending:
                    task.cancel()
                await asyncio.gather(*pending, return_exceptions=True)
                for task in done:
                    if not task.cancelled() and task.exception() is not None:
                        logger.warning(
                            "ws_bridge loop ended session=%s err=%s",
                            self.session_id,
                            type(task.exception()).__name__,
                        )
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.warning(
                    "ws_bridge connect failed session=%s err=%s",
                    self.session_id,
                    type(exc).__name__,
                )
            finally:
                if self._ws is not None:
                    try:
                        await self._ws.close()
                    except Exception:
                        pass
                    self._ws = None
            if not self._closed:
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, 5.0)

    async def _sender(self, ws) -> None:
        while not self._closed:
            payload = await self._send_queue.get()
            await ws.send(json.dumps(payload, ensure_ascii=False))

    async def _receiver(self, ws) -> None:
        async for raw in ws:
            if isinstance(raw, bytes):
                continue
            try:
                event = json.loads(raw)
            except ValueError:
                continue
            if not isinstance(event, dict):
                continue
            if self.on_client_event is not None:
                try:
                    await self.on_client_event(event)
                except Exception as exc:
                    logger.warning(
                        "ws_bridge client event handler error session=%s err=%s",
                        self.session_id,
                        type(exc).__name__,
                    )
