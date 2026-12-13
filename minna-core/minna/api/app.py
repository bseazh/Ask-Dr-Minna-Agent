"""Unified minna-core business API assembling all 6 independent domain routers."""
from __future__ import annotations

import json
import logging
import os
import re
from contextlib import asynccontextmanager
from typing import AsyncIterator

import httpx
from fastapi import Depends, FastAPI, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from minna.db.session import ping_database
from minna.log_setup import configure_minna_logging
from minna.domains.session_center import service as center
from minna.domains.admin_users.router import router as admin_users_router
from minna.domains.auth_consent.router import router as auth_consent_router
from minna.domains.catalog.router import router as catalog_router
from minna.domains.knowledge.router import router as knowledge_router
from minna.domains.memory_commit.router import router as memory_commit_router
from minna.domains.parent_requests.router import router as parent_requests_router
from minna.domains.plans_reports.router import router as plans_reports_router
from minna.domains.safety_admin.router import router as safety_admin_router
from minna.domains.session_center.router import router as session_center_router
from minna.domains.sessions_ledger.router import require_internal_token, router as sessions_ledger_router
from minna.domains.survey_eval.router import router as survey_eval_router
from minna.ov_gateway.router import router as ov_gateway_router
from minna.shared.deps import require_consented_parent
from minna.shared.contracts import ActorContext
from minna.shared.spoken_copy import spoken_copy

DOMAINS = [
    "auth_consent",
    "catalog",
    "knowledge",
    "session_center",
    "sessions_ledger",
    "plans_reports",
    "safety_admin",
]

BRAIN_BASE = os.environ.get("MINNA_BRAIN_API_BASE", "http://127.0.0.1:18100").rstrip("/")


class TextChatRequest(BaseModel):
    message: str
    # Spec 17 BE-3: optional trilingual pin (zh-CN|yue|en). Empty falls back to
    # zh-CN at the brain, keeping text and voice on one reply standard.
    language: str | None = None
    # Spec 18 BE-2: optional multi-turn history ([{role, content}], most recent
    # last). Only the latest 4 user/assistant turns survive and each is clamped
    # to 500 chars before it ever leaves this process; the raw text is never
    # logged here (neither this proxy nor brain logs parent utterances).
    history: list[dict[str, str]] | None = None
    # Spec 19 contract: stable per-page-conversation key. Forwarded as the
    # X-Minna-Session-ID header so brain keys its stage machine on it. Values
    # outside ^[A-Za-z0-9._-]{1,128}$ are ignored (the brain derives a key).
    session_id: str | None = None


_SESSION_ID_PATTERN = re.compile(r"^[A-Za-z0-9._-]{1,128}$")


def _sanitize_session_id(raw: str | None) -> str:
    """Valid session key ('' = absent/invalid so the brain derives one)."""
    value = (raw or "").strip()
    return value if _SESSION_ID_PATTERN.fullmatch(value) else ""


def _sanitize_history(raw: list[dict[str, str]] | None) -> list[dict[str, str]]:
    """Latest-8 user/assistant turns (16 messages), tail 400 chars each.

    Wave 16 Layer 1: the window matches the brain's sliding window and the
    voice agent's ``MAX_CHAT_CTX_ITEMS`` so turn 7+ still carries what was
    said on turn 2. Content is tail-kept (the most recent words win) and the
    structured profile/memory blocks in the brain carry the distilled rest.
    """
    turns: list[dict[str, str]] = []
    for item in (raw or [])[-16:]:
        if not isinstance(item, dict):
            continue
        role = str(item.get("role", "")).strip().lower()
        content = str(item.get("content", "")).strip()
        if role in ("user", "assistant") and content:
            turns.append({"role": role, "content": content[-400:]})
    return turns


class HealthResponse(BaseModel):
    status: str
    store_backend: str
    postgres_ready: bool | None = None
    domains: list[str]
    ladder: list[str]


def _sse_line(payload: dict) -> bytes:
    """One SSE data event (bytes) in the same wire format brain speaks."""
    return ("data: " + json.dumps(payload, ensure_ascii=False) + "\n\n").encode()


logger = logging.getLogger("minna.api.app")
# OV-P4 (P2 review handover): bare minna.* loggers lose every INFO record to
# the missing root handler; attach the shared stderr handler so api.log in the
# eval stack_logs carries the reason codes too (reason codes only, never
# dialogue text — that discipline stays in the callers).
configure_minna_logging()


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Seed the four pilot accounts once per process (Spec 14 T1.1).

    Seeding is idempotent: accounts that already exist with a working password
    are left untouched, so restarts never reset an admin-changed password.
    WP2 step 7: this boot-time pass is the ONLY seeding left — the login and
    user-list handlers no longer seed lazily, and production never seeds at
    all (``default_accounts_enabled`` is forced off there; first staff
    accounts come from ``scripts/bootstrap_staff.py``). A failure here must
    not kill the API.
    """
    try:
        from minna.domains.admin_users import service as admin_users_service
        from minna.shared.store import default_store

        admin_users_service.ensure_default_accounts(default_store)
    except Exception as exc:  # pragma: no cover - PG unreachable at boot
        logger.warning("default account seeding deferred: %s", exc)
    yield


def create_app() -> FastAPI:
    app = FastAPI(
        title="Ask Dr Minna Business API",
        version="0.2.0-wave1",
        description="Domain-isolated business API with dual-mode persistence (memory/postgres).",
        lifespan=lifespan,
    )
    app.include_router(admin_users_router)
    app.include_router(auth_consent_router)
    app.include_router(catalog_router)
    app.include_router(knowledge_router)
    app.include_router(session_center_router)
    app.include_router(sessions_ledger_router)
    app.include_router(plans_reports_router)
    app.include_router(safety_admin_router)
    app.include_router(memory_commit_router)
    app.include_router(parent_requests_router)
    app.include_router(survey_eval_router)
    # Trusted OpenViking gateway (Phase 1, Spec D-5): the only surface that
    # holds the OpenViking root key; every route is internal-token gated.
    app.include_router(ov_gateway_router)

    @app.get(
        "/api/v1/health",
        summary="健康检查：存储后端、PG 就绪与 6 域清单",
        response_model=HealthResponse,
    )
    def health():
        return {
            "status": "ok",
            "store_backend": "postgres",
            "postgres_ready": ping_database(),
            "domains": DOMAINS,
            "ladder": ["L1_TEXT", "L2_WEB_VOICE", "L3_DIGITAL_HUMAN"],
        }

    @app.post(
        "/api/v1/chat/text",
        summary="L1 纯文本问答：经 consent 门禁代理 brain SSE 流（text/event-stream，非 JSON）",
        responses={
            200: {"content": {"text/event-stream": {"schema": {"type": "string"}}}},
            503: {"description": "BRAIN_NOT_CONFIGURED：内部 token 未配置"},
        },
    )
    async def chat_text(
        req: TextChatRequest,
        actor: ActorContext = Depends(require_consented_parent),
    ):
        """L1 pure-text Q&A. Hard-gated by the M2 consent wall; proxies brain SSE.

        Redline: all Q&A goes through brain (:18100) — never a direct LLM call here —
        and neither this proxy nor brain logs the raw parent utterance.
        """
        internal_token = os.environ.get("BRAIN_INTERNAL_TOKEN", "")
        if not internal_token:
            raise HTTPException(status_code=503, detail={"code": "BRAIN_NOT_CONFIGURED"})
        if not req.message.strip():
            raise HTTPException(status_code=400, detail={"code": "EMPTY_MESSAGE"})
        language = (req.language or "").strip()

        # Phase 2 (Spec SCN-15 isolation gate): a session key names ONE
        # conversation owned by ONE parent. Someone else's key is refused here
        # (403) before the brain ever sees it, so neither the answer nor the
        # long-term-memory read can cross parents. An unknown key passes — the
        # brain then keys a fresh session and long-term memory simply has
        # nothing to read.
        session_key = _sanitize_session_id(req.session_id)
        if session_key:
            owner = center.fetch_session_owner(session_key)
            if owner is not None and str(owner.get("user_id")) != actor.user_id:
                raise HTTPException(status_code=403, detail={"code": "SESSION_NOT_OWNED"})

        async def relay() -> AsyncIterator[bytes]:
            # Identity travels as a bare header (no PII beyond the internal user id)
            # so brain can fetch the M8 return-greeting for this parent.
            # Spec 17 BE-3: language rides both the X-Minna-Language header and
            # the body field so text chat matches the voice trilingual standard.
            # Spec 18 BE-2: this is the text channel — the brain applies its
            # wider (1.2s) retrieval budget, and the sanitized history rides in
            # front of the current turn so short follow-ups still hit OpenViking.
            # Spec 19: the stable per-conversation session key rides the
            # X-Minna-Session-ID header (brain keys its stage machine on it).
            headers = {
                "Authorization": f"Bearer {internal_token}",
                "X-Parent-User-Id": actor.user_id,
                "X-Minna-Channel": "text",
                # G-16 (P7): the school id rides along so a guardrail alert
                # reported by the brain lands on the right school.
                "X-School-Id": actor.school_id,
            }
            if session_key:
                headers["X-Minna-Session-ID"] = session_key
            payload = {
                "messages": [
                    *_sanitize_history(req.history),
                    {"role": "user", "content": req.message[:2000]},
                ]
            }
            if language:
                headers["X-Minna-Language"] = language
                payload["language"] = language
            try:
                async with httpx.AsyncClient(timeout=60, trust_env=False) as client:
                    async with client.stream(
                        "POST",
                        f"{BRAIN_BASE}/v1/chat/completions",
                        headers=headers,
                        json=payload,
                    ) as upstream:
                        # Byte-transparent relay: brain's minna_meta frames
                        # (stage=searching / stage=citations) reach the frontend
                        # unchanged; the FE picks them off chunk.minna_meta and
                        # this proxy never parses parent utterances.
                        async for chunk in upstream.aiter_bytes():
                            yield chunk
            except (httpx.HTTPError, httpx.StreamError):
                # Degraded-mode contract (Wave 5 M5): brain unreachable/slow must
                # never crash the ASGI stack or hang the voice client. Emit one
                # explicit SSE error event (speakable retry hint) and close the
                # stream cleanly — the mid-stream case keeps the partial audio
                # already relayed, then still lands on this terminator.
                # T-10 (Phase 1): this is the TEXT channel — the fallback line
                # names Dr Minna, never the voice service.
                yield _sse_line(
                    {
                        "error": {
                            "code": "BRAIN_UNAVAILABLE",
                            "retryable": True,
                            "message": "周博士这会儿有点忙，请稍后再试一次。",
                        }
                    }
                )
                yield b"data: [DONE]\n\n"

        return StreamingResponse(relay(), media_type="text/event-stream")

    @app.get(
        "/api/v1/internal/spoken-copy",
        summary="引擎侧只读：返回客户确认的固定文案（FR-003 / FR-028）",
    )
    def internal_spoken_copy(
        _token: None = Depends(require_internal_token),
    ):
        """Fixed spoken copy for the engine; never routed through the Brain."""
        return spoken_copy()

    return app


app = create_app()
