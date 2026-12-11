"""Internal session-center surface (engine / brain / voice agent callers).

All endpoints sit behind the shared internal token gate (Spec 05 Step 3
machinery reused from ``sessions_ledger``): an unset token disables the whole
surface with 503 INTERNAL_AUTH_DISABLED, so a misconfigured deployment can
never bypass it.

- ``POST /api/v1/internal/sessions/{id}/messages`` — server-side archive
  write for one conversation turn (FR-022).
- ``GET/PUT /api/v1/internal/sessions/{id}/memory`` — the brain's durable
  dialogue memory (FR-021 / D-21).
- ``GET /api/v1/internal/sessions/{id}/owner`` — the trusted parent identity
  bound to a conversation id (FR-020 / D-05).
- ``GET /api/v1/internal/sessions/{id}/transcript`` — read-only archive
  read-back the brain refills its online context from after a restart
  (Phase 3 / D-4).
"""
from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from minna.domains.session_center import service as center
from minna.domains.sessions_ledger.router import require_internal_token

router = APIRouter(tags=["domain:session_center"])


class ArchiveMessageRequest(BaseModel):
    role: Literal["parent", "minna"]
    content: str = Field(min_length=1)
    # minna replies repeat the parent turn's number; parent turns may omit it
    # (the center allocates the next number).
    turn_no: int | None = Field(default=None, ge=1)
    asr_ms: int | None = Field(default=None, ge=0)
    first_token_ms: int | None = Field(default=None, ge=0)
    tts_first_chunk_ms: int | None = Field(default=None, ge=0)
    total_ms: int | None = Field(default=None, ge=0)
    citations: dict[str, Any] | list[Any] | None = None
    model_version: str | None = None
    language: str | None = None


class ArchiveMessageResponse(BaseModel):
    message_id: str
    session_id: str
    turn_no: int
    persisted: Literal[True]


class MemoryReadResponse(BaseModel):
    session_id: str
    found: bool
    stage: str | None = None
    facts: dict[str, Any] = {}
    summary: str = ""
    updated_at: str | None = None


class MemoryWriteRequest(BaseModel):
    stage: str | None = None
    facts: dict[str, Any] = {}
    summary: str = ""


class MemoryWriteResponse(BaseModel):
    session_id: str
    persisted: Literal[True]


class SessionOwnerResponse(BaseModel):
    session_id: str
    user_id: str
    school_id: str
    mode: str
    channel: str | None
    status: str


class TranscriptTurn(BaseModel):
    role: Literal["parent", "minna"]
    content: str
    turn_no: int


class TranscriptResponse(BaseModel):
    session_id: str
    found: bool
    turns: list[TranscriptTurn] = []


def _not_found(session_id: str) -> HTTPException:
    return HTTPException(status_code=404, detail={"code": "SESSION_NOT_FOUND", "session_id": session_id})


@router.post(
    "/api/v1/internal/sessions/{session_id}/messages",
    summary="内部接口：服务端写入一轮对话记录（FR-022 会话档案）",
    response_model=ArchiveMessageResponse,
)
def internal_append_archive_message(
    session_id: str,
    req: ArchiveMessageRequest,
    _token: None = Depends(require_internal_token),
):
    try:
        result = center.append_archive_message(
            session_id=session_id,
            role=req.role,
            content=req.content,
            turn_no=req.turn_no,
            asr_ms=req.asr_ms,
            first_token_ms=req.first_token_ms,
            tts_first_chunk_ms=req.tts_first_chunk_ms,
            total_ms=req.total_ms,
            citations=req.citations,
            model_version=req.model_version,
            language=req.language,
        )
    except center.SessionNotFoundError:
        raise _not_found(session_id) from None
    return {**result, "persisted": True}


@router.get(
    "/api/v1/internal/sessions/{session_id}/memory",
    summary="内部接口：大脑每轮开始时读取对话记忆（FR-021）",
    response_model=MemoryReadResponse,
)
def internal_get_memory(
    session_id: str,
    _token: None = Depends(require_internal_token),
):
    memory = center.get_memory(session_id)
    if memory is None:
        return {"session_id": session_id, "found": False}
    return {
        "session_id": session_id,
        "found": True,
        "stage": memory["stage"],
        "facts": memory["facts"],
        "summary": memory["summary"],
        "updated_at": memory["updated_at"],
    }


@router.put(
    "/api/v1/internal/sessions/{session_id}/memory",
    summary="内部接口：大脑回答后写回对话记忆（FR-021 / D-21）",
    response_model=MemoryWriteResponse,
)
def internal_put_memory(
    session_id: str,
    req: MemoryWriteRequest,
    _token: None = Depends(require_internal_token),
):
    try:
        center.put_memory(session_id=session_id, stage=req.stage, facts=req.facts, summary=req.summary)
    except center.SessionNotFoundError:
        raise _not_found(session_id) from None
    return {"session_id": session_id, "persisted": True}


@router.get(
    "/api/v1/internal/sessions/{session_id}/owner",
    summary="内部接口：会话号对应的可信家长身份（FR-020 / D-05）",
    response_model=SessionOwnerResponse,
)
def internal_get_session_owner(
    session_id: str,
    _token: None = Depends(require_internal_token),
):
    owner = center.fetch_session_owner(session_id)
    if owner is None:
        raise _not_found(session_id)
    return {
        "session_id": session_id,
        "user_id": owner["user_id"],
        "school_id": owner["school_id"],
        "mode": owner["mode"],
        "channel": owner.get("channel"),
        "status": owner["status"],
    }


@router.get(
    "/api/v1/internal/sessions/{session_id}/transcript",
    summary="内部接口：会话档案回读（Phase 3 / D-4 大脑上下文重建）",
    response_model=TranscriptResponse,
)
def internal_get_session_transcript(
    session_id: str,
    _token: None = Depends(require_internal_token),
):
    """Read-only companion of the archive write: the brain refills its online
    context from here after a restart. An unknown session is a
    ``found=False`` payload (the caller degrades), not a 404."""
    return center.fetch_session_transcript(session_id)
