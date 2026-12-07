"""Wave 7 Spec 12 轨 2 · L2 纯音频语音对话外部服务客户端 (ASR → Brain → TTS).

红线 (Spec 12 验收否决项, 逐条对应实现):

1. **必经 Brain, 严禁直连大模型**: 本模块只有一个回复生成入口 :func:`ask_brain`,
   它把用户话术转发给问答核心 ``minna/brain`` (:18100, ``/v1/chat/completions``)。
   ASR 客户端 (:func:`asr_transcribe`) 只做「音频 → 文字」, TTS 客户端
   (:func:`synthesize_reply`) 只做「文字 → 音频」——两者都不产生回复内容。
   不存在任何绕过 brain 的 LLM 旁路; brain 不可用时只返回 :data:`BRAIN_UNAVAILABLE_NOTICE`
   固定服务提示 (非 LLM 文本), 与 L1 ``/api/v1/chat/text`` 的降级契约一致。
2. **日志零原文**: 全模块只允许 logger 打「事件码 / 字节数 / 字符数 / 耗时 ms」,
   严禁出现 ASR 转写文本、brain 回复文本、用户音频内容。审查入口 :func:`_safe_log`。
3. **L2 计费恒 0**: 本模块不写 minute_ledger、不做任何按秒计费; L2 会话结束走
   sessions_ledger ``finish`` (L2 分支 deduct 恒 0, 不产生账行)。
4. **凭据缺失本地兜底**: DASHSCOPE / MINIMAX key 只从环境变量读取 (生产在服务器
   ``/etc/minna/env``, 严禁写入 Git); 缺 key 或调用失败时降级返回 None/空标记,
   由 router 转成客户端兜底 (text 参数直转 / 前端 Web Speech), 不阻断链路。

外部 API 形状 (单测全 mock, 不依赖真实凭据):
- ASR: DashScope OpenAI 兼容模式 (base url 复用 brain 同款 ``DASHSCOPE_BASE_URL``),
  ``model`` 取 ``DASHSCOPE_ASR_MODEL`` (默认 ``qwen3-asr-flash``, 以服务器 env 实际
  开通模型为准)。选 chat/completions + ``type:"audio"`` data-URL 而非 paraformer
  文件转写: 后者要求公网 file_url, 不适合「录音直传」; paraformer 实时识别是
  WebSocket 协议。qwen3-asr-flash 实测只收 ``audio`` 字段 (data:audio/<fmt>;base64
  形式), 不收 ``input_audio`` 裸 base64 (400 InvalidParameter), 也不存在
  ``qwen2-audio-asr`` 模型 (404 model_not_found) - 2026-12-02 腾讯云端实测。
- TTS: MiniMax ``t2a_v2`` (``MINIMAX_API_KEY`` / ``MINIMAX_GROUP_ID`` / 可选
  ``MINIMAX_TTS_BASE_URL``、``MINIMAX_TTS_MODEL``, 键名以服务器 /etc/minna/env 为准),
  ``voice_id`` 按会话语言路由周博士克隆音色常量 (``minna_cn_clone03`` 国/英,
  ``minna_yue_clone01`` 粤), ``speed`` 锁定 1.0 常量。
"""
from __future__ import annotations

import base64
import json
import logging
import os
import re
import time
from typing import Any

import httpx

logger = logging.getLogger("minna.voice")

# --- 红线常量: 锁定项一律模块常量, 不留环境变量口子 ------------------------------
CLONE_VOICE_ID = "minna_cn_clone03"
CLONE_VOICE_ID_YUE = "minna_yue_clone01"
VOICE_SPEED = 1.0


def voice_id_for_language(language: str | None) -> str:
    """Spec 17 双克隆音色路由: 粤语走 minna_yue_clone01, 其余走 minna_cn_clone03."""
    return CLONE_VOICE_ID_YUE if (language or "").strip().lower() == "yue" else CLONE_VOICE_ID

# brain 不可用时的固定服务提示 (与 L1 /api/v1/chat/text 的 BRAIN_UNAVAILABLE 文案一致)。
# 这是硬编码话术, 不是任何模型的输出 — 「必经 brain」红线在 brain 离线时的唯一出口。
BRAIN_UNAVAILABLE_NOTICE = "语音服务这会儿有点忙，请稍后再试一次。"

DEFAULT_ASR_BASE_URL = "https://dashscope.aliyuncs.com/compatible-mode/v1"
DEFAULT_TTS_BASE_URL = "https://api.minimax.chat/v1"
MAX_ASR_POLL_SECONDS = 20.0
BRAIN_TIMEOUT_SECONDS = 60.0


class VoiceServiceError(Exception):
    """外部语音服务结构性失败 (凭据缺失/上游 4xx/5xx)。携带事件码, 不携带原文。"""

    def __init__(self, code: str, detail: str = ""):
        super().__init__(f"{code}{(': ' + detail) if detail else ''}")
        self.code = code


def _safe_log(event: str, **metrics: Any) -> None:
    """红线 2 的唯一日志出口: 只收「数字/事件码」型指标, 拒绝文本字段。

    误传文本类字段 (text/audio/content/...) 时只记字段名与长度, 不记值。
    """
    safe_parts = [event]
    for key, value in metrics.items():
        if isinstance(value, (int, float, bool)) or value is None:
            safe_parts.append(f"{key}={value}")
        else:
            safe_parts.append(f"{key}_len={len(str(value))}")
    logger.info(" ".join(safe_parts))


# ---------------------------------------------------------------------------
# 1) ASR: 录音字节 → 转写文本 (DashScope OpenAI 兼容 qwen-audio-asr)
# ---------------------------------------------------------------------------
def _audio_format(filename: str, content_type: str) -> str:
    guess = (filename.rsplit(".", 1)[-1] if "." in filename else "").lower()
    if guess in {"wav", "mp3", "m4a", "aac", "webm", "opus", "amr", "flac"}:
        return guess
    if "webm" in content_type:
        return "webm"
    if "mp4" in content_type or "m4a" in content_type:
        return "m4a"
    return "wav"


def asr_credentials_present() -> bool:
    return bool(os.environ.get("DASHSCOPE_API_KEY", "").strip())


async def asr_transcribe(audio_bytes: bytes, filename: str, content_type: str) -> str | None:
    """Transcribe uploaded audio; ``None`` = 本地兜底 (缺凭据/上游失败), 不抛异常。

    成功与失败都只经 :func:`_safe_log` 打点 (字节长度/耗时/事件码), 零原文。
    """
    if not audio_bytes:
        raise VoiceServiceError("EMPTY_AUDIO")
    if not asr_credentials_present():
        _safe_log("asr.skip_no_credentials", bytes=len(audio_bytes))
        return None
    base_url = os.environ.get("DASHSCOPE_BASE_URL", DEFAULT_ASR_BASE_URL).rstrip("/")
    # 同一 key 服务两类模型: brain 用 chat 系 (DASHSCOPE_BASE_URL), ASR 用 audio 系。
    # DASHSCOPE_ASR_BASE_URL 允许指向 paraformer 原生域, 默认与 chat 兼容模式一致。
    asr_base = os.environ.get("DASHSCOPE_ASR_BASE_URL", base_url).rstrip("/")
    url = f"{asr_base}/chat/completions"
    payload = {
        "model": os.environ.get("DASHSCOPE_ASR_MODEL", "qwen3-asr-flash"),
        "messages": [
            {
                "role": "user",
                "content": [
                    {
                        "type": "audio",
                        "audio": "data:audio/{};base64,{}".format(
                            _audio_format(filename, content_type),
                            base64.b64encode(audio_bytes).decode("ascii"),
                        ),
                    }
                ],
            }
        ],
    }
    t0 = time.time()
    try:
        async with httpx.AsyncClient(timeout=MAX_ASR_POLL_SECONDS, trust_env=False) as client:
            response = await client.post(
                url,
                headers={"Authorization": "Bearer " + os.environ["DASHSCOPE_API_KEY"]},
                json=payload,
            )
            response.raise_for_status()
            text = str(response.json()["choices"][0]["message"]["content"]).strip()
    except (httpx.HTTPError, KeyError, IndexError, TypeError, ValueError):
        _safe_log("asr.upstream_failed", bytes=len(audio_bytes), ms=int((time.time() - t0) * 1000))
        return None
    _safe_log("asr.ok", bytes=len(audio_bytes), chars=len(text), ms=int((time.time() - t0) * 1000))
    return text or None


# ---------------------------------------------------------------------------
# 2) Brain: 必经的问答核心 (:18100)。本模块唯一的回复生成入口。
# ---------------------------------------------------------------------------
def brain_credentials_present() -> bool:
    return bool(os.environ.get("BRAIN_INTERNAL_TOKEN", "").strip())


async def ask_brain(
    user_text: str, parent_user_id: str, session_id: str, language: str = ""
) -> str:
    """转发用户话术给 brain 并拼接 SSE 回复; 失败抛 :class:`VoiceServiceError`。

    红线 1: router 的回复文本只能来自这里。brain 的风格门禁/知识白名单/紧急话术
    拦截都在 brain 内完成, 本函数不做任何内容加工 (仅限长截断与 SSE 解析)。
    ``language`` 透传给 brain (Spec 17: 与语音同一三语标准)。
    """
    internal_token = os.environ.get("BRAIN_INTERNAL_TOKEN", "").strip()
    if not internal_token:
        raise VoiceServiceError("BRAIN_NOT_CONFIGURED")
    brain_base = os.environ.get("MINNA_BRAIN_API_BASE", "http://127.0.0.1:18100").rstrip("/")
    t0 = time.time()
    headers = {
        "Authorization": f"Bearer {internal_token}",
        "X-Parent-User-Id": parent_user_id,
    }
    payload = {
        "messages": [{"role": "user", "content": user_text[:2000]}],
        "session_id": session_id,
    }
    if language.strip():
        headers["X-Minna-Language"] = language.strip()
        payload["language"] = language.strip()
    try:
        async with httpx.AsyncClient(timeout=BRAIN_TIMEOUT_SECONDS, trust_env=False) as client:
            response = await client.post(
                f"{brain_base}/v1/chat/completions",
                headers=headers,
                json=payload,
            )
            response.raise_for_status()
            body = response.text
    except httpx.HTTPError:
        _safe_log("brain.unreachable", ms=int((time.time() - t0) * 1000))
        raise VoiceServiceError("BRAIN_UNAVAILABLE") from None
    reply = _collect_sse_reply(body)
    if reply is None:
        _safe_log("brain.bad_stream", ms=int((time.time() - t0) * 1000))
        raise VoiceServiceError("BRAIN_UNAVAILABLE")
    _safe_log("brain.ok", chars=len(reply), ms=int((time.time() - t0) * 1000))
    return reply


# Wave 13: 通话小结报告的系统提示词 — 与 ask_brain 同一条「必经 Brain」红线。
# 输出固定三段（核心困扰 / 建议 / 沟通话术），前端按小节渲染小结卡。
REPORT_SYSTEM_PROMPT = (
    "下面是一次家长与周博士（你）的语音通话文字记录。请你以周博士身份，"
    "为家长生成一份简短的小结，直接给家长本人阅读。"
    "不要反问，不要说需要更多信息，不要复述记录原文，"
    "不要 Markdown 标题，不要项目符号，不要编号列表。"
    "严格输出以下三行结构，每行以对应标签开头：\n"
    "核心困扰：<一句话概括家长本次最担心的问题>\n"
    "建议：<2到3条具体可执行的建议写在同一行，用分号隔开>\n"
    "沟通话术：<一句家长下次可以直接对孩子说的口语化、温柔的话>"
)


async def summarize_session_report(
    transcript_lines: list[str],
    language: str = "",
    session_id: str = "",
    duration_seconds: int = 0,
) -> str:
    """把内存中的通话记录转写成三段式小结; 必经 Brain, 失败抛 VoiceServiceError。

    红线与 :func:`ask_brain` 一致: 本函数不做任何内容加工 (仅限长截断与 SSE 解析),
    周博士人设/去 AI 味/三语钉扎全部由 brain 承担 (``X-Minna-Language`` 透传)。
    日志零原文: 只打事件码与字符数, 严禁出现记录文本。
    """
    internal_token = os.environ.get("BRAIN_INTERNAL_TOKEN", "").strip()
    if not internal_token:
        raise VoiceServiceError("BRAIN_NOT_CONFIGURED")
    brain_base = os.environ.get("MINNA_BRAIN_API_BASE", "http://127.0.0.1:18100").rstrip("/")
    t0 = time.time()
    # Wave 14 settlement: the summary leg is marked with the summary channel so
    # the brain exempts it from the spoken-shape gate (empathy opener + closing
    # follow-up question) — the card forbids asking anything back, and the
    # spoken gate would otherwise double-kill every real summary onto the
    # fallback line. ask_brain (live conversation) never sends this header.
    headers = {
        "Authorization": f"Bearer {internal_token}",
        "X-Minna-Channel": "summary",
    }
    if language.strip():
        headers["X-Minna-Language"] = language.strip()
    lines = [line[:2000] for line in transcript_lines[:200] if line.strip()]
    # brain /v1/chat/completions 只保留 user/assistant 两种角色（system 被丢弃），
    # 格式指令必须并进 user 消息本体才能约束输出三段式。
    user_content = (
        REPORT_SYSTEM_PROMPT
        + f"\n\n通话时长（秒）：{duration_seconds}\n\n通话记录：\n" + "\n".join(lines)
        + "\n\n现在请直接输出小结（核心困扰 / 建议 / 沟通话术 三行），不要反问。"
    )
    payload = {
        "messages": [
            {"role": "user", "content": user_content[:12000]},
        ],
        "session_id": session_id,
    }
    if language.strip():
        payload["language"] = language.strip()
    try:
        async with httpx.AsyncClient(timeout=BRAIN_TIMEOUT_SECONDS, trust_env=False) as client:
            response = await client.post(
                f"{brain_base}/v1/chat/completions",
                headers=headers,
                json=payload,
            )
            response.raise_for_status()
            body = response.text
    except httpx.HTTPError:
        _safe_log("report.brain_unreachable", ms=int((time.time() - t0) * 1000))
        raise VoiceServiceError("BRAIN_UNAVAILABLE") from None
    report = _collect_sse_reply(body)
    if report is None:
        _safe_log("report.brain_bad_stream", ms=int((time.time() - t0) * 1000))
        raise VoiceServiceError("BRAIN_UNAVAILABLE")
    _safe_log("report.brain_ok", chars=len(report), ms=int((time.time() - t0) * 1000))
    return report


def _collect_sse_reply(sse_body: str) -> str | None:
    """拼接 brain SSE 流里的 delta.content; 无任何 delta 或流被错误终止时返回 None。

    brain 以 ``data: [DONE]`` 收尾; 含 ``error`` 事件时按不可用处理 (与 L1 契约一致)。
    """
    parts: list[str] = []
    for line in sse_body.splitlines():
        line = line.strip()
        if not line.startswith("data:"):
            continue
        payload = line[len("data:"):].strip()
        if payload == "[DONE]":
            break
        try:
            chunk = json.loads(payload)
        except ValueError:
            return None
        if isinstance(chunk, dict) and "error" in chunk:
            return None
        try:
            delta = chunk["choices"][0]["delta"]["content"]
        except (KeyError, IndexError, TypeError):
            continue
        if isinstance(delta, str):
            parts.append(delta)
    return "".join(parts).strip() or None


# ---------------------------------------------------------------------------
# 3) TTS: 回复文本 → MiniMax 克隆音色 mp3 字节
# ---------------------------------------------------------------------------
def tts_credentials_present() -> bool:
    return bool(os.environ.get("MINIMAX_API_KEY", "").strip())


def _warn_upstream(event: str, *, status: int | None, body: str, chars: int, ms: int, voice_id: str = "") -> None:
    """TTS 上游故障的结构化 warning 出口 (ops 排障用, Spec 16 复核)。

    ``body`` 是 MiniMax 的 JSON 回执片段 (base_resp 错误信息 / audio hex 前缀),
    不属于红线 2 禁止的三类原文 (ASR 转写 / brain 回复 / 用户音频); 仍截断
    200 字符并保持与 :func:`_safe_log` 相同的单行 ``key=value`` 风格。
    """
    logger.warning(
        "%s status=%s body=%r chars=%d ms=%d voice=%s",
        event,
        status,
        body[:200],
        chars,
        ms,
        voice_id or CLONE_VOICE_ID,
    )


async def synthesize_reply(reply_text: str, language: str | None = None) -> bytes | None:
    """Synthesize the doctor reply; ``None`` = 本地兜底 (前端 Web Speech), 不抛异常。

    voice_id 按会话语言走克隆音色常量 (Spec 17), speed 锁定 1.0。
    失败/空返回路径全部经 :func:`_warn_upstream` 落结构化 warning, 不再无声吞掉。
    """
    voice_id = voice_id_for_language(language)
    if not tts_credentials_present():
        logger.warning(
            "tts.skip_no_credentials chars=%d voice=%s", len(reply_text), voice_id
        )
        return None
    base_url = os.environ.get("MINIMAX_TTS_BASE_URL", DEFAULT_TTS_BASE_URL).rstrip("/")
    group_id = os.environ.get("MINIMAX_GROUP_ID", "").strip()
    url = f"{base_url}/t2a_v2" + (f"?GroupId={group_id}" if group_id else "")
    payload = {
        "model": os.environ.get("MINIMAX_TTS_MODEL", "speech-01-turbo"),
        "text": reply_text,
        "voice_setting": {
            "voice_id": voice_id,
            "speed": VOICE_SPEED,
            "vol": 1.0,
            "pitch": 0,
        },
        "audio_setting": {"sample_rate": 32000, "bitrate": 128000, "format": "mp3"},
    }
    t0 = time.time()
    status: int | None = None
    body: Any = None
    try:
        async with httpx.AsyncClient(timeout=30.0, trust_env=False) as client:
            response = await client.post(
                url,
                headers={"Authorization": "Bearer " + os.environ["MINIMAX_API_KEY"]},
                json=payload,
            )
            status = response.status_code
            response.raise_for_status()
            body = response.json()
    except httpx.HTTPStatusError as exc:
        _warn_upstream(
            "tts.upstream_http_error",
            status=status,
            body=exc.response.text,
            chars=len(reply_text),
            ms=int((time.time() - t0) * 1000),
            voice_id=voice_id,
        )
        return None
    except (httpx.HTTPError, TypeError, ValueError):
        _warn_upstream(
            "tts.upstream_unreachable",
            status=status,
            body="",
            chars=len(reply_text),
            ms=int((time.time() - t0) * 1000),
            voice_id=voice_id,
        )
        return None
    # MiniMax 业务错误返回 HTTP 200 + base_resp.status_code != 0 (无 data 字段),
    # 旧实现在此处被 KeyError 静默吞掉; 日志补 base_resp 详情, 返回值不变。
    audio_hex = ""
    if isinstance(body, dict):
        audio_hex = str((body.get("data") or {}).get("audio") or "")
    if not audio_hex:
        biz = body.get("base_resp") if isinstance(body, dict) else None
        _warn_upstream(
            "tts.upstream_empty_audio",
            status=status,
            body=json.dumps(biz) if biz else "" if body is None else str(body),
            chars=len(reply_text),
            ms=int((time.time() - t0) * 1000),
            voice_id=voice_id,
        )
        return None
    audio_bytes = bytes.fromhex(re.sub(r"\s", "", audio_hex))
    if not audio_bytes:
        _warn_upstream(
            "tts.upstream_empty_audio",
            status=status,
            body=audio_hex,
            chars=len(reply_text),
            ms=int((time.time() - t0) * 1000),
            voice_id=voice_id,
        )
        return None
    _safe_log(
        "tts.ok", chars=len(reply_text), bytes=len(audio_bytes), ms=int((time.time() - t0) * 1000)
    )
    return audio_bytes
