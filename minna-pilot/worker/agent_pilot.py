"""Minna pilot voice worker — LiveKit voice I/O device.

Topology (mirrors the verified anam_worker/agent_voice.py API surface):

    Browser publishes mic audio into LiveKit room `pilot-<sessionId>`
      → DashScope qwen3-asr-flash-realtime (server VAD, streaming)
      → transcripts forwarded to the page as data messages
    Page drives the dr-chau flow against the FastAPI pilot backend and sends
    checked text back: {type:'say', text, language}
      → sentence-split → MiniMax bidi TTS (cloned voice, streamed per chunk)
      → Anam engine renders the synced avatar into the room

The pilot backend owns every decision (safety, empathy, recommendation); the
worker never generates content. Language selects the cloned voice:
zh/en → MINIMAX_VOICE_ZH_EN, yue → MINIMAX_VOICE_YUE (+ language_boost).

Run: python agent_pilot.py dev
"""
import asyncio
import base64
import json
import os
import re
import time

import aiohttp
import websockets

from livekit.agents import (
    Agent,
    AgentSession,
    JobContext,
    WorkerOptions,
    cli,
    llm,
    stt,
    tts,
)
from livekit.agents.stt import SpeechData, SpeechEvent, SpeechEventType
from livekit.agents.types import APIConnectOptions, NOT_GIVEN
from livekit.plugins import anam
from livekit.rtc import AudioFrame

DASH_BASE = os.environ.get("DASHSCOPE_BASE_URL", "https://dashscope.aliyuncs.com/compatible-mode/v1")
DASH_KEY = os.environ.get("DASHSCOPE_API_KEY", "")
ASR_WS = (DASH_BASE.replace("https://", "wss://")
          .replace("/compatible-mode/v1", "/api-ws/v1/realtime")
          + "?model=qwen3-asr-flash-realtime")
MINIMAX_KEY = os.environ.get("MINIMAX_API_KEY", "")
MINIMAX_KEY_YUE = os.environ.get("MINIMAX_KEY_YUE", "")
MM_BIDI = "wss://api.minimax.cn/ws/v1/t2a_v2_bidi"
MM_MODEL = os.environ.get("MINIMAX_TTS_MODEL", "speech-2.8-hd")
VOICE_ZH_EN = os.environ.get("MINIMAX_VOICE_ZH_EN", "minna_cn_clone02")
VOICE_YUE = os.environ.get("MINIMAX_VOICE_YUE", "minna_cn_clone02")
SAMPLE_RATE = 16000

LANGUAGE_BOOST = {"zh": "Chinese", "en": "English", "yue": "Chinese,Yue"}

SENTENCE_SPLIT = re.compile(r"(?<=[.!?。？！；;])\s*")


def voice_for(language: str) -> str:
    return VOICE_YUE if language == "yue" else VOICE_ZH_EN


def key_for(language: str) -> str:
    """The Cantonese clone lives in its own MiniMax account, so that language
    can carry a dedicated key while zh/en stay on the main one."""
    if language == "yue" and MINIMAX_KEY_YUE:
        return MINIMAX_KEY_YUE
    return MINIMAX_KEY


def split_sentences(text: str) -> list[str]:
    parts = [part.strip() for part in SENTENCE_SPLIT.split(text.strip()) if part.strip()]
    if len(parts) <= 1:
        return [text.strip()] if text.strip() else []
    merged: list[str] = []
    for part in parts:
        if len(part) < 12 and merged:
            merged[-1] = f"{merged[-1]} {part}"
        else:
            merged.append(part)
    return merged


# ---------- STT ----------
class QwenStreamSTT(stt.STT):
    def __init__(self):
        super().__init__(capabilities=stt.STTCapabilities(
            streaming=True,
            interim_results=True,
            manual_flush=True,
            offline_recognize=False,
        ))

    async def _recognize_impl(self, buffer, language, conn_options):
        raise NotImplementedError("qwen3-asr is streaming-only")

    def stream(self, *, language=NOT_GIVEN, conn_options=NOT_GIVEN, **kwargs):
        return QwenRecognizeStream(
            stt=self,
            conn_options=conn_options or APIConnectOptions(timeout=15),
            sample_rate=SAMPLE_RATE,
        )


class QwenRecognizeStream(stt.RecognizeStream):
    """Bidirectional pump: mic frames -> DashScope WS; transcripts -> events.

    server_vad closes an utterance after VOICE_SILENCE_MS of silence; the
    session stays open for the next utterance until the stream closes.
    """

    VOICE_SILENCE_MS = int(os.environ.get("VOICE_SILENCE_MS", "1000"))

    async def _run(self):
        headers = {"Authorization": f"Bearer {DASH_KEY}"}
        try:
            try:
                ws = await websockets.connect(ASR_WS, additional_headers=headers, max_size=None)
            except TypeError:
                ws = await websockets.connect(ASR_WS, extra_headers=headers, max_size=None)
        except Exception as e:
            print("asr ws connect failed:", e, flush=True)
            return
        await ws.send(json.dumps({
            "type": "session.update",
            "event_id": "session",
            "session": {
                "input_audio_format": "pcm",
                "sample_rate": SAMPLE_RATE,
                "input_audio_transcription": {},
                "turn_detection": {
                    "type": "server_vad",
                    "threshold": 0.5,
                    "silence_duration_ms": self.VOICE_SILENCE_MS,
                },
            },
        }))
        print("[qwen-asr] session ready", flush=True)

        frame_task = asyncio.create_task(self._input_ch.recv())
        recv_task = asyncio.create_task(ws.recv())
        transcript = ""
        try:
            while True:
                done, _pending = await asyncio.wait(
                    {frame_task, recv_task}, return_when=asyncio.FIRST_COMPLETED
                )
                if frame_task in done:
                    frame = frame_task.result()
                    frame_task = asyncio.create_task(self._input_ch.recv())
                    b64 = base64.b64encode(bytes(frame.data)).decode("ascii")
                    await ws.send(json.dumps({
                        "type": "input_audio_buffer.append",
                        "event_id": "a",
                        "audio": b64,
                    }))
                if recv_task in done:
                    ev = json.loads(recv_task.result())
                    recv_task = asyncio.create_task(ws.recv())
                    et = ev.get("type", "")
                    if et == "error":
                        raise RuntimeError(f"ASR error: {ev}")
                    if et == "conversation.item.input_audio_transcription.text":
                        stash = ev.get("stash", "")
                        if stash:
                            self._event_ch.send_nowait(SpeechEvent(
                                type=SpeechEventType.INTERIM_TRANSCRIPT,
                                alternatives=[SpeechData(language="zh", text=stash)],
                            ))
                    elif et == "conversation.item.input_audio_transcription.completed":
                        text = ev.get("transcript", "")
                        print(f"[asr completed] text={text!r}", flush=True)
                        if text:
                            self._event_ch.send_nowait(SpeechEvent(
                                type=SpeechEventType.FINAL_TRANSCRIPT,
                                alternatives=[SpeechData(language="zh", text=text)],
                            ))
                    elif et == "session.finished":
                        break
        except Exception as e:
            print("asr stream ended:", type(e).__name__, str(e)[:120], flush=True)
        finally:
            for t in (frame_task, recv_task):
                t.cancel()
            try:
                await ws.close()
            except Exception:
                pass


# ---------- say bridge LLM ----------
class EchoLLM(llm.LLM):
    """Bridges checked page text into the TTS/avatar pipeline.

    The page sends {type:'say', text}; the worker calls generate_reply, the
    session routes it here, and we echo the exact text back in sentence-sized
    chunks so the non-streaming TTS starts on the first sentence instead of
    waiting for the whole paragraph (the dr-chau one-checked-sentence-at-a-time
    pattern).
    """

    def chat(self, *, chat_ctx, tools=None, tool_choice=NOT_GIVEN,
             parallel_tool_calls=NOT_GIVEN, extra_kwargs=NOT_GIVEN,
             conn_options=NOT_GIVEN):
        text = ""
        try:
            for item in reversed(chat_ctx.items):
                if getattr(item, "role", "") != "user":
                    continue
                txt = getattr(item, "text_content", None)
                if txt and txt.strip():
                    text = txt
                    break
        except Exception:
            text = str(chat_ctx)[-300:]
        return EchoLLMStream(text, llm=self, chat_ctx=chat_ctx,
                             tools=list(tools or []),
                             conn_options=APIConnectOptions(timeout=30))


class EchoLLMStream(llm.LLMStream):
    def __init__(self, text, *, llm, chat_ctx, tools, conn_options):
        super().__init__(llm=llm, chat_ctx=chat_ctx, tools=tools,
                         conn_options=conn_options)
        self._text = text

    async def _run(self):
        log(f"[echo llm] yielding {self._text[:40]!r}")
        for sentence in split_sentences(self._text):
            self._event_ch.send_nowait(
                llm.ChatChunk(id="say", delta=llm.ChoiceDelta(content=sentence))
            )
            await asyncio.sleep(0)
        log("[echo llm] done")


# ---------- TTS ----------
class MiniMaxTTS(tts.TTS):
    """MiniMax bidi WS synthesis that pushes audio as it arrives.

    The previous worker awaited the entire PCM before emitting one frame; this
    version forwards each task_continued chunk so the avatar starts moving on
    the first audio packet.
    """

    def __init__(self, worker: "PilotWorker"):
        super().__init__(
            capabilities=tts.TTSCapabilities(streaming=False),
            sample_rate=SAMPLE_RATE,
            num_channels=1,
        )
        self._worker = worker

    def synthesize(self, text: str, *, conn_options=APIConnectOptions(timeout=60)):
        log(f"[tts synthesize] {text[:40]!r}")
        return MiniMaxChunkedStream(
            tts=self, input_text=text, conn_options=conn_options, worker=self._worker
        )


class MiniMaxChunkedStream(tts.ChunkedStream):
    def __init__(self, *, tts, input_text, conn_options, worker: "PilotWorker"):
        super().__init__(tts=tts, input_text=input_text, conn_options=conn_options)
        self._text = input_text
        self._worker = worker

    async def _run(self, output_emitter):
        output_emitter.initialize(
            request_id="minimax-" + str(int(time.time() * 1000)),
            sample_rate=SAMPLE_RATE,
            num_channels=1,
            mime_type="audio/pcm",
            frame_size_ms=20,
        )
        language = self._worker.current_language or "zh"
        chunk = 320 * 2  # 20ms @16k s16 mono
        async for pcm_slice in minimax_bidi_pcm_stream(
            self._text,
            voice_for(language),
            LANGUAGE_BOOST.get(language, "auto"),
            key_for(language),
        ):
            for off in range(0, len(pcm_slice), chunk):
                seg = pcm_slice[off:off + chunk]
                if len(seg) < chunk:
                    if seg:
                        seg = seg + b"\x00" * (chunk - len(seg))
                    else:
                        continue
                output_emitter.push_frame(AudioFrame(
                    data=seg,
                    sample_rate=SAMPLE_RATE,
                    num_channels=1,
                    samples_per_channel=chunk // 2,
                ))
        output_emitter.flush()


async def minimax_bidi_pcm_stream(
    text: str, voice_id: str, language_boost: str, api_key: str | None = None
):
    """Yield PCM slices as MiniMax produces them (bidi WS, streamed)."""
    headers = {"Authorization": f"Bearer {api_key or MINIMAX_KEY}"}
    ws = None
    for attempt in range(3):
        try:
            try:
                ws = await websockets.connect(MM_BIDI, additional_headers=headers)
            except TypeError:
                ws = await websockets.connect(MM_BIDI, extra_headers=headers)
            break
        except Exception:
            await asyncio.sleep(2 * (attempt + 1))
    if ws is None:
        raise RuntimeError("minimax bidi connect failed")
    buffer = b""
    first_audio_at = time.time()
    try:
        await ws.send(json.dumps({
            "event": "task_start",
            "model": MM_MODEL,
            "voice_setting": {"voice_id": voice_id, "speed": 1.0, "vol": 1.0, "pitch": 0},
            "audio_setting": {"sample_rate": SAMPLE_RATE, "format": "pcm", "channel": 1},
            "language_boost": language_boost,
        }))
        await ws.send(json.dumps({"event": "task_continue", "text": text}))
        await ws.send(json.dumps({"event": "task_finish"}))
        deadline = asyncio.get_event_loop().time() + 60
        while asyncio.get_event_loop().time() < deadline:
            msg = await asyncio.wait_for(
                ws.recv(), timeout=max(1, deadline - asyncio.get_event_loop().time())
            )
            ev = json.loads(msg)
            status = (ev.get("base_resp") or {}).get("status_code")
            if status not in (0, None):
                raise RuntimeError(f"minimax bidi error {status}")
            name = ev.get("event", "")
            if name == "task_continued":
                hex_audio = (ev.get("data") or {}).get("audio") or ""
                if hex_audio:
                    if buffer == b"":
                        log(
                            "[minimax first audio] "
                            f"{(time.time()-first_audio_at)*1000:.0f}ms voice={voice_id} boost={language_boost}"
                        )
                    buffer += bytes.fromhex(hex_audio)
                    # Yield in ~100ms slices so playback starts immediately.
                    slice_size = SAMPLE_RATE * 2 // 10
                    while len(buffer) >= slice_size:
                        yield buffer[:slice_size]
                        buffer = buffer[slice_size:]
            elif name == "task_finished":
                break
        log(f"[minimax total pcm] {len(buffer)} bytes text={text[:24]!r}")
        if buffer:
            yield buffer
    finally:
        await ws.close()


# ---------- worker ----------
LOG_PATH = os.environ.get("PILOT_WORKER_LOG", "/tmp/minna-pilot-worker.log")


def log(message: str) -> None:
    """Job-subprocess stdout can be swallowed by the dev CLI; mirror to a file."""
    line = f"{time.strftime('%H:%M:%S')} {message}"
    print(line, flush=True)
    try:
        with open(LOG_PATH, "a", encoding="utf-8") as handle:
            handle.write(line + "\n")
    except OSError:
        pass


class PilotWorker:
    def __init__(self) -> None:
        self.current_language: str = "zh"
        self.speaking = False
        self.mic_allowed = True
        self.session: AgentSession | None = None
        self.ctx: JobContext | None = None
        self.session_ready = asyncio.Event()
        self.say_lock = asyncio.Lock()

    async def publish(self, payload: dict) -> None:
        if not self.ctx:
            return
        await self.ctx.room.local_participant.publish_data(
            json.dumps(payload, ensure_ascii=False).encode("utf-8"), reliable=True
        )

    async def say(self, text: str, language: str) -> None:
        if not self.session:
            log("[say] no session yet")
            return
        # The page may send the opening line while the avatar/session is still
        # starting up; wait for full startup instead of dropping the speech.
        try:
            await asyncio.wait_for(self.session_ready.wait(), timeout=90)
        except asyncio.TimeoutError:
            log("[say error] session never became ready")
            await self.publish({"type": "say_done", "text": text, "at": time.time()})
            return
        async with self.say_lock:
            self.current_language = language or "zh"
            self.speaking = True
            started = time.time()
            log(f"[say start] lang={language} text={text[:40]!r}")
            try:
                # generate_reply returns a SpeechHandle; awaiting it waits for the
                # whole reply to finish and never raises — failures surface via
                # handle.exception().
                handle = self.session.generate_reply(user_input=text, allow_interruptions=False)
                await asyncio.wait_for(handle, timeout=90)
                failure = handle.exception()
                if failure is not None:
                    import traceback

                    formatted = "".join(
                        traceback.format_exception(
                            type(failure), failure, failure.__traceback__
                        )
                    )
                    log(f"[say traceback] {formatted}")
                    raise RuntimeError(f"speech failed: {failure!r}")
                log(f"[say played] {(time.time()-started)*1000:.0f}ms")
            except Exception as e:
                log(f"[say error] {type(e).__name__}: {e}")
            finally:
                self.speaking = False
                await self.publish({"type": "say_done", "text": text, "at": time.time()})


worker = PilotWorker()


async def entrypoint(ctx: JobContext):
    await ctx.connect()
    worker.ctx = ctx
    log(f"[entrypoint] room={ctx.room.name} connected")

    async def _handle_data(packet, _participant=None):
        raw = packet.data if isinstance(packet.data, bytes) else str(packet.data)
        try:
            payload = json.loads(raw)
        except Exception as e:
            log(f"[data parse error] {e}")
            return
        kind = payload.get("type")
        log(f"[data in] {kind} {str(payload.get('text', ''))[:40]}")
        if kind == "say" and payload.get("text"):
            await worker.publish({"type": "ack", "got": "say"})
            asyncio.ensure_future(worker.say(payload["text"], payload.get("language", "zh")))
        elif kind == "mic":
            worker.mic_allowed = bool(payload.get("on", True))
        elif kind == "interrupt":
            try:
                await worker.session.interrupt()
            except Exception as e:
                log(f"[interrupt error] {e}")

    ctx.room.on(
        "data_received",
        lambda packet, _participant=None: asyncio.ensure_future(_handle_data(packet, _participant)),
    )
    log("[entrypoint] data handler registered")

    session = AgentSession(
        stt=QwenStreamSTT(),
        llm=EchoLLM(),
        tts=MiniMaxTTS(worker),
        turn_detection="stt",
        allow_interruptions=False,
    )
    worker.session = session
    log("[entrypoint] session built")
    # Lower avatar resolution shrinks the bitrate demand on the Anam(overseas)
    # → 国内 SFU cross-border leg, which is the main source of video stutter.
    session_options = None
    video_w = os.environ.get("ANAM_VIDEO_WIDTH")
    video_h = os.environ.get("ANAM_VIDEO_HEIGHT")
    if video_w and video_h:
        session_options = anam.SessionOptions(
            video_width=int(video_w), video_height=int(video_h)
        )
        log(f"[entrypoint] session options: {video_w}x{video_h}")
    avatar = anam.AvatarSession(
        persona_config=anam.PersonaConfig(
            name="Minna",
            avatarId=os.environ.get("ANAM_AVATAR_ID"),
            avatarModel=os.environ.get("ANAM_AVATAR_MODEL", "cara-4"),
        ),
        session_options=session_options,
        api_key=os.environ.get("ANAM_API_KEY"),
    )
    await avatar.start(session, room=ctx.room)
    log("[entrypoint] avatar started")
    await session.start(room=ctx.room, agent=Agent(instructions="你只复述页面送来的审核文本"))
    worker.session_ready.set()
    log("[entrypoint] session started")

    @session.on("user_input_transcribed")
    def _on_user_transcript(ev):
        if worker.speaking or not worker.mic_allowed:
            return
        try:
            asyncio.ensure_future(worker.publish({
                "type": "asr_final" if getattr(ev, "is_final", False) else "asr_interim",
                "text": getattr(ev, "transcript", ""),
                "at": time.time(),
            }))
        except Exception:
            pass

    log("[entrypoint] ready")


if __name__ == "__main__":
    cli.run_app(WorkerOptions(entrypoint_fnc=entrypoint, port=0))
