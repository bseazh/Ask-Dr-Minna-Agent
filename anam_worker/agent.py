"""Anam LiveKit avatar worker (MVP) — brain LLM + MiniMax clone TTS.

Flow: the test page sends a data message {"type": "ask", "text": ...};
this worker asks the production brain (which does OpenViking retrieval +
qwen-flash), synthesizes the answer with the MiniMax cloned voice (bidi
streaming, production transport), and the Anam engine publishes perfectly
synced audio+video into the room on behalf of this agent.

Run: python agent.py run dev   (env: LIVEKIT_URL/KEY/SECRET, ANAM_API_KEY,
ANAM_AVATAR_ID, BRAIN_URL, BRAIN_TOKEN, BRAIN_TOKEN_NAME, MINIMAX_API_KEY, LK_ROOM)
"""
import asyncio
import json
import os

import aiohttp
import websockets
from livekit.agents import (
    Agent,
    AgentSession,
    JobContext,
    WorkerOptions,
    cli,
    llm,
    tts,
)
from livekit.agents.types import APIConnectOptions, NOT_GIVEN
from livekit.plugins import anam
from livekit.rtc import AudioFrame

BRAIN_URL = os.environ.get("BRAIN_URL", "http://127.0.0.1:18100/v1/chat/completions")
BRAIN_TOKEN = os.environ.get("BRAIN_TOKEN", "")
MINIMAX_KEY = os.environ.get("MINIMAX_API_KEY", "")
MM_BIDI = "wss://api.minimax.cn/ws/v1/t2a_v2_bidi"
CLONE_VOICE = os.environ.get("MINIMAX_VOICE_ID", "minna_cn_clone02")
SAMPLE_RATE = 16000


# ---------- LLM: production brain (OpenViking retrieval + qwen inside) ----------
class BrainLLM(llm.LLM):
    def chat(self, *, chat_ctx, tools=NOT_GIVEN, tool_choice=NOT_GIVEN,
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
        # The brain internally does OpenViking retrieval + qwen-flash and
        # streams OpenAI-style SSE. Retrieval 403 (credit block) degrades
        # gracefully inside the brain, so the voice never dies.
        answer = ""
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
                    async for raw in r.content:
                        line = raw.decode("utf-8").strip()
                        if not line.startswith("data: ") or line == "data: [DONE]":
                            continue
                        try:
                            chunk = json.loads(line[6:])
                            delta = chunk["choices"][0]["delta"].get("content")
                            if delta:
                                answer += delta
                        except Exception:
                            pass
        except Exception as e:
            answer = "哎呀，网络好像有点忙，请稍后再试一次。"
            print("brain call failed:", e, flush=True)
        if not answer:
            answer = "现有资料还没有覆盖这个问题。我可以先听你说，但不能作诊断或治疗建议。"
        self._event_ch.send_nowait(
            llm.ChatChunk(
                id="brain",
                delta=llm.ChoiceDelta(content=answer),
            )
        )


# ---------- TTS: MiniMax bidi streaming, cloned voice ----------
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
            request_id="minimax-" + str(int(asyncio.get_event_loop().time() * 1000)),
            sample_rate=SAMPLE_RATE,
            num_channels=1,
            mime_type="audio/pcm",
            frame_size_ms=20,
        )
        pcm = await minimax_bidi_pcm(self._text)
        chunk = 320 * 2  # 20ms @16k s16 mono
        for off in range(0, len(pcm), chunk):
            seg = pcm[off:off + chunk]
            frame = AudioFrame(
                data=seg,
                sample_rate=SAMPLE_RATE,
                num_channels=1,
                samples_per_channel=len(seg) // 2,
            )
            output_emitter.push_frame(frame)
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
    print(f"worker connected to room {ctx.room.name}", flush=True)

    session = AgentSession(
        llm=BrainLLM(),
        tts=MiniMaxTTS(),
        allow_interruptions=False,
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

    async def on_data(packet):
        try:
            raw = packet.data.decode("utf-8") if isinstance(packet.data, bytes) else str(packet.data)
            payload = json.loads(raw)
            text = payload.get("text", "")
            if payload.get("type") == "ask" and text:
                print(f"ask received: {text}", flush=True)
                await session.generate_reply(user_input=text)
        except Exception as e:
            print("data handler error:", e, flush=True)

    def _on_data_sync(packet):
        asyncio.ensure_future(on_data(packet))
    ctx.room.on("data_received", _on_data_sync)
    print("anam livekit worker ready (send data {type:'ask', text:...})", flush=True)


if __name__ == "__main__":
    cli.run_app(WorkerOptions(entrypoint_fnc=entrypoint, port=0))
