"""Wave 7 Spec 12 轨 2 · L2 纯音频语音对话接口 (录音上传 → ASR → Brain → 克隆音色 TTS).

对外契约 (与 worker-fe VoiceSessionPage 约定; 前端经 ``/business-api`` 代理前缀访问,
minna-core 内部路径即本路由):

``POST /api/v1/voice/session/turn`` (multipart/form-data, 家长 consent 门禁之后)
  - ``audio``:    UploadFile, 录音字节 (wav/mp3/m4a/webm..., ≤10MB) — 与 ``text`` 二选一
  - ``text``:     可选, 客户端直传文本 (ASR 兜底/开发模式; 优先于音频转写)
  - ``session_id``: 可选, 既有 L2 会话 (``/api/v1/sessions/admit`` mode=audio_only);
                  缺省时服务端按 L2 自动建会话并在响应标 ``session_created=true``

200 响应: ``{session_id, transcript, reply_text, audio_base64,
reply_audio: {available, mime, data_base64, fallback},
remaining_seconds, asr_backend, tts_backend, degraded, session_created}``
  - ``transcript`` = ASR 识别文字 (text 直传时即原文本, Wave 9 T1.2);
  - ``audio_base64`` = MiniMax 周博士克隆音色 (Spec 17: 粤 ``minna_yue_clone01`` /
    国英 ``minna_cn_clone03``, speed=1.0) 合成 mp3, 顶层平铺;
  - ``reply_audio.available=false, fallback="client_tts"`` → 前端降级 Web Speech;
  - ``degraded=true`` → brain 不可达, ``reply_text`` 为固定服务提示 (非模型输出)。

红线 (否决项, 实现与打点见 service.py 模块注释):
  必经 brain 严禁直连大模型 / 日志零原文 / L2 minute_ledger 扣减恒 0 / 凭据缺失本地兜底。

会话与计费沿用 sessions_ledger 模型: 本路由只读写 L2 会话与 chat_messages,
不写 minute_ledger; L2 会话结束时 ``finish`` 分支 deduct 恒 0 (见 sessions_ledger/router.py)。
"""
from __future__ import annotations

import base64
import logging
import time

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile

from minna.db.session import is_pg_enabled
from minna.domains.sessions_ledger import persistence as pg
from minna.domains.voice import service
from minna.shared.contracts import ActorContext, InteractionStage, SessionStatus
from minna.shared.deps import get_store, require_consented_parent
from minna.shared.ledger import resolve_balance_seconds
from minna.shared.store import StateStore, new_id, utc_now_iso

# TTS 降级观测 (Spec 16 复核): warning 只打事件码与字符数, 不打回复原文 (红线 2)。
logger = logging.getLogger("minna.voice")

router = APIRouter(tags=["domain:voice"])


def _normalize_turn_language(language: str | None) -> str:
    """Spec 17 三语入参归一 (zh-CN|yue|en 及别名); 未知/缺省回落 zh-CN。"""
    value = (language or "").strip().lower()
    if value in ("yue", "zh-yue", "cantonese"):
        return "yue"
    if value in ("en", "en-us", "english"):
        return "en"
    return "zh-CN"

MAX_AUDIO_BYTES = 10 * 1024 * 1024
# 诊断事件码仅含上传文件名扩展名形态, 不含文件内容与转写文本 (日志零原文红线)。
SUPPORTED_AUDIO_SUFFIXES = (".wav", ".mp3", ".m4a", ".aac", ".webm", ".opus", ".amr", ".flac")


def _log(event: str, **metrics) -> None:
    service._safe_log(event, **metrics)


def _load_owned_l2_session(session_id: str, actor: ActorContext, store: StateStore) -> dict:
    """与 sessions_ledger._load_owned_session 同语义: 缺失/他人会话一律 404。"""
    if is_pg_enabled():
        session = pg.fetch_session(session_id)
    else:
        session = store.sessions.get(session_id)
    if not session or session["user_id"] != actor.user_id:
        raise HTTPException(status_code=404, detail={"code": "SESSION_NOT_FOUND"})
    return session


def _ensure_l2_session(
    session_id: str | None, actor: ActorContext, store: StateStore
) -> tuple[str, bool]:
    """校验或创建 L2 会话; 返回 (session_id, created)。L2 免费不排队、不占 avatar 槽。"""
    if session_id:
        session = _load_owned_l2_session(session_id, actor, store)
        if session.get("mode") != InteractionStage.L2_WEB_VOICE.value:
            raise HTTPException(status_code=409, detail={"code": "NOT_L2_SESSION"})
        return session_id, False
    sid = new_id("ses")
    if is_pg_enabled():
        pg.insert_session(
            session_id=sid,
            school_id=actor.school_id,
            user_id=actor.user_id,
            mode=InteractionStage.L2_WEB_VOICE.value,
            status=SessionStatus.READY.value,
        )
    else:
        store.sessions[sid] = {
            "id": sid,
            "user_id": actor.user_id,
            "school_id": actor.school_id,
            "mode": InteractionStage.L2_WEB_VOICE.value,
            "language": "zh-CN",
            "status": SessionStatus.READY.value,
            "timer_running": False,
            "first_utterance_at": None,
            "billable_seconds": 0,
            "warning_2min_sent": False,
            "created_at": utc_now_iso(),
            "ended_at": None,
        }
    return sid, True


def _persist_message(
    session_id: str, actor: ActorContext, store: StateStore, role: str, content: str
) -> None:
    """落 chat_messages (与 sessions_ledger append 接口同款, 供同意撤回 cascade 清洗)。"""
    if is_pg_enabled():
        pg.insert_message(
            session_id=session_id,
            school_id=actor.school_id,
            user_id=actor.user_id,
            role=role,
            content=content,
        )
    else:
        store.chat_messages.append(
            {
                "id": new_id("msg"),
                "school_id": actor.school_id,
                "session_id": session_id,
                "user_id": actor.user_id,
                "role": role,
                "content": content,
                "created_at": utc_now_iso(),
            }
        )


def _suffix_of(filename: str) -> str:
    dot = filename.rfind(".")
    return filename[dot:].lower() if dot >= 0 else ""


@router.post(
    "/api/v1/voice/session/turn",
    summary="L2 纯音频语音对话一轮：ASR → Brain(:18100) → MiniMax 克隆音色，扣减恒 0",
)
async def voice_session_turn(
    audio: UploadFile | None = File(default=None),
    text: str | None = Form(default=None),
    session_id: str | None = Form(default=None),
    language: str | None = Form(default=None),
    actor: ActorContext = Depends(require_consented_parent),
    store: StateStore = Depends(get_store),
) -> dict:
    """One L2 voice turn. Redlines: brain-only replies, no raw text in logs, zero billing."""
    t0 = time.time()
    audio_bytes = b""
    audio_name = "audio.wav"
    audio_content_type = ""
    if audio is not None:
        audio_bytes = await audio.read()
        audio_name = audio.filename or audio_name
        audio_content_type = audio.content_type or ""
        await audio.close()
    if len(audio_bytes) > MAX_AUDIO_BYTES:
        raise HTTPException(status_code=413, detail={"code": "AUDIO_TOO_LARGE"})
    has_audio = bool(audio_bytes)
    if not has_audio and not (text or "").strip():
        raise HTTPException(status_code=400, detail={"code": "NO_AUDIO_OR_TEXT"})
    if has_audio and _suffix_of(audio_name) not in SUPPORTED_AUDIO_SUFFIXES:
        raise HTTPException(
            status_code=415,
            detail={"code": "UNSUPPORTED_AUDIO_FORMAT", "allowed": list(SUPPORTED_AUDIO_SUFFIXES)},
        )

    sid, session_created = _ensure_l2_session(session_id, actor, store)
    turn_language = _normalize_turn_language(language)

    # --- ASR: 客户端直传 text 优先 (显式兜底), 否则 DashScope; 缺凭据/失败 → 报错 ---
    asr_backend = "client_text"
    user_text = (text or "").strip()
    if not user_text:
        if not service.asr_credentials_present():
            raise HTTPException(
                status_code=503,
                detail={"code": "ASR_NOT_CONFIGURED", "hint": "缺 ASR 凭据且未携带 text 参数"},
            )
        user_text = await service.asr_transcribe(audio_bytes, audio_name, audio_content_type) or ""
        asr_backend = "dashscope"
        if not user_text:
            raise HTTPException(status_code=502, detail={"code": "ASR_TRANSCRIBE_FAILED"})

    # --- Brain (红线: 唯一回复来源); 不可达 → 固定服务提示, 不产生任何模型文本 ---
    degraded = False
    try:
        reply_text = await service.ask_brain(user_text, actor.user_id, sid, turn_language)
    except service.VoiceServiceError as exc:
        if exc.code == "BRAIN_NOT_CONFIGURED":
            raise HTTPException(status_code=503, detail={"code": "BRAIN_NOT_CONFIGURED"}) from None
        reply_text = service.BRAIN_UNAVAILABLE_NOTICE
        degraded = True

    # --- TTS: MiniMax 克隆音色; 缺凭据/失败 → 前端 Web Speech 兜底标记 ---
    tts_backend = "minimax_clone"
    audio_b64 = ""
    reply_audio_bytes = b""
    if not degraded:
        reply_audio_bytes = await service.synthesize_reply(reply_text, turn_language) or b""
        if reply_audio_bytes:
            audio_b64 = base64.b64encode(reply_audio_bytes).decode("ascii")
        else:
            tts_backend = "client_tts_fallback"
            reason = (
                "credentials_missing"
                if not service.tts_credentials_present()
                else "synthesis_empty"
            )
            logger.warning("tts.fallback reason=%s chars=%d", reason, len(reply_text))
    else:
        tts_backend = "client_tts_fallback"
        logger.warning("tts.fallback reason=brain_degraded chars=%d", len(reply_text))

    # --- 会话内消息持久化 (degraded 轮只留家长侧, 医生侧无真实回复不入库) ---
    try:
        _persist_message(sid, actor, store, role="parent", content=user_text)
        if not degraded:
            _persist_message(sid, actor, store, role="doctor", content=reply_text)
    except Exception:
        _log("persist.failed", session_chars=len(sid))
    _log("turn.done", session_chars=len(sid), ms=int((time.time() - t0) * 1000))
    return {
        "session_id": sid,
        # Spec 15 T1.2: realtime page needs the plain fields at the top level —
        # transcript (ASR text), reply_text and the TTS audio in one payload.
        "transcript": user_text,
        "reply_text": reply_text,
        "audio_base64": audio_b64,
        "reply_audio": {
            "available": bool(audio_b64),
            "mime": "audio/mpeg",
            "data_base64": audio_b64,
            "fallback": None if audio_b64 else "client_tts",
        },
        "remaining_seconds": resolve_balance_seconds(actor.user_id, store),
        "asr_backend": asr_backend,
        "tts_backend": tts_backend,
        "degraded": degraded,
        "session_created": session_created,
    }
