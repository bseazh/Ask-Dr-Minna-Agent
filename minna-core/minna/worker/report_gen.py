"""Async post-session report worker (Spec 06 Step 2, M8).

Mirrors the PostgreSQL ``job_queue`` contract from Spec 01 with an in-process
Local Adapter, so the domain API never blocks the hang-up path: the endpoint
enqueues a job and the queue is drained by this worker (synchronously in the
local adapter for tests, or by a background loop against PG in production).

Dual-mode backends (Spec 00 discipline #3 — always testable offline):
  * ``LlmReportBackend``  — DashScope chat completion when env-configured.
  * ``LocalReportBackend`` — deterministic template composer (default/fallback).

Privacy redline: job payloads NEVER carry raw transcripts. Only pre-redacted
hints travel through the queue: short topic labels, message counts and
durations. Reports are per-parent summaries built from those hints.
"""
from __future__ import annotations

import json
import os
import re
from collections import deque
from dataclasses import dataclass, field
from typing import Any

import httpx

from minna.brain.prompts import (
    DR_MINNA_OUTPUT_RULES,
    RETURN_GREETING_TEMPLATE,
    validate_style,
)
from minna.shared.store import new_id, utc_now_iso

REPORT_JOB_TYPE = "generate_session_report"


@dataclass
class ReportJob:
    """One queue row; payload is redacted by construction."""

    job_id: str
    session_id: str
    user_id: str
    school_id: str
    duration_seconds: int
    message_count: int
    topic_hints: list[str] = field(default_factory=list)
    plan_title: str | None = None
    status: str = "pending"  # pending -> running -> done | failed
    attempts: int = 0
    error: str | None = None
    report: dict[str, Any] | None = None
    created_at: str = field(default_factory=utc_now_iso)

    def payload(self) -> dict[str, Any]:
        """Redacted payload — raw transcript text is structurally impossible here."""
        return {
            "job_type": REPORT_JOB_TYPE,
            "session_id": self.session_id,
            "duration_seconds": self.duration_seconds,
            "message_count": self.message_count,
            "topic_hints": self.topic_hints,
            "plan_title": self.plan_title,
        }


class LocalJobQueue:
    """In-process mirror of the PG ``job_queue`` semantics (enqueue/claim/finish).

    Production swaps this for ``SELECT ... FOR UPDATE SKIP LOCKED`` without
    changing any caller contract.
    """

    def __init__(self) -> None:
        self._jobs: deque[ReportJob] = deque()

    def enqueue(self, job: ReportJob) -> ReportJob:
        self._jobs.append(job)
        return job

    def claim_next(self) -> ReportJob | None:
        for job in self._jobs:
            if job.status == "pending":
                job.status = "running"
                job.attempts += 1
                return job
        return None

    def pending_count(self) -> int:
        return sum(1 for j in self._jobs if j.status == "pending")

    def jobs(self) -> list[ReportJob]:
        return list(self._jobs)

    def clear(self) -> None:
        self._jobs.clear()


job_queue = LocalJobQueue()


class LocalReportBackend:
    """Deterministic template composer — the always-available fallback."""

    def generate(self, job: ReportJob) -> dict[str, Any]:
        topics = "、".join(job.topic_hints) if job.topic_hints else "亲子交流"
        empathy = (
            "这段时间你一边处理自己的事，一边还愿意留意孩子的感受，"
            "这份坚持本身已经是很重要的支持。"
        )
        if job.plan_title:
            next_step = (
                f"可以按你们定下的《{job.plan_title}》先试一小步，"
                "把试的过程记下来，下次我们一起回顾。"
            )
        else:
            next_step = "可以先试一个小改变：今晚把孩子让你意外的一个瞬间记下来，下次我们一起看。"
        return {
            "core_concern_zh": (
                f"本次交流围绕「{topics}」展开，共 {job.message_count} 轮对话，"
                f"时长约 {job.duration_seconds} 秒。"
            ),
            "empathy_affirmation_zh": empathy,
            "next_step_zh": next_step,
            "backend": "local_template",
        }


class LlmReportBackend:
    """DashScope backend; any failure falls back to the local adapter."""

    def __init__(self) -> None:
        self.base_url = os.environ.get("DASHSCOPE_BASE_URL", "").rstrip("/")
        self.api_key = os.environ.get("DASHSCOPE_API_KEY", "")
        self.model = os.environ.get("LLM_MODEL", "qwen-plus")

    @property
    def available(self) -> bool:
        return bool(self.base_url and self.api_key)

    def generate(self, job: ReportJob) -> dict[str, Any]:
        if not self.available:
            raise RuntimeError("llm_backend_not_configured")
        # Only the redacted payload is sent upstream — never a raw transcript.
        system = (
            "你是Ask Dr Minna的报告撰写助手。根据脱敏后的会话线索，输出严格的JSON对象，"
            "字段：core_concern_zh（核心困扰，一句话）、empathy_affirmation_zh（共情肯定，一句话）、"
            "next_step_zh（下一步尝试，一句话）。\n" + DR_MINNA_OUTPUT_RULES
        )
        prompt = (
            "脱敏会话线索（不含任何原文）：\n" + json.dumps(job.payload(), ensure_ascii=False)
        )
        response = httpx.post(
            f"{self.base_url}/chat/completions",
            headers={"Authorization": f"Bearer {self.api_key}"},
            json={
                "model": self.model,
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": prompt},
                ],
                "max_tokens": 320,
                "temperature": 0.3,
            },
            timeout=8,
            trust_env=False,  # local proxies hijack domestic TLS (voice-stack pitfall)
        )
        response.raise_for_status()
        content = response.json()["choices"][0]["message"]["content"]
        match = re.search(r"\{.*\}", content, re.DOTALL)
        if not match:
            raise ValueError("llm_report_not_json")
        fields = json.loads(match.group(0))
        return {
            "core_concern_zh": str(fields.get("core_concern_zh", "")).strip(),
            "empathy_affirmation_zh": str(fields.get("empathy_affirmation_zh", "")).strip(),
            "next_step_zh": str(fields.get("next_step_zh", "")).strip(),
            "backend": "llm",
        }


def _resolve_backend() -> Any:
    """Pick the LLM backend when configured, else the local adapter."""
    llm = LlmReportBackend()
    if llm.available:
        return llm
    return LocalReportBackend()


def compose_report(job: ReportJob, backend: Any | None = None) -> dict[str, Any]:
    """Generate the structured report for one job and style-check the copy."""
    chosen = backend if backend is not None else _resolve_backend()
    try:
        fields = chosen.generate(job)
    except Exception:
        # Dual-mode discipline: external service unavailable -> local adapter.
        fields = LocalReportBackend().generate(job)

    summary_spoken = fields["empathy_affirmation_zh"] + fields["next_step_zh"]
    style = validate_style(summary_spoken)

    greeting_zh = None
    if job.plan_title:
        greeting_zh = RETURN_GREETING_TEMPLATE.format(plan_title=job.plan_title)

    return {
        "report_id": new_id("rpt"),
        "job_id": job.job_id,
        "session_id": job.session_id,
        "user_id": job.user_id,
        "school_id": job.school_id,
        "status": "ready",
        "summary": {
            "core_concern_zh": fields["core_concern_zh"],
            "empathy_affirmation_zh": fields["empathy_affirmation_zh"],
            "next_step_zh": fields["next_step_zh"],
        },
        "style_check_passed": style["passed"],
        "style_violations": style["violations"],
        "return_greeting_zh": greeting_zh,
        "generated_by": fields["backend"],
        "created_at": utc_now_iso(),
    }


def run_pending_jobs(limit: int = 10, backend: Any | None = None) -> list[str]:
    """Drain pending jobs (sync in local adapter; a background loop in prod)."""
    processed: list[str] = []
    for _ in range(limit):
        job = job_queue.claim_next()
        if job is None:
            break
        try:
            job.report = compose_report(job, backend)
            job.status = "done"
        except Exception as exc:  # keep the queue alive for the next tick
            job.status = "failed"
            job.error = f"{type(exc).__name__}: {exc}"
        processed.append(job.job_id)
    return processed


def build_report_job_from_session(
    *,
    session: dict[str, Any],
    message_count: int,
    topic_hints: list[str],
    plan_title: str | None,
) -> ReportJob:
    """Assemble a redacted job from session facts (no raw transcript passes)."""
    return ReportJob(
        job_id=new_id("job"),
        session_id=session["id"],
        user_id=session["user_id"],
        school_id=session["school_id"],
        duration_seconds=int(session.get("billable_seconds") or 0),
        message_count=message_count,
        topic_hints=topic_hints,
        plan_title=plan_title,
    )


def reset_worker_state() -> None:
    """Test helper: clear the in-memory queue between domain tests."""
    job_queue.clear()
