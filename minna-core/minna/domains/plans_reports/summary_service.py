"""Session-summary brain client.

Moved out of the retired ``domains/voice`` package during Phase 3 cleanup:
summary generation is still on the product path, the L2 browser voice turn is
not. Both callers go through the brain and never talk to an LLM directly.
"""
from __future__ import annotations

import json
import logging
import os
import time

import httpx

logger = logging.getLogger("minna.reports.summary")

BRAIN_TIMEOUT_SECONDS = 60.0

# brain 不可用时的固定服务提示 (与 L1 /api/v1/chat/text 的 BRAIN_UNAVAILABLE 文案一致；
# T-10 Phase 1：小结是文字回读，措辞跟随文字通道提及周博士)。
BRAIN_UNAVAILABLE_NOTICE = "周博士这会儿有点忙，请稍后再试一次。"


class VoiceServiceError(Exception):
    """外部服务结构性失败 (凭据缺失/上游 4xx/5xx)。携带事件码, 不携带原文。"""

    def __init__(self, code: str, detail: str = ""):
        super().__init__(f"{code}{(': ' + detail) if detail else ''}")
        self.code = code


def _safe_log(event: str, **metrics) -> None:
    """只记录事件码和数字指标, 拒绝把对话正文写进日志。"""
    safe_parts = [event]
    for key, value in metrics.items():
        if isinstance(value, (int, float, bool)) or value is None:
            safe_parts.append(f"{key}={value}")
        else:
            safe_parts.append(f"{key}_len={len(str(value))}")
    logger.info(" ".join(safe_parts))


async def ask_brain(
    user_text: str, parent_user_id: str, session_id: str, language: str = ""
) -> str:
    """转发用户话术给 brain 并拼接 SSE 回复; 失败抛 :class:`VoiceServiceError`。"""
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
    school_id: str = "",
) -> str:
    """把内存中的通话记录转写成三段式小结; 必经 Brain, 失败抛 VoiceServiceError。

    G-16 (P7): the school id rides ``X-School-Id`` — the summary leg's text
    can trip the brain's emergency gate too, and its alert should carry the
    school instead of an empty string.
    """
    internal_token = os.environ.get("BRAIN_INTERNAL_TOKEN", "").strip()
    if not internal_token:
        raise VoiceServiceError("BRAIN_NOT_CONFIGURED")
    brain_base = os.environ.get("MINNA_BRAIN_API_BASE", "http://127.0.0.1:18100").rstrip("/")
    t0 = time.time()
    headers = {
        "Authorization": f"Bearer {internal_token}",
        "X-Minna-Channel": "summary",
    }
    if school_id.strip():
        headers["X-School-Id"] = school_id.strip()
    if language.strip():
        headers["X-Minna-Language"] = language.strip()
    lines = [line[:2000] for line in transcript_lines[:200] if line.strip()]
    user_content = (
        REPORT_SYSTEM_PROMPT
        + f"\n\n通话时长（秒）：{duration_seconds}\n\n通话记录：\n" + "\n".join(lines)
        + "\n\n现在请直接输出小结（核心困扰 / 建议 / 沟通话术 三行），不要反问。"
    )
    payload = {
        "messages": [{"role": "user", "content": user_content[:12000]}],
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
    """拼接 brain SSE 流里的 delta.content; 无 delta 或错误终止时返回 None。"""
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
