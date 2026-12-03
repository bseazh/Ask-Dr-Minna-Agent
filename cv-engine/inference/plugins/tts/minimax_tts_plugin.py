import asyncio
import json
import logging
import os
import time
from math import gcd
from typing import AsyncIterator

import httpx
import numpy as np

from inference.core.types import AudioChunk, PluginConfig, TTSRequestConfig
from inference.plugins.tts.base import AudioRechunker, TTSPlugin

logger = logging.getLogger(__name__)

DEFAULT_MINIMAX_TTS_URL = "https://api.minimax.cn/v1/t2a_v2"
DEFAULT_MINIMAX_BIDI_WS_URL = "wss://api.minimax.cn/ws/v1/t2a_v2_bidi"
DEFAULT_MINIMAX_MODEL = "speech-2.8-hd"
# Spec 17: product-final zh-CN/en clone voice (Cantonese routes to
# minna_yue_clone01 via the session-level TTS voice pin).
DEFAULT_MINIMAX_VOICE = "minna_cn_clone03"

# Emotion tags accepted by t2a_v2 voice_setting (verified on cloned voices).
_MINIMAX_EMOTIONS = {"happy", "sad", "angry", "fearful", "disgusted", "surprised", "neutral"}

# Orchestrator sends BCP-47-ish codes ("zh", "en"); MiniMax wants boost tags.
_LANGUAGE_BOOST_MAP = {
    "zh": "Chinese",
    "zh-cn": "Chinese",
    "zh-yue": "Chinese,Yue",
    "yue": "Chinese,Yue",
    "en": "English",
}

# Strongly Cantonese-specific characters (never standard Mandarin phrasing);
# seeing any of them anchors the synthesis to the Cantonese pronunciation system.
_CANTONESE_MARKS = tuple("唔嘅咗喺哋嚟咁啲乜冇嗰嘢噉咩諗攞冧畀冚")

# Explicit language aliases accepted in TTSRequestConfig.language / character config.
_LANGUAGE_ALIASES = {
    "mandarin": "Chinese",
    "putonghua": "Chinese",
    "cantonese": "Chinese,Yue",
    "yue": "Chinese,Yue",
    "english": "English",
    "en": "English",
    "zh": "Chinese",
    "zh-cn": "Chinese",
    "zh-yue": "Chinese,Yue",
}


def _detect_language_boost(text: str, default: str) -> str:
    """Pick the language_boost tag from the text itself.

    Cantonese marks win first (they only appear in written Cantonese),
    then any CJK falls back to Mandarin, otherwise Latin text reads as English.
    """
    if any(mark in text for mark in _CANTONESE_MARKS):
        return "Chinese,Yue"
    if any("\u4e00" <= ch <= "\u9fff" for ch in text):
        return "Chinese"
    if any(ch.isascii() and ch.isalpha() for ch in text):
        return "English"
    return default


class MiniMaxTTSPlugin(TTSPlugin):
    """MiniMax T2A v2 REST plugin (cloned or preset voices).

    Synthesizes per text segment and streams fixed-size PCM chunks aligned
    with the shared audio pipeline (16 kHz mono Int16).
    """

    name = "tts.minimax"

    def __init__(self) -> None:
        self.api_key = ""
        self.base_url = DEFAULT_MINIMAX_TTS_URL
        self.bidi_ws_url = DEFAULT_MINIMAX_BIDI_WS_URL
        self.transport = "bidi"  # "bidi" (streaming, auto emotion) | "rest"
        self.model = DEFAULT_MINIMAX_MODEL
        self.voice = DEFAULT_MINIMAX_VOICE
        self.sample_rate = 16000
        self.language_boost = "Chinese"
        self.speech_rate = 1.0
        self.volume = 1.0
        self.pitch = 0
        self.emotion = ""
        self.emotion_intensity: int | None = None
        self.request_timeout = 60.0

    async def initialize(self, config: PluginConfig) -> None:
        params = config.params
        self.api_key = str(
            params.get("api_key") or os.environ.get("MINIMAX_API_KEY") or ""
        )
        self.base_url = str(
            params.get("base_url")
            or os.environ.get("MINIMAX_TTS_URL")
            or DEFAULT_MINIMAX_TTS_URL
        )
        self.bidi_ws_url = str(
            params.get("bidi_ws_url")
            or os.environ.get("MINIMAX_TTS_BIDI_WS_URL")
            or DEFAULT_MINIMAX_BIDI_WS_URL
        )
        self.transport = str(params.get("transport", self.transport)).strip().lower()
        if self.transport not in ("bidi", "rest"):
            self.transport = "bidi"
        self.model = str(params.get("model", self.model))
        self.voice = str(params.get("voice", self.voice))
        self.sample_rate = int(params.get("sample_rate", self.sample_rate))
        self.language_boost = str(params.get("language_boost", self.language_boost))
        self.speech_rate = float(params.get("speech_rate", self.speech_rate))
        self.volume = float(params.get("volume", self.volume))
        self.pitch = int(params.get("pitch", self.pitch))
        self.emotion = str(params.get("emotion", "")).strip().lower() or ""
        raw_intensity = params.get("emotion_intensity", None)
        self.emotion_intensity = (
            int(raw_intensity) if raw_intensity not in (None, "") else None
        )
        self.request_timeout = float(params.get("request_timeout", self.request_timeout))
        if not self.api_key:
            raise ValueError(
                "MiniMax TTS api_key is required (config api_key or MINIMAX_API_KEY)"
            )

    async def synthesize_stream(
        self,
        text_stream: AsyncIterator[str],
        request_config: TTSRequestConfig | None = None,
    ) -> AsyncIterator[AudioChunk]:
        model = (
            (request_config.model if request_config else "") or self.model
        ).strip()
        voice = ((request_config.voice if request_config else "") or self.voice).strip()
        if not voice:
            raise ValueError(
                "MiniMax TTS voice is required; use a cloned or preset voice ID."
            )

        # Per-session rate override (session.SpeechRate via gRPC); 0 keeps the
        # configured default. MiniMax accepts 0.5-2.0.
        speed = self.speech_rate
        if request_config is not None and request_config.speech_rate:
            try:
                speed = max(0.5, min(2.0, float(request_config.speech_rate)))
            except (TypeError, ValueError):
                logger.warning("Ignoring invalid speech_rate %r", request_config.speech_rate)

        # Explicit session language wins outright; auto-detect only runs when unset.
        pinned_boost = ""
        if request_config and request_config.language.strip():
            pinned_boost = _LANGUAGE_ALIASES.get(
                request_config.language.strip().lower(),
                request_config.language.strip(),
            )

        # Emotion: config defaults, overridable per request via speaking_style.
        # Accepted style formats: "happy", "happy:70", "neutral:30", "none" (clears).
        emotion, emotion_intensity = self.emotion, self.emotion_intensity
        style = (request_config.speaking_style if request_config else "").strip()
        if style:
            tag, _, raw_level = style.partition(":")
            tag = tag.strip().lower()
            if tag == "none":
                emotion, emotion_intensity = "", None
            elif tag in _MINIMAX_EMOTIONS:
                emotion = tag
                if raw_level.strip():
                    emotion_intensity = int(raw_level.strip())
            else:
                logger.warning("Unknown MiniMax emotion in speaking_style: %s", style)

        started_at = time.monotonic()
        first_chunk_logged = False

        def _log_first_chunk() -> None:
            # Safety log: voice id + time-to-first-audio only. Never the
            # synthesized text, never the api key (Spec 17 BE-2).
            nonlocal first_chunk_logged
            first_chunk_logged = True
            logger.info(
                "minimax_tts voice_id=%s transport=%s first_chunk_ms=%d",
                voice,
                self.transport,
                int((time.monotonic() - started_at) * 1000),
            )

        if self.transport == "bidi":
            async for audio in self._synthesize_bidi_stream(
                text_stream, model, voice, pinned_boost, emotion, emotion_intensity, speed
            ):
                if not first_chunk_logged:
                    _log_first_chunk()
                yield audio
            return

        rechunker = AudioRechunker(
            chunk_samples=3200,
            sample_rate=self.sample_rate,
        )

        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        # trust_env=False: api.minimax.cn is a domestic endpoint; local HTTP proxies
        # (VPN/TUN fake-IP) intermittently hijack the TLS handshake and break synthesis.
        async with httpx.AsyncClient(
            timeout=self.request_timeout, trust_env=False
        ) as client:
            async for text in text_stream:
                text = text.strip()
                if not text:
                    continue

                voice_setting = {
                    "voice_id": voice,
                    "speed": speed,
                    "vol": self.volume,
                    "pitch": self.pitch,
                }
                if emotion:
                    voice_setting["emotion"] = emotion
                if emotion_intensity is not None:
                    voice_setting["emotion_intensity"] = emotion_intensity
                payload = {
                    "model": model,
                    "text": text,
                    "stream": False,
                    "language_boost": pinned_boost
                    or _detect_language_boost(text, self.language_boost),
                    "voice_setting": voice_setting,
                    "audio_setting": {
                        "sample_rate": self.sample_rate,
                        "format": "pcm",
                        "channel": 1,
                    },
                }
                resp = await client.post(self.base_url, headers=headers, json=payload)
                body = resp.json()
                base_resp = body.get("base_resp", {})
                if base_resp.get("status_code") not in (0, None):
                    raise RuntimeError(
                        f"MiniMax TTS error {base_resp.get('status_code')}: "
                        f"{base_resp.get('status_msg')}"
                    )
                audio_hex = body.get("data", {}).get("audio") or ""
                if not audio_hex:
                    # Safety: log segment length only, never the text itself.
                    logger.warning(
                        "MiniMax TTS returned empty audio (text_len=%d)", len(text)
                    )
                    continue

                pcm = bytes.fromhex(audio_hex)
                audio = np.frombuffer(pcm, dtype=np.int16).astype(np.float32) / 32768.0
                for chunk in rechunker.feed(audio):
                    if chunk is not None and not first_chunk_logged:
                        _log_first_chunk()
                    yield chunk

        final_chunk = rechunker.flush()
        if final_chunk:
            if not first_chunk_logged:
                _log_first_chunk()
            yield final_chunk

    async def _synthesize_bidi_stream(
        self,
        text_stream,
        model: str,
        voice: str,
        pinned_boost: str,
        emotion: str,
        emotion_intensity,
        speed,
    ):
        """Bidirectional streaming transport (/ws/v1/t2a_v2_bidi).

        Text goes out at any granularity; the server buffers sentences and
        streams audio back (hex PCM inside task_continued events). When no
        emotion is pinned the field is omitted and speech-2.8 picks the most
        natural emotion per sentence from the text itself; language_boost
        falls back to "auto" the same way.
        """
        import websockets

        headers = {"Authorization": f"Bearer {self.api_key}"}
        ws = None
        # Rapid successive connects occasionally get reset by the server;
        # retry with backoff instead of failing the whole utterance.
        for attempt in range(3):
            try:
                try:
                    ws = await websockets.connect(
                        self.bidi_ws_url, additional_headers=headers
                    )
                except TypeError:
                    ws = await websockets.connect(
                        self.bidi_ws_url, extra_headers=headers
                    )
                break
            except Exception as exc:
                if attempt == 2:
                    raise
                logger.warning(
                    "MiniMax bidi connect failed (attempt %d): %s", attempt + 1, exc
                )
                await asyncio.sleep(0.6 * (attempt + 1))
        assert ws is not None

        rechunker = AudioRechunker(
            chunk_samples=3200,
            sample_rate=self.sample_rate,
        )
        audio_q: asyncio.Queue = asyncio.Queue()
        started = asyncio.Event()

        async def reader() -> None:
            try:
                while True:
                    msg = await ws.recv()
                    if isinstance(msg, bytes):
                        continue
                    event = json.loads(msg)
                    ev = event.get("event", "")
                    status = (event.get("base_resp") or {}).get("status_code")
                    if status == 2205:
                        # Soft failure: too much queued text; keep the session.
                        logger.warning("MiniMax bidi 2205 backpressure")
                        continue
                    if status not in (0, None):
                        await audio_q.put(
                            RuntimeError(
                                f"MiniMax bidi error {status}: "
                                f"{(event.get('base_resp') or {}).get('status_msg')}"
                            )
                        )
                        return
                    if ev == "task_started":
                        started.set()
                    elif ev == "task_continued":
                        audio_hex = (event.get("data") or {}).get("audio") or ""
                        if audio_hex:
                            await audio_q.put(bytes.fromhex(audio_hex))
                    elif ev == "task_finished":
                        await audio_q.put(None)
                        return
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                await audio_q.put(exc)

        async def sender() -> None:
            await asyncio.wait_for(started.wait(), timeout=15)
            async for text in text_stream:
                text = text.strip()
                if not text:
                    continue
                await ws.send(json.dumps({"event": "task_continue", "text": text}))
            await ws.send(json.dumps({"event": "task_finish"}))

        reader_task = asyncio.create_task(reader())
        # The server greets with connected_success on connect; the reader task
        # consumes it, so task_start can be sent immediately (WS ordering).
        try:
            voice_setting = {
                "voice_id": voice,
                "speed": speed,
                "vol": self.volume,
                "pitch": self.pitch,
            }
            # Omitted emotion lets speech-2.8 pick the most natural one per
            # sentence from the text; language_boost "auto" does the same.
            if emotion:
                voice_setting["emotion"] = emotion
            if emotion_intensity is not None:
                voice_setting["emotion_intensity"] = emotion_intensity
            await ws.send(
                json.dumps(
                    {
                        "event": "task_start",
                        "model": model,
                        "voice_setting": voice_setting,
                        "audio_setting": {
                            "sample_rate": self.sample_rate,
                            "format": "pcm",
                            "channel": 1,
                        },
                        "language_boost": pinned_boost or "auto",
                    }
                )
            )
        except Exception:
            reader_task.cancel()
            await ws.close()
            raise

        sender_task = asyncio.create_task(sender())
        try:
            while True:
                item = await audio_q.get()
                if item is None:
                    break
                if isinstance(item, Exception):
                    raise item
                audio = np.frombuffer(item, dtype=np.int16).astype(np.float32) / 32768.0
                for chunk in rechunker.feed(audio):
                    yield chunk
            if not sender_task.done():
                sender_task.cancel()
            try:
                await sender_task
            except asyncio.CancelledError:
                pass
            final_chunk = rechunker.flush()
            if final_chunk:
                yield final_chunk
        finally:
            if not reader_task.done():
                reader_task.cancel()
                try:
                    await reader_task
                except asyncio.CancelledError:
                    pass
            await ws.close()

    async def shutdown(self) -> None:
        return None
