"""Anam LiveKit VOICE avatar worker — real speech loop.

Browser publishes mic audio into the LiveKit room → silero VAD segments →
DashScope qwen3-asr-flash-realtime (production ASR model family, WS streaming)
→ brain (OpenViking retrieval + qwen-flash) → MiniMax bidi TTS (clone02) →
Anam engine publishes synced audio+video.

Transcript events are forwarded to the page as data messages
({type:'asr_final'|'reply_start', ...}) for latency measurement.

Run: python agent_voice.py dev
"""
import asyncio
import json
import os
import time

import aiohttp
import websockets

from humanizer_zh import process as humanize_zh
from livekit.agents import (
    Agent,
    AgentSession,
    JobContext,
    WorkerOptions,
    cli,
    llm,
    stt,
    tts,
    vad,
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
BRAIN_URL = os.environ.get("BRAIN_URL", "http://127.0.0.1:18100/v1/chat/completions")
BRAIN_TOKEN = os.environ.get("BRAIN_TOKEN", "")
MINIMAX_KEY = os.environ.get("MINIMAX_API_KEY", "")
MM_BIDI = "wss://api.minimax.cn/ws/v1/t2a_v2_bidi"
CLONE_VOICE = os.environ.get("MINIMAX_VOICE_ID", "minna_cn_clone02")
SAMPLE_RATE = 16000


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
    """Continuous bidirectional pump: mic frames -> DashScope WS; transcripts
    -> framework events. Segmentation is driven by DashScope server_vad
    (same as the production pipeline): one completed event per utterance, and
    the session stays open for the next utterance until the stream closes.
    """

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
                "turn_detection": {"type": "server_vad", "threshold": 0.5, "silence_duration_ms": 1500},
            },
        }))
        print("[qwen-asr] session ready", flush=True)

        frame_task = asyncio.create_task(self._input_ch.recv())
        recv_task = asyncio.create_task(ws.recv())
        t0 = time.time()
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
                        ms = int((time.time() - t0) * 1000)
                        print(f"[asr completed] +{ms}ms text={text!r}", flush=True)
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


# ---------- LLM ----------

# ---------- LLM ----------

# ---------- LLM ----------
class BrainLLM(llm.LLM):
    async def chat(self, *, chat_ctx, tools=NOT_GIVEN, tool_choice=NOT_GIVEN,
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
        return BrainLLMStream(text, llm=self, chat_ctx=chat_ctx, tools=list(tools or []),
                              conn_options=APIConnectOptions(timeout=30))


class BrainLLMStream(llm.LLMStream):
    def __init__(self, text, *, llm, chat_ctx, tools, conn_options):
        super().__init__(llm=llm, chat_ctx=chat_ctx, tools=tools, conn_options=conn_options)
        self._text = text

    async def _run(self):
        answer = ""
        t0 = time.time()
        try:
            async with aiohttp.ClientSession() as s:
                async with s.post(
                    BRAIN_URL,
                    headers={
                        "Authorization": "Bearer " + BRAIN_TOKEN,
                        "Content-Type": "application/json",
                    },
                    json={
                        "model": "minna-test",
                        "messages": [{"role": "user", "content": self._text}],
                        "stream": True,
                    },
                    timeout=aiohttp.ClientTimeout(total=30),
                ) as r:
                    first = True
                    async for raw in r.content:
                        line = raw.decode("utf-8").strip()
                        if not line.startswith("data: ") or line == "data: [DONE]":
                            continue
                        try:
                            chunk = json.loads(line[6:])
                            delta = chunk["choices"][0]["delta"].get("content")
                            if delta:
                                if first:
                                    print(f"[brain first token] {(time.time()-t0)*1000:.0f}ms", flush=True)
                                    first = False
                                answer += delta
                        except Exception:
                            pass
        except Exception as e:
            answer = "哎呀，网络好像有点忙，请稍后再试一次。"
            print("brain call failed:", e, flush=True)
        if not answer:
            answer = "现有资料还没有覆盖这个问题。我可以先听你说，但不能作诊断或治疗建议。"
        answer = humanize_zh(answer)
        print(f"[brain done+humanized] {(time.time()-t0)*1000:.0f}ms answer={answer[:60]!r}", flush=True)
        self._event_ch.send_nowait(
            llm.ChatChunk(id="brain", delta=llm.ChoiceDelta(content=answer))
        )


# ---------- TTS ----------
class MiniMaxTTS(tts.TTS):
    def __init__(self):
        super().__init__(
            capabilities=tts.TTSCapabilities(streaming=False),
            sample_rate=SAMPLE_RATE,
            num_channels=1,
        )

    def synthesize(self, text: str, *, conn_options=APIConnectOptions(timeout=60)):
        return MiniMaxChunkedStream(tts=self, input_text=text, conn_options=conn_options)


class MiniMaxChunkedStream(tts.ChunkedStream):
    def __init__(self, *, tts, input_text, conn_options):
        super().__init__(tts=tts, input_text=input_text, conn_options=conn_options)
        self._text = input_text

    async def _run(self, output_emitter):
        output_emitter.initialize(
            request_id="minimax-" + str(int(time.time() * 1000)),
            sample_rate=SAMPLE_RATE,
            num_channels=1,
            mime_type="audio/pcm",
            frame_size_ms=20,
        )
        pcm = await minimax_bidi_pcm(self._text)
        chunk = 320 * 2  # 20ms @16k s16 mono
        for off in range(0, len(pcm), chunk):
            seg = pcm[off:off + chunk]
            output_emitter.push_frame(AudioFrame(
                data=seg,
                sample_rate=SAMPLE_RATE,
                num_channels=1,
                samples_per_channel=len(seg) // 2,
            ))
        output_emitter.flush()


async def minimax_bidi_pcm(text: str) -> bytes:
    headers = {"Authorization": f"Bearer {MINIMAX_KEY}"}
    pcm = b""
    ws = None
    for attempt in range(3):
        try:
            try:
                ws = await websockets.connect(MM_BIDI, additional_headers=headers)
            except TypeError:
                ws = await websockets.connect(MM_BIDI, extra_headers=headers)
            break
        except Exception:
            await asyncio.sleep(5 * (attempt + 1))
    if ws is None:
        raise RuntimeError("minimax bidi connect failed")
    try:
        await ws.send(json.dumps({
            "event": "task_start",
            "model": "speech-2.8-hd",
            "voice_setting": {"voice_id": CLONE_VOICE, "speed": 1.0, "vol": 1.0, "pitch": 0},
            "audio_setting": {"sample_rate": SAMPLE_RATE, "format": "pcm", "channel": 1},
            "language_boost": "auto",
        }))
        await ws.send(json.dumps({"event": "task_continue", "text": text}))
        await ws.send(json.dumps({"event": "task_finish"}))
        deadline = asyncio.get_event_loop().time() + 60
        while asyncio.get_event_loop().time() < deadline:
            msg = await asyncio.wait_for(ws.recv(), timeout=max(1, deadline - asyncio.get_event_loop().time()))
            ev = json.loads(msg)
            status = (ev.get("base_resp") or {}).get("status_code")
            if status not in (0, None):
                raise RuntimeError(f"minimax bidi error {status}")
            name = ev.get("event", "")
            if name == "task_continued":
                hex_audio = (ev.get("data") or {}).get("audio") or ""
                if hex_audio:
                    pcm += bytes.fromhex(hex_audio)
            elif name == "task_finished":
                break
    finally:
        await ws.close()
    return pcm


# ---------- entrypoint ----------
async def entrypoint(ctx: JobContext):
    await ctx.connect()
    print(f"voice worker connected to room {ctx.room.name}", flush=True)

    session = AgentSession(
        stt=QwenStreamSTT(),
        llm=BrainLLM(),
        tts=MiniMaxTTS(),
        turn_detection="stt",
        allow_interruptions=True,
    )
    avatar = anam.AvatarSession(
        persona_config=anam.PersonaConfig(
            name="Minna",
            avatarId=os.environ.get("ANAM_AVATAR_ID"),
            avatarModel=os.environ.get("ANAM_AVATAR_MODEL", "cara-4"),
        ),
        api_key=os.environ.get("ANAM_API_KEY"),
    )
    await avatar.start(session, room=ctx.room)
    await session.start(room=ctx.room, agent=Agent(instructions="你很简洁"))

    # forward transcripts + reply timing to the page (latency measurement)
    async def _fwd(payload_bytes):
        ctx.room.local_participant.publish_data(payload_bytes, reliable=True)

    @session.on("user_input_transcribed")
    def _on_user_transcript(ev):
        try:
            payload = json.dumps({
                "type": "asr_transcript",
                "is_final": bool(getattr(ev, "is_final", False)),
                "text": getattr(ev, "transcript", ""),
                "at": time.time(),
            }, ensure_ascii=False).encode("utf-8")
            asyncio.ensure_future(_fwd(payload))
        except Exception:
            pass

    def _on_data_sync(packet):
        asyncio.ensure_future(_handle_data(packet))

    async def _handle_data(packet):
        try:
            raw = packet.data.decode("utf-8") if isinstance(packet.data, bytes) else str(packet.data)
            payload = json.loads(raw)
            if payload.get("type") == "ask" and payload.get("text"):
                t = time.time()
                await ctx.room.local_participant.publish_data(
                    json.dumps({"type": "reply_start", "at": t}).encode("utf-8"), reliable=True)
                await session.generate_reply(user_input=payload["text"])
                await ctx.room.local_participant.publish_data(
                    json.dumps({"type": "reply_end", "at": time.time()}).encode("utf-8"), reliable=True)
        except Exception as e:
            print("data handler error:", e, flush=True)

    ctx.room.on("data_received", _on_data_sync)
    print("anam voice worker ready", flush=True)


if __name__ == "__main__":
    cli.run_app(WorkerOptions(entrypoint_fnc=entrypoint, port=0))
