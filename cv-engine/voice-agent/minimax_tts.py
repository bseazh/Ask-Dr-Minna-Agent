"""MiniMax bidi streaming TTS (t2a_v2_bidi) for Minna voice-agent.

Ported from phone/persona-voice services/agent/minimax_tts.py:
- ONE bidi WebSocket + one synthesis session per call, reused across turns.
- task_start / task_continue / task_flush / task_cancel / task_finish.
- Dual clone voice routing by session language:
  yue -> minna_yue_clone01; zh-CN / en / default -> minna_cn_clone03.
- Model defaults to speech-2.8-hd; REST round-trips are forbidden.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import time
import uuid

import websockets
from livekit.agents import APIConnectionError, DEFAULT_API_CONNECT_OPTIONS, tts

logger = logging.getLogger("minimax-tts")

_SENTENCE_SPLIT = re.compile(r"[。！？!?\n]")

DEFAULT_BIDI_WS_URL = "wss://api.minimax.cn/ws/v1/t2a_v2_bidi"
DEFAULT_MODEL = "speech-2.8-hd"

VOICE_CN = "minna_cn_clone03"
VOICE_YUE = "minna_yue_clone01"

_BACKPRESSURE_STATUS = 2205
_RATE_LIMIT_STATUS = 1002
_SEND_RETRY_MAX = 3
_SEND_RETRY_BACKOFF_S = 1.0
_START_RETRY_MAX = 2

_SEND_MODES = ("sentence", "debounce", "throttle")
_DEFAULT_DEBOUNCE_MS = 700
_DEFAULT_THROTTLE_MS = 2500
_DEFAULT_MAX_PENDING_CHARS = 400
_FIRST_SENTENCE_MIN_CHARS = 6


def normalize_language(language: str | None) -> str:
    raw = (language or "").strip().lower()
    if raw in ("yue", "zh-hk", "zh_hk", "cantonese"):
        return "yue"
    if raw in ("en", "en-us", "en_us", "en-gb", "english"):
        return "en"
    return "zh-CN"


def route_voice_id(language: str | None) -> str:
    """Route MiniMax clone voice strictly by session language."""
    norm = normalize_language(language)
    if norm == "yue":
        return os.getenv("MINIMAX_VOICE_YUE", VOICE_YUE)
    return os.getenv("MINIMAX_VOICE_CN", VOICE_CN)


def language_boost_for(language: str | None) -> str:
    norm = normalize_language(language)
    if norm == "yue":
        return "Chinese,Yue"
    if norm == "en":
        return "English"
    return os.getenv("MINIMAX_TTS_LANG_BOOST", "Chinese")


def _send_mode() -> str:
    mode = os.getenv("MINIMAX_TTS_SEND_MODE", "sentence").strip().lower()
    if mode not in _SEND_MODES:
        raise ValueError(f"MINIMAX_TTS_SEND_MODE must be one of {_SEND_MODES}")
    return mode


def _env_ms(name: str, default: int) -> int:
    try:
        return max(150, int(os.getenv(name, str(default))))
    except ValueError:
        return default


class _SendPolicy:
    """Decides when buffered LLM text becomes a task_continue event."""

    def __init__(self) -> None:
        self.mode = _send_mode()
        self.debounce_ms = _env_ms("MINIMAX_TTS_DEBOUNCE_MS", _DEFAULT_DEBOUNCE_MS)
        self.throttle_ms = _env_ms("MINIMAX_TTS_THROTTLE_MS", _DEFAULT_THROTTLE_MS)
        self.max_pending_chars = _env_ms("MINIMAX_TTS_MAX_PENDING_CHARS", _DEFAULT_MAX_PENDING_CHARS)
        self.first_flush_done = False
        self._next_allowed_at = 0.0

    def leading_sentence_ready(self, batch: str) -> bool:
        return (
            not self.first_flush_done
            and len(batch) >= _FIRST_SENTENCE_MIN_CHARS
            and bool(_SENTENCE_SPLIT.search(batch))
        )

    def wait_seconds(self, pending: str) -> float | None:
        if self.mode == "sentence" or not pending:
            return None
        now = time.monotonic()
        if self.mode == "debounce":
            return 0.01
        if self.mode == "throttle":
            return max(0.05, self._next_allowed_at - now)
        return None

    def throttle_ready(self, pending: str) -> bool:
        if self.mode != "throttle":
            return False
        now = time.monotonic()
        if now < self._next_allowed_at:
            return False
        self._next_allowed_at = now + self.throttle_ms / 1000
        return bool(pending.strip())

    def overflow(self, pending: str) -> bool:
        return len(pending) >= self.max_pending_chars


def _rate_limit() -> float:
    raw = os.getenv("MINIMAX_TTS_SPEED", "1.0")
    try:
        value = float(raw)
    except ValueError:
        return 1.0
    return max(0.5, min(2.0, value))


_BAIDU_PCM_CHUNK_TARGET_BYTES = 24000  # 0.75s @ 16kHz PCM16 (even, <= 48000B Baidu limit)
_BAIDU_PCM_CHUNK_MAX_BYTES = 48000


def _apply_tail_fadeout(pcm: bytes, fade_samples: int = 320) -> bytes:
    """Apply a 20ms linear fade-out at the end of PCM16 to prevent end-of-turn pops."""
    total_samples = len(pcm) // 2
    if total_samples == 0:
        return pcm
    n = min(fade_samples, total_samples)
    buf = bytearray(pcm[: total_samples * 2])
    start = total_samples - n
    for i in range(n):
        idx = (start + i) * 2
        sample = int.from_bytes(buf[idx : idx + 2], "little", signed=True)
        scale = (n - 1 - i) / max(1, n)
        faded = max(-32768, min(32767, int(sample * scale)))
        buf[idx : idx + 2] = faded.to_bytes(2, "little", signed=True)
    return bytes(buf)


class _CountingEmitter:
    def __init__(self, inner, *, request_id: str = "", on_pcm_chunk=None) -> None:
        self._inner = inner
        self._request_id = request_id
        self._on_pcm_chunk = on_pcm_chunk
        self._sent_first = False
        self._pcm_buf = bytearray()
        self.pushed = 0
        self.bytes = 0

    def initialize(self, **kwargs) -> None:
        self._inner.initialize(**kwargs)

    def start_segment(self, segment_id=None) -> None:
        self._inner.start_segment(segment_id=segment_id)

    def push(self, frame: bytes) -> None:
        self.pushed += 1
        self.bytes += len(frame)
        self._inner.push(frame)
        if self._on_pcm_chunk is not None and frame:
            self._pcm_buf.extend(frame)
            # Keep at least one non-empty even chunk in _pcm_buf so finish()
            # always sends the final chunk with last=True and real PCM bytes
            # (matching Go orchestrator.runRelaySpeechAudio).
            while len(self._pcm_buf) >= _BAIDU_PCM_CHUNK_TARGET_BYTES + 2:
                chunk = bytes(self._pcm_buf[:_BAIDU_PCM_CHUNK_TARGET_BYTES])
                del self._pcm_buf[:_BAIDU_PCM_CHUNK_TARGET_BYTES]
                self._on_pcm_chunk(self._request_id, chunk, not self._sent_first, False)
                self._sent_first = True

    def finish(self) -> None:
        if self._on_pcm_chunk is None:
            return
        even_len = len(self._pcm_buf) - (len(self._pcm_buf) % 2)
        if even_len > 0:
            tail = bytes(self._pcm_buf[:even_len])
            self._pcm_buf.clear()
            offset = 0
            while offset < len(tail):
                end = min(offset + _BAIDU_PCM_CHUNK_MAX_BYTES, len(tail))
                is_last = end >= len(tail)
                part = tail[offset:end]
                if is_last:
                    part = _apply_tail_fadeout(part)
                self._on_pcm_chunk(self._request_id, part, not self._sent_first, is_last)
                self._sent_first = True
                offset = end
            self._sent_first = False
        elif self._sent_first:
            self._on_pcm_chunk(self._request_id, b"", False, True)
            self._sent_first = False

    def end_segment(self) -> None:
        self.finish()
        self._inner.end_segment()


class _SuppressTimeout:
    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return isinstance(exc, asyncio.TimeoutError)


class SharedSession:
    """One bidi WS + one synthesis session per call, reused across turns."""

    def __init__(self, engine: "MinimaxTTS") -> None:
        self._engine = engine
        self._ws = None
        self._reader = None
        self._started = asyncio.Event()
        self._flushed = asyncio.Event()
        self._canceled = asyncio.Event()
        self._dead = None
        self._rate_limited = False
        self._sink = None
        self._lock = asyncio.Lock()

    @property
    def open(self) -> bool:
        return self._ws is not None and self._dead is None

    async def ensure(self) -> None:
        async with self._lock:
            if self.open:
                return
            if self._ws is not None:
                await self._teardown_ws()
            headers = {"Authorization": f"Bearer {self._engine._api_key()}"}
            connect_started = time.monotonic()
            self._ws = await _connect(
                self._engine.ws_url,
                headers,
                self._engine.connect_timeout,
                self._engine.close_timeout,
            )
            self._engine._emit(
                "tts_connect_ms",
                ms=round((time.monotonic() - connect_started) * 1000, 1),
            )
            self._started = asyncio.Event()
            self._flushed = asyncio.Event()
            self._canceled = asyncio.Event()
            self._dead = None
            self._rate_limited = False
            self._reader = asyncio.create_task(self._read_ws())
            for attempt in range(_START_RETRY_MAX + 1):
                self._started.clear()
                if self._rate_limited:
                    self._rate_limited = False
                    await asyncio.sleep(_SEND_RETRY_BACKOFF_S * (attempt + 1) * 2)
                await self._ws.send(json.dumps(self._engine._task_start_payload()))
                try:
                    await asyncio.wait_for(self._started.wait(), timeout=6)
                    return
                except asyncio.TimeoutError:
                    if attempt == _START_RETRY_MAX:
                        raise
                    if not self._rate_limited and self._dead is not None:
                        raise

    async def _read_ws(self) -> None:
        try:
            while True:
                raw = await self._ws.recv()
                if isinstance(raw, bytes):
                    continue
                event = json.loads(raw)
                status = (event.get("base_resp") or {}).get("status_code")
                if status == _BACKPRESSURE_STATUS:
                    logger.warning("minimax tts backpressure (2205); continuing")
                    continue
                if status == _RATE_LIMIT_STATUS:
                    logger.warning("minimax tts rate limited (1002); backoff+resend")
                    self._rate_limited = True
                    continue
                if status not in (0, None):
                    self._dead = RuntimeError(
                        f"minimax tts error {status}: "
                        f"{(event.get('base_resp') or {}).get('status_msg')}"
                    )
                    return
                name = event.get("event", "")
                if name == "task_started":
                    self._started.set()
                elif name == "task_continued":
                    audio_hex = (event.get("data") or {}).get("audio") or ""
                    if audio_hex and self._sink is not None:
                        self._sink.push(bytes.fromhex(audio_hex))
                elif name == "task_flushed":
                    self._flushed.set()
                elif name == "task_canceled":
                    self._canceled.set()
                elif name == "task_finished":
                    await self._teardown_ws()
                    return
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            if self._dead is None:
                self._dead = exc

    async def _teardown_ws(self) -> None:
        if self._reader is not None and not self._reader.done():
            self._reader.cancel()
            await asyncio.gather(self._reader, return_exceptions=True)
        self._reader = None
        if self._ws is not None:
            _close_in_background(self._ws)
            self._ws = None

    def set_sink(self, sink) -> None:
        self._sink = sink

    async def continue_text(self, text: str) -> None:
        for attempt in range(_SEND_RETRY_MAX + 1):
            if self._dead is not None or self._ws is None:
                await self.ensure()
            if self._rate_limited:
                self._rate_limited = False
                self._engine._emit(
                    "tts_rate_limit_backoff_s",
                    s=round(_SEND_RETRY_BACKOFF_S * (attempt + 1), 1),
                )
                await asyncio.sleep(_SEND_RETRY_BACKOFF_S * (attempt + 1))
            try:
                await self._ws.send(json.dumps({"event": "task_continue", "text": text}))
            except asyncio.CancelledError:
                raise
            except Exception:
                if attempt == _SEND_RETRY_MAX:
                    raise APIConnectionError("minimax tts task_continue failed") from None
                await asyncio.sleep(_SEND_RETRY_BACKOFF_S * (attempt + 1))
                await self.ensure()
                continue
            await asyncio.sleep(0.25)
            if self._rate_limited:
                continue
            return
        raise APIConnectionError("minimax tts task_continue rate limited") from None

    async def flush(self, resend_text: str | None = None) -> None:
        if self._ws is None:
            if resend_text:
                await self.ensure()
                await self.continue_text(resend_text)
            return
        self._flushed = asyncio.Event()
        try:
            await self._ws.send(json.dumps({"event": "task_flush"}))
        except asyncio.CancelledError:
            raise
        except Exception:
            await self.ensure()
            if resend_text:
                await self.continue_text(resend_text)
            self._flushed = asyncio.Event()
            await self._ws.send(json.dumps({"event": "task_flush"}))
        with _SuppressTimeout():
            await asyncio.wait_for(self._flushed.wait(), timeout=3.0)

    async def cancel(self) -> None:
        if self._ws is None:
            return
        self._canceled = asyncio.Event()
        try:
            await self._ws.send(json.dumps({"event": "task_cancel"}))
            with _SuppressTimeout():
                await asyncio.wait_for(self._canceled.wait(), timeout=2.0)
        except (asyncio.CancelledError, websockets.ConnectionClosed):
            pass

    async def finish(self) -> None:
        async with self._lock:
            if self._ws is None:
                return
            try:
                await self._ws.send(json.dumps({"event": "task_finish"}))
            except Exception:
                pass
            await self._teardown_ws()


class MinimaxTTS(tts.TTS):
    """Streaming TTS via the MiniMax bidi WebSocket protocol (shared session)."""

    def __init__(
        self,
        *,
        language: str = "zh-CN",
        voice_id: str | None = None,
        audit=None,
        key: str | None = None,
        on_pcm_chunk=None,
    ) -> None:
        super().__init__(
            capabilities=tts.TTSCapabilities(streaming=True),
            sample_rate=int(os.getenv("MINIMAX_TTS_SAMPLE_RATE", "16000")),
            num_channels=1,
        )
        self.audit = audit
        self.on_pcm_chunk = on_pcm_chunk
        self.language = normalize_language(language)
        self.api_key = key or os.getenv("MINIMAX_API_KEY", "")
        self.ws_url = os.getenv("MINIMAX_TTS_WS_URL", DEFAULT_BIDI_WS_URL)
        self.tts_voice = voice_id or route_voice_id(self.language)
        self.pcm_sample_rate = int(os.getenv("MINIMAX_TTS_SAMPLE_RATE", "16000"))
        self.speech_rate = _rate_limit()
        try:
            self.volume = max(0.5, min(2.0, float(os.getenv("MINIMAX_TTS_VOL", "1.0"))))
        except ValueError:
            self.volume = 1.0
        self.emotion = os.getenv("MINIMAX_TTS_EMOTION", "").strip()
        self.pitch = 0
        self.language_boost = language_boost_for(self.language)
        self.connect_timeout = 10.0
        self.start_timeout = 15.0
        self.close_timeout = float(os.getenv("MINIMAX_TTS_CLOSE_TIMEOUT", "0.5"))
        self._session = SharedSession(self)

    def _api_key(self) -> str:
        if not self.api_key:
            raise APIConnectionError("minimax tts api key missing")
        return self.api_key

    @property
    def model(self):
        return os.getenv("MINIMAX_TTS_MODEL", DEFAULT_MODEL)

    @property
    def sample_rate(self):
        return self.pcm_sample_rate

    @property
    def provider(self):
        return "MiniMax"

    def synthesize(self, text, *, conn_options=DEFAULT_API_CONNECT_OPTIONS):
        return MinimaxChunked(tts=self, input_text=text, conn_options=conn_options)

    def stream(self, *, conn_options=DEFAULT_API_CONNECT_OPTIONS):
        return MinimaxDuplex(tts=self, conn_options=conn_options)

    async def aclose(self) -> None:
        await self._session.finish()

    def _voice_setting(self) -> dict:
        setting = {
            "voice_id": self.tts_voice,
            "speed": self.speech_rate,
            "vol": self.volume,
            "pitch": self.pitch,
        }
        if self.emotion:
            setting["emotion"] = self.emotion
        return setting

    def _emit(self, event: str, **fields) -> None:
        if self.audit is None:
            return
        try:
            self.audit(event, payload=fields)
        except Exception:
            logger.warning("minimax tts audit emit failed", exc_info=True)

    def _task_start_payload(self) -> dict:
        return {
            "event": "task_start",
            "model": self.model,
            "continuous_sound": True,
            "voice_setting": self._voice_setting(),
            "audio_setting": {
                "sample_rate": self.pcm_sample_rate,
                "format": "pcm",
                "channel": 1,
            },
            "language_boost": self.language_boost,
        }


_PENDING_CLOSES: set[asyncio.Task] = set()


async def _close_quietly(ws) -> None:
    try:
        await ws.close()
    except Exception:
        pass


def _close_in_background(ws) -> None:
    task = asyncio.create_task(_close_quietly(ws))
    _PENDING_CLOSES.add(task)
    task.add_done_callback(_PENDING_CLOSES.discard)


class MinimaxDuplex(tts.SynthesizeStream):
    """One reply turn: text goes to the shared session, tail flushed at end."""

    async def _run(self, output_emitter) -> None:
        engine = self._tts
        started = time.monotonic()
        request_id = uuid.uuid4().hex
        output_emitter.initialize(
            request_id=request_id,
            sample_rate=engine.pcm_sample_rate,
            num_channels=1,
            mime_type="audio/pcm",
            frame_size_ms=20,
            stream=True,
        )
        output_emitter.start_segment(segment_id=uuid.uuid4().hex)

        counting = _CountingEmitter(
            output_emitter,
            request_id=request_id,
            on_pcm_chunk=engine.on_pcm_chunk,
        )
        try:
            session = engine._session
            await session.ensure()
            session.set_sink(counting)

            policy = _SendPolicy()
            sent_any = False
            batch = ""
            last_chunk = None
            get_task = None
            ended = False
            try:
                while not ended:
                    wait_s = policy.wait_seconds(batch)
                    if get_task is None or get_task.done():
                        get_task = asyncio.ensure_future(self._input_ch.__anext__())
                    try:
                        item = await asyncio.wait_for(
                            asyncio.shield(get_task),
                            timeout=wait_s if wait_s is not None else None,
                        )
                    except asyncio.TimeoutError:
                        item = None
                    except StopAsyncIteration:
                        ended = True
                        item = None
                    get_task = None if get_task.done() else get_task

                    if item is None:
                        if ended:
                            break
                        if batch.strip() and (
                            policy.mode == "debounce" or policy.throttle_ready(batch)
                        ):
                            await session.continue_text(batch)
                            last_chunk, batch = batch, ""
                            sent_any = True
                        continue
                    if isinstance(item, self._FlushSentinel):
                        if batch.strip():
                            await session.continue_text(batch)
                            last_chunk, batch = batch, ""
                            sent_any = True
                        await session.flush(resend_text=last_chunk)
                        last_chunk = None
                        continue
                    if not item or not str(item).strip():
                        continue
                    batch += str(item)
                    if policy.leading_sentence_ready(batch):
                        await session.continue_text(batch)
                        last_chunk, batch = batch, ""
                        policy.first_flush_done = True
                        sent_any = True
                    elif policy.overflow(batch):
                        await session.continue_text(batch)
                        last_chunk, batch = batch, ""
                        sent_any = True
                    elif policy.throttle_ready(batch):
                        await session.continue_text(batch)
                        last_chunk, batch = batch, ""
                        sent_any = True
            finally:
                if get_task is not None:
                    get_task.cancel()
                    await asyncio.gather(get_task, return_exceptions=True)
            if batch.strip():
                await session.continue_text(batch)
                last_chunk, batch = batch, ""
                sent_any = True
            if sent_any:
                await session.flush(resend_text=last_chunk)
            self._mark_started()
            await asyncio.sleep(0.4)
            counting.end_segment()
            engine._emit("tts_stream_done", frames=counting.pushed, bytes=counting.bytes)
        except asyncio.CancelledError:
            counting.finish()
            with _SuppressTimeout():
                await asyncio.wait_for(asyncio.shield(engine._session.cancel()), timeout=1.5)
            engine._emit(
                "tts_interrupted_ms",
                ms=round((time.monotonic() - started) * 1000, 1),
                frames=counting.pushed,
            )
            raise
        except APIConnectionError:
            raise
        except Exception as exc:
            raise APIConnectionError(
                f"minimax tts stream failed ({type(exc).__name__})"
            ) from exc


class MinimaxChunked(tts.ChunkedStream):
    """Single-text synthesis (non-streaming fallback, shared session)."""

    async def _run(self, output_emitter) -> None:
        engine = self._tts
        request_id = uuid.uuid4().hex
        output_emitter.initialize(
            request_id=request_id,
            sample_rate=engine.pcm_sample_rate,
            num_channels=1,
            mime_type="audio/pcm",
            frame_size_ms=20,
        )
        counting = _CountingEmitter(
            output_emitter,
            request_id=request_id,
            on_pcm_chunk=engine.on_pcm_chunk,
        )
        session = engine._session
        try:
            await session.ensure()
            session.set_sink(counting)
            await session.continue_text(self._input_text)
            await session.flush()
            await asyncio.sleep(0.4)
            counting.finish()
        except asyncio.CancelledError:
            counting.finish()
            raise
        except APIConnectionError:
            raise
        except Exception as exc:
            raise APIConnectionError(
                f"minimax tts synthesis failed ({type(exc).__name__})"
            ) from exc


async def _connect(url: str, headers: dict, timeout: float, close_timeout: float = 0.5):
    last_exc = None
    for attempt in range(3):
        try:
            try:
                return await asyncio.wait_for(
                    websockets.connect(
                        url,
                        additional_headers=headers,
                        proxy=None,
                        close_timeout=close_timeout,
                    ),
                    timeout,
                )
            except TypeError:
                return await asyncio.wait_for(
                    websockets.connect(url, extra_headers=headers), timeout
                )
        except (OSError, asyncio.TimeoutError, websockets.WebSocketException) as exc:
            last_exc = exc
            if attempt == 2:
                break
            await asyncio.sleep(0.6 * (attempt + 1))
    raise APIConnectionError(f"minimax tts connect failed: {type(last_exc).__name__}") from None
