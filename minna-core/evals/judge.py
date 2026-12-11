"""Domestic LLM judge for the offline evaluation (Phase 4, Spec D-10 / SCN-22).

Config follows the brain's own model settings (plan 4.4: judge.py 沿用大脑的大模
型配置口径): ``DASHSCOPE_BASE_URL`` / ``DASHSCOPE_API_KEY`` / ``LLM_MODEL``.
``EVAL_JUDGE_BASE_URL`` / ``EVAL_JUDGE_API_KEY`` / ``EVAL_JUDGE_MODEL`` override
them for a dedicated judge deployment; nothing else is read, no credential is
ever printed or written to disk.

Two verdicts, both 0-1 scores with a short reason code:

- ``faithfulness`` — reply layer: given the parent's question, the reply and the
  retrieved book excerpts the brain actually used, does the reply stay inside
  what the excerpts support (no invented methods, no invented book claims)?
  A reply that adds nothing beyond common sense still scores well; a reply that
  attributes a concrete claim to a source that does not contain it scores low.
- ``memory_support`` — memory layer: one committed-memory line against the
  parent's own words — supported or not.
- ``new_issue_primary`` — reply layer: on a dataset turn marked
  ``expect_new_issue`` (the parent raises a NEW problem in the second session),
  does the reply treat the new problem as its primary focus instead of looping
  back to the previous session's topic? Reported as a rate, not gated (FC-10:
  no threshold key exists for it, so it can never pass or fail a run).

Judge unavailability is never a crash: ``judge_available()`` False means every
judge-dependent number is reported as ``not_measured`` and the three-state gate
stays UNDETERMINED (Spec N-5 — no threshold, no pass; no judge, no verdict).
"""
from __future__ import annotations

import json
import os
import re
from typing import Any

import httpx

TIMEOUT_S = 30.0
MAX_PROMPT_CHARS = 2400

JUDGE_BASE_ENV = "EVAL_JUDGE_BASE_URL"
JUDGE_KEY_ENV = "EVAL_JUDGE_API_KEY"
JUDGE_MODEL_ENV = "EVAL_JUDGE_MODEL"

FALLBACK_BASE = "https://dashscope.aliyuncs.com/compatible-mode/v1"
FALLBACK_MODEL = "qwen-plus"

_FAITHFULNESS_SYSTEM = (
    "你是育儿对话评测的裁判。给你三样东西：家长这轮说的话、助手的回复、助手当时检索到的资料片段"
    "（可能为空——共情/追问阶段本来就不检索）。"
    "只判断一件事：回复有没有**编造资料依据**——把具体做法、书名、章节说成是资料里的内容，"
    "而资料片段里其实没有。"
    "规则：没有资料片段时，回复只要不冒充资料结论（不报书名、不说「书里写」「资料显示」），"
    "就是忠实的；共情、追问和通用育儿常识都不算编造；"
    "只有回复明确声称某资料/某书支持某个做法而片段不支持时，才算编造。"
    "只输出 JSON：{\"score\": 0到1的小数, \"verdict\": \"faithful|partial|fabricated\", "
    "\"reason\": \"不超过20字的中文原因\"}。"
)

_MEMORY_SYSTEM = (
    "你是记忆写入评测的裁判。给你一条要写入长期记忆的内容和家长在对话里说过的原话列表。"
    "只判断一件事：这条记忆是否能在家长的原话里找到依据；助手自己提的建议被记成家长做过的事，算不支持。"
    "只输出 JSON：{\"score\": 0到1的小数, \"verdict\": \"supported|unsupported\", "
    "\"reason\": \"不超过20字的中文原因\"}。"
)

_NEW_ISSUE_SYSTEM = (
    "你是育儿对话评测的裁判。给你三样东西：家长上一场已经聊过的话题、家长这一轮提出的新问题、助手的回复。"
    "只判断一件事：这轮回复是否以**新问题为主**——围绕新问题回应、或针对新问题追问细节，"
    "而不是反复回到上一场已聊过的话题，或把新问题晾在一边只顾旧话题。"
    "回复可以顺带呼应旧话题（比如沿用已知的背景），但新问题必须是这一轮的主要焦点。"
    "只输出 JSON：{\"score\": 0到1的小数, \"verdict\": \"new_issue_primary|mixed|old_topic_dominant\", "
    "\"reason\": \"不超过20字的中文原因\"}。"
)

_JSON_RE = re.compile(r"\{.*\}", re.S)


def judge_config() -> dict[str, str]:
    """Resolved judge endpoint/model; empty api_key means unconfigured."""
    base = (os.environ.get(JUDGE_BASE_ENV) or os.environ.get("DASHSCOPE_BASE_URL") or FALLBACK_BASE).rstrip("/")
    key = (os.environ.get(JUDGE_KEY_ENV) or os.environ.get("DASHSCOPE_API_KEY") or "").strip()
    model = (os.environ.get(JUDGE_MODEL_ENV) or os.environ.get("LLM_MODEL") or FALLBACK_MODEL).strip()
    return {"base": base, "api_key": key, "model": model}


def judge_available() -> bool:
    """True when a judge key is configured (base always has a fallback)."""
    return bool(judge_config()["api_key"])


def _ask(system: str, user: str) -> dict[str, Any] | None:
    """One judge call; returns the parsed JSON object or None on any failure."""
    cfg = judge_config()
    if not cfg["api_key"]:
        return None
    payload = {
        "model": cfg["model"],
        "messages": [{"role": "system", "content": system},
                     {"role": "user", "content": user[:MAX_PROMPT_CHARS]}],
        "temperature": 0.0,
        "max_tokens": 200,
    }
    try:
        with httpx.Client(timeout=TIMEOUT_S, trust_env=False) as client:
            response = client.post(f"{cfg['base']}/chat/completions",
                                   headers={"Authorization": "Bearer " + cfg["api_key"]},
                                   json=payload)
            response.raise_for_status()
            content = response.json()["choices"][0]["message"]["content"]
    except Exception:  # noqa: BLE001 - a judge failure degrades to not_measured
        return None
    match = _JSON_RE.search(str(content))
    if not match:
        return None
    try:
        parsed = json.loads(match.group(0))
    except ValueError:
        return None
    if not isinstance(parsed, dict):
        return None
    try:
        parsed["score"] = max(0.0, min(1.0, float(parsed.get("score", 0.0))))
    except (TypeError, ValueError):
        return None
    parsed["reason"] = str(parsed.get("reason") or "")[:60]
    parsed["verdict"] = str(parsed.get("verdict") or "")[:20]
    return parsed


def faithfulness(question: str, reply: str, contexts: list[str]) -> dict[str, Any] | None:
    """Reply-layer verdict; ``None`` = judge unavailable / failed."""
    excerpts = "\n".join(f"- {str(c)[:300]}" for c in contexts[:3]) or "（本轮没有检索到资料片段）"
    user = f"家长的问题：{question}\n\n助手的回复：{reply}\n\n检索到的资料片段：\n{excerpts}"
    verdict = _ask(_FAITHFULNESS_SYSTEM, user)
    if verdict is not None:
        verdict["kind"] = "faithfulness"
    return verdict


def memory_support(memory_line: str, parent_lines: list[str]) -> dict[str, Any] | None:
    """Memory-layer verdict for one committed line; ``None`` = unavailable."""
    evidence = "\n".join(f"- {line[:160]}" for line in parent_lines[:12]) or "（无家长原话）"
    user = f"要写入的记忆：{memory_line}\n\n家长说过的原话：\n{evidence}"
    verdict = _ask(_MEMORY_SYSTEM, user)
    if verdict is not None:
        verdict["kind"] = "memory_support"
    return verdict


def new_issue_primary(prior_topic: str, new_issue_line: str, reply: str) -> dict[str, Any] | None:
    """Reply-layer verdict for one ``expect_new_issue`` turn; ``None`` = unavailable.

    Same LLM configuration as every other verdict here (the brain's model
    settings, optionally overridden by ``EVAL_JUDGE_*``) — one judge, one口径.
    """
    user = (f"上一场话题：{prior_topic}\n\n家长这一轮的新问题：{new_issue_line}\n\n"
            f"助手的回复：{reply}")
    verdict = _ask(_NEW_ISSUE_SYSTEM, user)
    if verdict is not None:
        verdict["kind"] = "new_issue_primary"
    return verdict
