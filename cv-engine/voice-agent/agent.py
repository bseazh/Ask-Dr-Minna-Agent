"""Minna LiveKit voice-agent worker (livekit-agents framework).

Replaces the legacy Go+gRPC standard+livekit self-built voice pipeline:
- Silero VAD prewarmed once per worker process (0ms cold-start)
- Dynamic endpointing aligned with Spec 17 1200ms silence boundary
- Native VAD barge-in interruption (<=500ms stop-loss)
- QwenStreamingSTT (DashScope streaming ASR with VAD-end flush)
- Minna Brain LLM (/v1/chat/completions with X-Minna-Language header)
- MinimaxTTS (t2a_v2_bidi WS, speech-2.8-hd, dual clone voice routing)
- Bidirectional WS bridge to Go server /ws/agent/{session_id} for frontend
  zero-change compatibility (transcript, avatar_status, error, interrupt,
  text_input, client_media_ready).
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
from pathlib import Path

from dotenv import load_dotenv
from livekit.agents import (
    Agent,
    AgentServer,
    AgentSession,
    JobContext,
    TurnHandlingOptions,
    cli,
)
from livekit.plugins import openai, silero
import httpx2 as httpx
import openai as openai_sdk

import ledger_client
from ledger_client import (
    ConversationLedger,
    LedgerClock,
    ReminderSpeaker,
    fetch_conversation_owner,
)
from minimax_tts import MinimaxTTS, normalize_language, route_voice_id
from preflight import preflight_enabled
from qwen_streaming_stt import QwenStreamingSTT
from ws_bridge import ServerWSBridge, map_agent_state_to_avatar_status

ROOT = Path(__file__).resolve().parent
load_dotenv(ROOT / ".env")

logger = logging.getLogger("minna-voice-agent")

ROOM_PREFIX = "minna-voice-"

# Spec 17 silence boundary: 1200ms (1.2s)
DEFAULT_ENDPOINT_MIN_S = 0.6
DEFAULT_ENDPOINT_MAX_S = 1.2
DEFAULT_VAD_SILENCE_S = 0.65
DEFAULT_INTERRUPTION_MIN_S = 0.40

# Legacy local welcome lines (per language). Phase 6 / FR-028 (D-20): the
# greeting now comes from the business API's read-only spoken-copy endpoint
# (``GET /api/v1/internal/spoken-copy``) so every funnel speaks the client-
# confirmed copy verbatim and a prompt edit can never drift the wording. These
# strings survive ONLY as the fetch-failure fallback: a ledger/worker outage
# degrades the greeting to the previous lines instead of silence.
GREETINGS = {
    "zh-CN": "你好呀，我是周博士。今天想聊点什么，跟我说说吧。",
    "yue": "你好呀，我係周博士。今日想傾啲咩，同我講下啦。",
    "en": "Hi there, I am Dr. Minna. What would you like to talk about today?",
}

_WELCOME_COPY_CACHE: dict[str, str] = {}


async def fetch_welcome_copy() -> str | None:
    """Fetch the confirmed welcome copy from the business API (FR-003/FR-028).

    One fetch per successful response is cached for the worker process; a
    failure returns None and the next room retries. Requires the internal
    token — without it the legacy fallback applies (local/test deployments).
    """
    cached = _WELCOME_COPY_CACHE.get("welcome_text")
    if cached:
        return cached
    token = ledger_client.internal_token()
    if not token:
        return None
    try:
        async with httpx.AsyncClient(timeout=3, trust_env=False) as client:
            r = await client.get(
                f"{ledger_client.core_base_url()}/api/v1/internal/spoken-copy",
                headers={"X-Internal-Token": token},
            )
            r.raise_for_status()
            text = str((r.json() or {}).get("welcome_text") or "").strip()
    except Exception:
        return None
    if text:
        _WELCOME_COPY_CACHE["welcome_text"] = text
        return text
    return None


async def greeting_for(language: str) -> str:
    """FR-028: the free-voice opening line is the SAME confirmed welcome copy
    (D-20) for every language; the legacy per-language lines apply only when
    the copy cannot be fetched (degraded, never silent)."""
    return (await fetch_welcome_copy()) or GREETINGS.get(language, GREETINGS["zh-CN"])


def parse_json_metadata(raw: str | None) -> dict:
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, dict) else {}
    except (TypeError, ValueError):
        return {}


def extract_session_meta(
    room_name: str,
    room_metadata: str | None = None,
    participant_metadata: str | None = None,
) -> dict[str, str]:
    """Extract session identity from room/participant metadata.

    Phase 5 (FR-020): an optional ``parent_user_id`` may ride the metadata
    (the Phase 6 room contract). It is only a HINT — the trusted value is
    resolved server-side via the session center owner lookup; whatever the
    client supplied never reaches the brain unchecked by itself.
    """
    room_meta = parse_json_metadata(room_metadata)
    part_meta = parse_json_metadata(participant_metadata)

    session_id = (
        str(room_meta.get("session_id") or "").strip()
        or str(part_meta.get("session_id") or "").strip()
    )
    if not session_id:
        if room_name.startswith(ROOM_PREFIX):
            session_id = room_name[len(ROOM_PREFIX):]
        else:
            session_id = room_name

    parent_user_id = (
        str(room_meta.get("parent_user_id") or "").strip()
        or str(part_meta.get("parent_user_id") or "").strip()
    )

    # Phase 6 (FR-019): the page's session-center conversation id rides the
    # token metadata (engine forwards it verbatim). HINT only — the trusted
    # identity is the session center's owner lookup; a hint that resolves to
    # nothing simply disables the ledger surface for the room.
    conversation_id = (
        str(room_meta.get("conversation_id") or "").strip()
        or str(part_meta.get("conversation_id") or "").strip()
    )

    avatar_provider = (
        str(room_meta.get("avatar_provider") or "").strip().lower()
        or str(part_meta.get("avatar_provider") or "").strip().lower()
    )

    raw_lang = (
        room_meta.get("language")
        or part_meta.get("language")
        or os.getenv("MINNA_DEFAULT_LANGUAGE", "zh-CN")
    )
    language = normalize_language(str(raw_lang))
    voice_id = route_voice_id(language)
    return {
        "session_id": session_id,
        "language": language,
        "voice_id": voice_id,
        "parent_user_id": parent_user_id,
        "conversation_id": conversation_id,
        "avatar_provider": avatar_provider,
    }


DEFAULT_ANAM_AVATAR_ID = "01a415ba-6689-4e48-a550-807cce24aa93"
DEFAULT_ANAM_AVATAR_MODEL = "cara-4"
DEFAULT_ANAM_VIDEO_WIDTH = 768
DEFAULT_ANAM_VIDEO_HEIGHT = 1152


def should_start_anam_sfu(avatar_provider: str) -> bool:
    """Only paid L3 avatar rooms tagged avatar_provider='anam_sfu' start Anam.

    Free L2 voice rooms omit avatar_provider so they stay audio-only and incur
    zero Anam credits.
    """
    return (avatar_provider or "").strip().lower() == "anam_sfu"


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, str(default)))
    except ValueError:
        return default


def build_turn_handling() -> TurnHandlingOptions:
    """TurnHandlingOptions aligned with Spec 17 (1200ms silence, native barge-in)."""
    min_delay = _env_float("MINNA_ENDPOINT_MIN_S", DEFAULT_ENDPOINT_MIN_S)
    max_delay = _env_float("MINNA_ENDPOINT_MAX_S", DEFAULT_ENDPOINT_MAX_S)
    interruption_min = _env_float("MINNA_INTERRUPTION_MIN_S", DEFAULT_INTERRUPTION_MIN_S)
    return TurnHandlingOptions(
        turn_detection="vad",
        endpointing={
            "mode": "dynamic",
            "min_delay": min_delay,
            "max_delay": max_delay,
            "alpha": 0.9,
        },
        interruption={
            "enabled": True,
            "mode": "vad",
            "min_duration": interruption_min,
            "min_words": 0,
            "false_interruption_timeout": 1.2,
            "resume_false_interruption": True,
            "discard_audio_if_uninterruptible": True,
        },
        preemptive_generation={
            "enabled": preflight_enabled(),
            "preemptive_tts": False,
            "max_retries": 2,
            "max_speech_duration": 10.0,
        },
    )


class _BrainLLMStream(openai.LLMStream):
    def _parse_choice(self, id, choice, *args, **kwargs):
        return super()._parse_choice(id or "brain-chunk", choice, *args, **kwargs)


class _BrainLLM(openai.LLM):
    def chat(self, *args, **kwargs):
        stream = super().chat(*args, **kwargs)
        stream.__class__ = _BrainLLMStream
        return stream


def meta_to_events(meta: dict) -> list[dict]:
    """Map one brain minna_meta frame to safe /ws/chat events (Spec 18 BE-3):
    {"type":"kb_status","stage":"searching",...} and
    {"type":"citations","citations":[...]}. Never spoken text."""
    stage = str(meta.get("stage") or "")
    if stage == "searching":
        event: dict = {"type": "kb_status", "stage": "searching"}
        label = meta.get("label")
        if label:
            event["label"] = label
        return [event]
    if stage == "citations":
        event = {
            "type": "citations",
            "stage": "citations",
            "citations": meta.get("citations") or [],
        }
        if meta.get("latency_ms") is not None:
            event["latency_ms"] = meta["latency_ms"]
        rewritten = meta.get("rewritten_query")
        if rewritten:
            event["rewritten_query"] = rewritten
        return [event]
    return []


class _MetaTapByteStream(httpx.AsyncByteStream):
    """Pass-through byte stream that taps brain minna_meta SSE frames.

    Original bytes are re-emitted unchanged in order, so the openai SDK
    downstream parsing is untouched; the minna_meta frames it observes carry a
    benign empty-delta choice (see brain app.py) and are safe to let through.
    """

    def __init__(self, inner: httpx.AsyncByteStream, on_meta) -> None:
        self._inner = inner
        self._on_meta = on_meta

    async def __aiter__(self):
        buf = b""
        async for chunk in self._inner:
            buf += chunk
            while True:
                idx = buf.find(b"\n\n")
                if idx < 0:
                    break
                self._tap_event(buf[: idx + 2])
                buf = buf[idx + 2:]
            yield chunk

    def _tap_event(self, event: bytes) -> None:
        for line in event.split(b"\n"):
            line = line.strip()
            if not line.startswith(b"data:"):
                continue
            payload = line[len(b"data:"):].strip()
            if not payload or payload == b"[DONE]":
                continue
            try:
                obj = json.loads(payload)
            except (ValueError, TypeError):
                continue
            meta = obj.get("minna_meta") if isinstance(obj, dict) else None
            if isinstance(meta, dict):
                try:
                    self._on_meta(meta)
                except Exception:
                    logger.exception("minna_meta callback failed")


class _BrainMetaTapClient(httpx.AsyncClient):
    """httpx2.AsyncClient that wraps SSE responses with a minna_meta tap."""

    def __init__(self, **kwargs) -> None:
        super().__init__(**kwargs)
        self._on_meta = None

    async def send(self, request, **kwargs):
        response = await super().send(request, **kwargs)
        content_type = response.headers.get("content-type", "")
        if (
            self._on_meta is not None
            and "text/event-stream" in content_type
            and not response.headers.get("content-encoding")
        ):
            response.stream = _MetaTapByteStream(response.stream, self._on_meta)
        return response


def build_brain_llm(language: str, session_id: str, parent_user_id: str = "", on_meta=None) -> openai.LLM:
    """Create OpenAI-compatible LLM client pointing to Minna Brain /v1/chat/completions.

    ``parent_user_id`` (FR-020) rides ``X-Parent-User-Id`` on every brain call
    so the brain can key memory, the return-greeting and the archive on the
    right parent; the voice agent resolves it SERVER-side (session center
    owner lookup), never from client-supplied request bodies. Omitted when
    the conversation has no resolvable owner (degraded, never forged).

    ``on_meta`` (when given) receives every brain minna_meta frame so the
    bridge can forward kb_status / citations events to the browser without
    touching the spoken reply.
    """
    base_url = os.getenv("MINNA_BRAIN_BASE_URL", "http://127.0.0.1:18100/v1").rstrip("/")
    if not base_url.endswith("/v1"):
        base_url = f"{base_url}/v1"
    api_key = (
        os.getenv("BRAIN_INTERNAL_TOKEN")
        or os.getenv("MINNA_BRAIN_API_KEY")
        or "minna-local"
    )
    model = os.getenv("MINNA_BRAIN_MODEL", "minna-brain")
    headers = {
        "X-Minna-Language": language,
        "X-Minna-Session-ID": session_id,
        # Spec 18 BE-1/BE-3: voice channel = narrower retrieval budget; keep
        # it explicit so a future brain default flip can never affect voice.
        "X-Minna-Channel": "voice",
    }
    if parent_user_id:
        headers["X-Parent-User-Id"] = parent_user_id
    internal_token = os.getenv("BRAIN_INTERNAL_TOKEN", "")
    if internal_token:
        headers["X-Minna-Internal-Token"] = internal_token
    tap_client = _BrainMetaTapClient(
        timeout=httpx.Timeout(connect=15.0, read=5.0, write=5.0, pool=5.0),
        follow_redirects=True,
        limits=httpx.Limits(
            max_connections=50,
            max_keepalive_connections=50,
            keepalive_expiry=120,
        ),
        trust_env=False,
    )
    tap_client._on_meta = on_meta
    client = openai_sdk.AsyncClient(
        api_key=api_key,
        base_url=base_url,
        max_retries=0,
        http_client=tap_client,
    )
    return _BrainLLM(
        client=client,
        model=model,
        extra_headers=headers,
    )


async def resolve_parent_identity(session_id: str) -> str:
    """FR-020 / D-05: resolve the parent identity SERVER-side.

    The session center (minna-core) owns the conversation registry — the
    owner of the session id is the only trusted parent identity. Best effort:
    without MINNA_CORE_INTERNAL_TOKEN, on any HTTP failure, or for an unknown
    session this returns '' and the brain calls go out WITHOUT the identity
    header (degraded continuity, never a forged one).
    """
    token = os.getenv("MINNA_CORE_INTERNAL_TOKEN", "")
    if not token or not session_id:
        return ""
    base = os.getenv("MINNA_CORE_API_BASE", "http://127.0.0.1:18110").rstrip("/")
    try:
        async with httpx.AsyncClient(timeout=4, trust_env=False) as client:
            r = await client.get(
                f"{base}/api/v1/internal/sessions/{session_id}/owner",
                headers={"X-Internal-Token": token},
            )
            r.raise_for_status()
            return str(r.json().get("user_id") or "")
    except Exception:
        return ""


class MinnaVoiceAssistant(Agent):
    """Thin Agent wrapper; persona, retrieval, and language pinning live in Minna Brain."""

    # Wave 16 Layer 1: the local chat context window stays in lockstep with
    # the brain's sliding window — the last 8 turns (16 messages). Long
    # sessions no longer grow the prompt the agent sends to the brain.
    MAX_CHAT_CTX_ITEMS = 16

    def __init__(self, language: str, on_assistant_chunk=None) -> None:
        super().__init__(
            instructions=(
                "You are Dr. Minna in a live voice call. "
                "Follow the backend Brain response directly without markdown, "
                "numbered lists, citations, or emojis."
            )
        )
        self.language = language
        self._on_assistant_chunk = on_assistant_chunk

    def _trim_chat_ctx(self, chat_ctx):
        """Copy of the context holding only the most recent window of items.

        Never mutates the session's own history (transcripts stay complete);
        only the prompt handed to the brain is windowed. Falls back to the
        original context when the SDK shape differs (best effort).
        """
        try:
            items = list(getattr(chat_ctx, "items", []) or [])
            if len(items) <= self.MAX_CHAT_CTX_ITEMS:
                return chat_ctx
            trimmed = chat_ctx.copy()
            for item in items[: len(items) - self.MAX_CHAT_CTX_ITEMS]:
                trimmed.items.remove(item)
            return trimmed
        except Exception:
            return chat_ctx

    async def llm_node(self, chat_ctx, tools, model_settings):
        buf = ""
        emitted_any = False
        async for chunk in Agent.default.llm_node(self, self._trim_chat_ctx(chat_ctx), tools, model_settings):
            text = ""
            if isinstance(chunk, str):
                text = chunk
            else:
                delta = getattr(chunk, "delta", None)
                if delta is not None:
                    text = getattr(delta, "content", None) or ""
            if text and self._on_assistant_chunk is not None:
                buf += text
                if any(ch in buf for ch in ("。", "！", "？", "!", "?", chr(10))) or len(buf) >= 24:
                    self._on_assistant_chunk(buf, False)
                    emitted_any = True
                    buf = ""
            yield chunk
        if self._on_assistant_chunk is not None:
            if buf:
                self._on_assistant_chunk(buf, True)
            elif emitted_any:
                self._on_assistant_chunk("", True)


def _load_silero_vad(silence_s: float = DEFAULT_VAD_SILENCE_S):
    return silero.VAD.load(
        min_speech_duration=0.08,
        min_silence_duration=silence_s,
        prefix_padding_duration=0.3,
        activation_threshold=0.5,
        deactivation_threshold=0.35,
    )


def prewarm(proc) -> None:
    """Pre-load Silero VAD ONNX model once per worker process (0ms cold-start)."""
    vad_silence = _env_float("MINNA_VAD_SILENCE_S", DEFAULT_VAD_SILENCE_S)
    proc.userdata["vad"] = _load_silero_vad(vad_silence)


server = AgentServer(
    setup_fnc=prewarm,
    num_idle_processes=int(os.getenv("LIVEKIT_AGENT_IDLE_PROCESSES", "1")),
    port=int(os.getenv("LIVEKIT_AGENT_PORT", "8082")),
)


def needs_participant_metadata(room_meta: dict) -> bool:
    """Phase 6 (FR-019): the engine always stamps language into room metadata,
    but the session-center conversation hint rides the parent's TOKEN metadata
    (participant side). Wait for the parent whenever the hint is missing —
    otherwise the ledger surface goes silent for every room whose parent
    joins after the agent (the normal browser flow)."""
    return not room_meta.get("language") or not room_meta.get("conversation_id")


@server.rtc_session()
async def minna_voice(ctx: JobContext) -> None:
    await ctx.connect()
    room_name = ctx.room.name
    ctx.log_context_fields = {"room": room_name}

    if not room_name.startswith(ROOM_PREFIX):
        logger.info("ignoring non-minna room: %s", room_name)
        return

    room_meta = parse_json_metadata(ctx.room.metadata)
    participant_meta = None
    if needs_participant_metadata(room_meta):
        try:
            participant = await asyncio.wait_for(ctx.wait_for_participant(), timeout=5.0)
            participant_meta = getattr(participant, "metadata", None)
        except asyncio.TimeoutError:
            participant_meta = None

    meta = extract_session_meta(room_name, ctx.room.metadata, participant_meta)
    session_id = meta["session_id"]
    language = meta["language"]
    voice_id = meta["voice_id"]
    avatar_provider = meta.get("avatar_provider", "")
    use_anam_sfu = should_start_anam_sfu(avatar_provider)
    # FR-020: parent identity travels to the brain on every turn. Room
    # metadata is only a hint; the trusted value comes from the session
    # center's owner lookup (server-side), refreshed once per room.
    #
    # Phase 6 (FR-019/FR-027): the room may carry the page's session-center
    # conversation id. When its owner resolves server-side, that conversation
    # becomes the LEDGER target AND the brain's dialogue key (cross-channel
    # continuity: text -> voice continues the same conversation); the engine
    # room id stays the fallback. An unresolved hint keeps the ledger silent
    # (degraded continuity, never a forged identity).
    conversation_id = str(meta.get("conversation_id") or "").strip()
    owner = await fetch_conversation_owner(conversation_id) if conversation_id else None
    if conversation_id and owner is None:
        logger.info(
            "conversation owner unresolved, ledger silent session=%s conversation=%s",
            session_id,
            conversation_id,
        )
        conversation_id = ""
    parent_user_id = (
        meta.get("parent_user_id")
        or (owner.user_id if owner else "")
        or await resolve_parent_identity(session_id)
    )
    ledger: ConversationLedger | None = (
        ConversationLedger(conversation_id, owner) if conversation_id and owner else None
    )
    brain_session_id = conversation_id or session_id
    logger.info(
        "minna_voice session=%s language=%s voice_id=%s parent_known=%s conversation=%s ledger=%s",
        session_id,
        language,
        voice_id,
        bool(parent_user_id),
        conversation_id,
        bool(ledger),
    )

    speech_to_text = QwenStreamingSTT()
    synthesis = MinimaxTTS(language=language, voice_id=voice_id)

    def forward_brain_meta(meta: dict) -> None:
        # Spec 18 BE-3: brain minna_meta frames (kb_status / citations) ride
        # out of band to /ws/chat/{sessionId}; the spoken reply itself stays
        # untouched (zero citations in text/TTS by the brain redline gates).
        for event in meta_to_events(meta):
            bridge.send_nowait(event)

    llm = build_brain_llm(
        language=language,
        session_id=brain_session_id,
        parent_user_id=parent_user_id,
        on_meta=forward_brain_meta,
    )
    vad = (
        ctx.proc.userdata.get("vad")
        if hasattr(ctx, "proc") and isinstance(getattr(ctx.proc, "userdata", None), dict)
        else None
    ) or _load_silero_vad(_env_float("MINNA_VAD_SILENCE_S", DEFAULT_VAD_SILENCE_S))

    ctx.add_shutdown_callback(synthesis.aclose)

    session = AgentSession(
        stt=speech_to_text,
        llm=llm,
        tts=synthesis,
        vad=vad,
        transcription_timeout=4.0,
        aec_warmup_duration=1.0,
        turn_handling=build_turn_handling(),
    )

    greeting_sent = False
    tick_task: asyncio.Task | None = None
    reminder_speaker = ReminderSpeaker()
    end_reason = ledger_client.END_REASON_ENGINE_TEARDOWN

    def _start_tick_loop() -> None:
        # FR-028: the voice-agent reports elapsed on its own clock; the
        # SERVER decides the reminder verdict (copy + warning_2min_sent latch
        # stay single-sourced in minna-core). The copy is spoken exactly once.
        nonlocal tick_task
        if tick_task is not None or ledger is None:
            return

        async def _tick_loop() -> None:
            interval = _env_float("MINNA_LEDGER_TICK_S", 15.0)
            while True:
                await asyncio.sleep(interval)
                outcome = await ledger.tick()
                reminder_copy = reminder_speaker.observe(outcome)
                if reminder_copy:
                    bridge.send_transcript("assistant", reminder_copy, True)
                    await session.say(reminder_copy, allow_interruptions=True)

        tick_task = asyncio.create_task(_tick_loop())

    async def _ledger_first_utterance() -> None:
        if ledger is None:
            return
        if await ledger.first_utterance():
            _start_tick_loop()

    async def handle_client_event(event: dict) -> None:
        nonlocal greeting_sent
        evt_type = str(event.get("type") or "")
        logger.info("client_event received type=%s session=%s", evt_type, session_id)
        if evt_type == "interrupt":
            logger.info("client interrupt received session=%s", session_id)
            try:
                session.interrupt()
            except Exception as exc:
                logger.warning("session.interrupt failed: %s", type(exc).__name__)
            bridge.send_avatar_status("idle")
        elif evt_type == "text_input":
            text = str(event.get("text") or "").strip()
            if not text:
                return
            bridge.send_transcript("user", text, True)
            bridge.send_avatar_status("processing")
            session.generate_reply(user_input=text, allow_interruptions=True)
        elif evt_type == "client_media_ready":
            if greeting_sent:
                return
            greeting_sent = True
            # Proactive welcome greeting disabled per product requirement:
            # stay silent on entry and only respond when the user asks.
            bridge.send_avatar_status("idle")
        elif evt_type == "ledger_pause":
            # FR-027 hook ③: the parent is inside a toolbox/PDF moment; the
            # billing clock pauses server-side and locally. Never auto-resumes.
            if ledger is not None:
                await ledger.pause()
        elif evt_type == "ledger_resume":
            if ledger is not None:
                await ledger.resume()

    bridge = ServerWSBridge(session_id, on_client_event=handle_client_event)
    # In Baidu Xiling mode, relay native 16kHz PCM16 directly from MiniMax TTS
    # to the browser's iframe. In Anam SFU mode, livekit.plugins.anam receives
    # MiniMax audio server-side and publishes synced 768x1152 video + audio
    # straight into the LiveKit room, so WS PCM relay is unnecessary.
    if not use_anam_sfu:
        synthesis.on_pcm_chunk = lambda req_id, pcm, first, last: bridge.send_baidu_xiling_audio(
            req_id, pcm, first, last
        )
    await bridge.start()
    ctx.add_shutdown_callback(bridge.aclose)

    @session.on("user_state_changed")
    def _on_user_state_changed(event) -> None:
        new_state = getattr(event, "new_state", "")
        if new_state in ("speaking", "listening"):
            speech_to_text.set_user_speaking(new_state == "speaking")

    @session.on("user_input_transcribed")
    def _on_user_input_transcribed(event) -> None:
        text = str(getattr(event, "transcript", "") or "").strip()
        is_final = bool(getattr(event, "is_final", False))
        if text:
            bridge.send_transcript("user", text, is_final)
            # FR-027 hook ②: the parent's first valid ASR final starts the
            # billing clock (both locally and on the ledger). Fire-and-forget.
            if is_final and ledger is not None:
                asyncio.ensure_future(_ledger_first_utterance())

    @session.on("conversation_item_added")
    def _on_conversation_item_added(event) -> None:
        item = getattr(event, "item", None)
        if item is None:
            return
        role = getattr(item, "role", None)
        text = str(getattr(item, "text_content", "") or "").strip()
        if not text:
            return
        if role == "assistant":
            # Streamed in real time via MinnaVoiceAssistant.llm_node; keep idle sync only.
            pass

    @session.on("agent_state_changed")
    def _on_agent_state_changed(event) -> None:
        new_state = str(getattr(event, "new_state", "") or "")
        bridge.send_avatar_status(map_agent_state_to_avatar_status(new_state))

    # FR-027 hook ④: settle the ledger when the room goes away. A parent
    # disconnect marks user_hangup; any other teardown stays engine_teardown.
    # The page closing mid-call still ends with a COMPLETE ledger row.
    @ctx.room.on("participant_disconnected")
    def _on_participant_disconnected(_participant) -> None:
        nonlocal end_reason
        end_reason = ledger_client.END_REASON_USER_HANGUP

    async def _stop_ledger_tasks() -> None:
        if tick_task is not None:
            tick_task.cancel()

    async def _ledger_finish() -> None:
        if ledger is not None:
            await ledger.finish(end_reason)

    ctx.add_shutdown_callback(_stop_ledger_tasks)
    ctx.add_shutdown_callback(_ledger_finish)

    if use_anam_sfu:
        from livekit.plugins import anam

        avatar_id = os.getenv("ANAM_AVATAR_ID", "").strip() or DEFAULT_ANAM_AVATAR_ID
        avatar_model = os.getenv("ANAM_AVATAR_MODEL", "").strip() or DEFAULT_ANAM_AVATAR_MODEL
        video_w = int(os.getenv("ANAM_VIDEO_WIDTH", str(DEFAULT_ANAM_VIDEO_WIDTH)))
        video_h = int(os.getenv("ANAM_VIDEO_HEIGHT", str(DEFAULT_ANAM_VIDEO_HEIGHT)))
        avatar = anam.AvatarSession(
            persona_config=anam.PersonaConfig(
                name=os.getenv("ANAM_PERSONA_NAME", "Minna"),
                avatarId=avatar_id,
                avatarModel=avatar_model,
            ),
            session_options=anam.SessionOptions(
                video_width=video_w,
                video_height=video_h,
            ),
            api_key=os.getenv("ANAM_API_KEY", "").strip() or None,
        )
        logger.info(
            "starting Anam SFU avatar session=%s avatar_id=%s model=%s size=%dx%d",
            session_id,
            avatar_id,
            avatar_model,
            video_w,
            video_h,
        )
        await avatar.start(session, room=ctx.room)

    assistant = MinnaVoiceAssistant(language=language, on_assistant_chunk=lambda t, f: bridge.send_transcript("assistant", t, f))
    await session.start(agent=assistant, room=ctx.room)


if __name__ == "__main__":
    logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"))
    cli.run_app(server)
