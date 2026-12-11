"""Internal gateway routes (Phase 1, plan route table).

Mounted at ``/api/v1/internal/ov/*`` by ``minna.api.app.create_app``. Every
route requires the shared internal token (same gate as the engine callbacks —
``X-Internal-Token`` against ``MINNA_CORE_INTERNAL_TOKEN``; unset env means
the whole surface answers 503). Callers never see the root key and never
assert identity: parents are resolved from the conversation id they pass.
"""
from __future__ import annotations

import json
import os
import secrets
from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, Response, UploadFile, File
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from minna.ov_gateway import client, config, identity, knowledge, memory, session_manager

router = APIRouter(prefix="/api/v1/internal/ov", tags=["ov-gateway"])


class SearchRequest(BaseModel):
    query: str
    limit: int = 3
    target_uri: str = ""
    session_id: str = ""


class FindRequest(BaseModel):
    query: str
    target_uri: str = config.PRESET_BOOK_PREFIX
    session_id: str = ""
    threshold: float | None = None
    top_k: int | None = None


class CommitResourceRequest(BaseModel):
    temp_file_id: str
    target_uri: str | None = None


class DeleteResourceRequest(BaseModel):
    uri: str


# --- Phase 2: session plane (async commit pipeline) -------------------------

class SessionCreateRequest(BaseModel):
    session_id: str


class SessionMessagesRequest(BaseModel):
    messages: list[dict[str, Any]]


class SessionCommitRequest(BaseModel):
    keep_recent_count: int = 0


class ArchiveRetryRequest(BaseModel):
    expected_messages_sha256: str


# --- Phase 2: memory plane (read side + withdrawal) ------------------------

class MemoryRecallRequest(BaseModel):
    query: str
    session_id: str
    limit: int = 3
    threshold: float | None = None


class MemoryWriteRequest(BaseModel):
    uri: str
    content: str
    session_id: str


class MemoryDeleteRequest(BaseModel):
    user_id: str
    scope: str = "memories"


def require_internal_token(
    x_internal_token: str | None = Header(default=None, alias="X-Internal-Token"),
) -> None:
    """Same shared-secret gate as ``sessions_ledger.router.require_internal_token``.

    Duplicated here (instead of imported) so the gateway surface stays
    independent of the sessions ledger module; the env name and both status
    codes are identical.
    """
    expected = os.environ.get(config.INTERNAL_TOKEN_ENV, "").strip()
    if not expected:
        raise HTTPException(status_code=503, detail={"code": "INTERNAL_AUTH_DISABLED"})
    supplied = x_internal_token or ""
    if not secrets.compare_digest(expected, supplied):
        raise HTTPException(status_code=401, detail={"code": "INTERNAL_AUTH_INVALID"})


def _uri_error(exc: identity.GatewayIdentityError) -> JSONResponse:
    return JSONResponse(status_code=400, content={"code": exc.code, "detail": exc.detail})


def _upstream_error(exc: client.OVUpstreamError) -> JSONResponse:
    client.log_latency("route", status=f"selfhost_error:{exc.reason}", detail=str(exc))
    return JSONResponse(
        status_code=502,
        content={"code": "OV_UPSTREAM_ERROR", "detail": str(exc)[:160]},
    )


@router.post("/knowledge/search", dependencies=[Depends(require_internal_token)])
def knowledge_search(request: SearchRequest, response: Response) -> Any:
    """Full-text context search; parent scope only when ``session_id`` resolves."""
    parent_user_id = ""
    if request.session_id:
        parent_user_id = identity.resolve_parent_user_id(request.session_id)
        if not parent_user_id:
            raise HTTPException(status_code=404, detail={"code": "OV_SESSION_NOT_FOUND"})
    try:
        result = knowledge.search(
            request.query,
            limit=request.limit,
            target_uri=request.target_uri,
            parent_user_id=parent_user_id or None,
        )
    except identity.GatewayIdentityError as exc:
        return _uri_error(exc)
    except client.OVUpstreamError as exc:
        return _upstream_error(exc)
    return {"status": "ok", "result": {"sources": result["sources"]}, "elapsed_ms": result.elapsed_ms}


@router.post("/knowledge/find", dependencies=[Depends(require_internal_token)])
def knowledge_find(request: FindRequest) -> Any:
    """Thresholded book lookup (FC-16); preset tree by default."""
    try:
        result = knowledge.find(
            request.query,
            target_uri=request.target_uri,
            threshold=request.threshold,
            top_k=request.top_k,
        )
    except identity.GatewayIdentityError as exc:
        return _uri_error(exc)
    except client.OVUpstreamError as exc:
        return _upstream_error(exc)
    return {"status": "ok", "result": {"sources": result["sources"]}, "elapsed_ms": result.elapsed_ms}


@router.get("/knowledge/content/read", dependencies=[Depends(require_internal_token)])
def knowledge_content_read(uri: str, session_id: str = "") -> Any:
    parent_user_id = _parent_or_404(session_id) if session_id else None
    try:
        result = knowledge.content_read(uri, parent_user_id=parent_user_id)
    except identity.GatewayIdentityError as exc:
        return _uri_error(exc)
    except client.OVUpstreamError as exc:
        return _upstream_error(exc)
    return {"status": "ok", "result": result}


@router.get("/knowledge/content/overview", dependencies=[Depends(require_internal_token)])
def knowledge_content_overview(uri: str, session_id: str = "") -> Any:
    parent_user_id = _parent_or_404(session_id) if session_id else None
    try:
        result = knowledge.content_overview(uri, parent_user_id=parent_user_id)
    except identity.GatewayIdentityError as exc:
        return _uri_error(exc)
    except client.OVUpstreamError as exc:
        return _upstream_error(exc)
    return {"status": "ok", "result": result}


@router.get("/knowledge/shelf", dependencies=[Depends(require_internal_token)])
def knowledge_shelf(uri: str = identity.RESOURCES_PREFIX) -> Any:
    try:
        entries = knowledge.shelf(uri)
    except identity.GatewayIdentityError as exc:
        return _uri_error(exc)
    except client.OVUpstreamError as exc:
        return _upstream_error(exc)
    return {"status": "ok", "result": {"entries": entries}}


@router.post("/resources/upload", dependencies=[Depends(require_internal_token)])
def resources_upload(file: UploadFile = File(...)) -> Any:
    """Two-step ingest step one: temp upload with the service identity.

    Plain ``def`` like every other route here, so the blocking upstream
    upload (30s budget) runs in Starlette's threadpool instead of freezing
    the event loop the whole business API process shares.
    """
    content = file.file.read()
    try:
        result = knowledge.temp_upload(file.filename or "upload.bin", content)
    except client.OVUpstreamError as exc:
        return _upstream_error(exc)
    return {"status": "ok", "result": result}


@router.post("/resources", dependencies=[Depends(require_internal_token)])
def resources_commit(request: CommitResourceRequest) -> Any:
    """Two-step ingest step two: commit the temp file into the library."""
    try:
        result = knowledge.commit_resource(request.temp_file_id, target_uri=request.target_uri)
    except identity.GatewayIdentityError as exc:
        return _uri_error(exc)
    except client.OVUpstreamError as exc:
        return _upstream_error(exc)
    return {"status": "ok", "result": result}


@router.get("/tasks/{task_id}", dependencies=[Depends(require_internal_token)])
def resources_task(task_id: str) -> Any:
    try:
        result = knowledge.task_status(task_id)
    except identity.GatewayIdentityError as exc:
        return _uri_error(exc)
    except client.OVUpstreamError as exc:
        return _upstream_error(exc)
    return {"status": "ok", "result": result}


@router.delete("/resources", dependencies=[Depends(require_internal_token)])
def resources_delete(uri: str) -> Any:
    try:
        result = knowledge.delete_resource(uri)
    except identity.GatewayIdentityError as exc:
        return _uri_error(exc)
    if not result.get("deleted"):
        client.log_latency(
            "delete", status="selfhost_error:delete_failed", detail="; ".join(result.get("attempts") or []))
        return JSONResponse(
            status_code=502,
            content={"code": "OV_DELETE_FAILED", "detail": "; ".join(result.get("attempts") or [])[:160]},
        )
    return {"status": "ok", "result": result}


def _parent_or_404(session_id: str) -> str:
    parent_user_id = identity.resolve_parent_user_id(session_id)
    if not parent_user_id:
        raise HTTPException(status_code=404, detail={"code": "OV_SESSION_NOT_FOUND"})
    return parent_user_id


def dumps_compact(body: dict[str, Any]) -> bytes:
    """Exposed for tests: the raw-body encoding the gateway forwards."""
    return json.dumps(body, ensure_ascii=False).encode("utf-8")


# ---------------------------------------------------------------------------
# Phase 2 session plane: the async commit pipeline drives these from the
# worker process. Identity is always re-derived from the conversation id, so
# a caller can never address another parent's upstream session.
# ---------------------------------------------------------------------------

@router.post("/sessions/create", dependencies=[Depends(require_internal_token)])
def session_create(request: SessionCreateRequest) -> Any:
    """Create the upstream conversation: 4-type whitelist, auto commit OFF."""
    parent_user_id = _parent_or_404(request.session_id)
    try:
        identity.require_uri_allowed(identity.ov_user_uri(parent_user_id), parent_user_id)
        result = session_manager.create_session(request.session_id, parent_user_id)
    except identity.GatewayIdentityError as exc:
        return _uri_error(exc)
    except client.OVUpstreamError as exc:
        return _upstream_error(exc)
    return {"status": "ok", "result": result}


@router.post("/sessions/{session_id}/messages", dependencies=[Depends(require_internal_token)])
def session_add_messages(session_id: str, request: SessionMessagesRequest) -> Any:
    """Append new turns (batches of 100) to the upstream conversation."""
    parent_user_id = _parent_or_404(session_id)
    try:
        appended = session_manager.add_messages(session_id, parent_user_id, request.messages)
    except identity.GatewayIdentityError as exc:
        return _uri_error(exc)
    except client.OVUpstreamError as exc:
        return _upstream_error(exc)
    return {"status": "ok", "result": {"appended": appended}}


@router.post("/sessions/{session_id}/commit", dependencies=[Depends(require_internal_token)])
def session_commit(session_id: str, request: SessionCommitRequest) -> Any:
    """Two-phase commit, phase one: accepted + task handle, no waiting."""
    parent_user_id = _parent_or_404(session_id)
    try:
        result = session_manager.commit(
            session_id, parent_user_id, keep_recent_count=request.keep_recent_count)
    except identity.GatewayIdentityError as exc:
        return _uri_error(exc)
    except client.OVUpstreamError as exc:
        return _upstream_error(exc)
    return {"status": "ok", "result": result}


@router.get("/sessions/{session_id}/tasks/{task_id}", dependencies=[Depends(require_internal_token)])
def session_task_status(session_id: str, task_id: str) -> Any:
    """One extraction-progress poll for the parent's own commit task."""
    parent_user_id = _parent_or_404(session_id)
    try:
        result = session_manager.task_status(task_id, parent_user_id)
    except identity.GatewayIdentityError as exc:
        return _uri_error(exc)
    except client.OVUpstreamError as exc:
        return _upstream_error(exc)
    return {"status": "ok", "result": result}


@router.get("/sessions/{session_id}/memory_diff", dependencies=[Depends(require_internal_token)])
def session_memory_diff(session_id: str, archive_uri: str) -> Any:
    """Commit diff reduced to counts and memory-type keys (never the text).

    ``archive_uri`` is the one the commit reply handed back and the worker
    stored on the job row; the allowlist check proves it lives inside the
    owning parent's namespace before anything is read. Next to the summary the
    route answers the URIs the diff touched (``changed_uris`` — storage ids,
    never the operation payloads): the pipeline needs them to re-read those
    documents for the child real-name scrub (FC-14).
    """
    parent_user_id = _parent_or_404(session_id)
    try:
        identity.require_uri_allowed(archive_uri, parent_user_id)
        diff = session_manager.read_memory_diff(archive_uri, parent_user_id)
    except identity.GatewayIdentityError as exc:
        return _uri_error(exc)
    except client.OVUpstreamError as exc:
        return _upstream_error(exc)
    return {"status": "ok", "result": {
        "summary": session_manager.summarize_memory_diff(diff),
        "changed_uris": session_manager.memory_diff_targets(diff),
    }}


@router.get("/sessions/{session_id}/archives/{archive_id}", dependencies=[Depends(require_internal_token)])
def session_archive_detail(session_id: str, archive_id: str) -> Any:
    """Archive detail; ``messages_sha256`` authorizes exactly one retry."""
    parent_user_id = _parent_or_404(session_id)
    try:
        result = session_manager.archive_detail(session_id, archive_id, parent_user_id)
    except identity.GatewayIdentityError as exc:
        return _uri_error(exc)
    except client.OVUpstreamError as exc:
        return _upstream_error(exc)
    return {"status": "ok", "result": result}


@router.post("/sessions/{session_id}/archives/{archive_id}/retry", dependencies=[Depends(require_internal_token)])
def session_archive_retry(session_id: str, archive_id: str, request: ArchiveRetryRequest) -> Any:
    """One hash-bound archive retry of a failed extraction."""
    parent_user_id = _parent_or_404(session_id)
    try:
        result = session_manager.retry_archive(
            session_id, archive_id, request.expected_messages_sha256, parent_user_id)
    except identity.GatewayIdentityError as exc:
        return _uri_error(exc)
    except client.OVUpstreamError as exc:
        return _upstream_error(exc)
    return {"status": "ok", "result": result}


@router.delete("/sessions/{session_id}", dependencies=[Depends(require_internal_token)])
def session_delete(session_id: str, user_id: str = "") -> Any:
    """Delete the upstream conversation copy (withdrawal / cleanup).

    The parent always comes from the conversation row (D-8: callers assert
    nothing). The optional ``user_id`` query param exists ONLY for the
    deferred withdrawal purge: by the time it runs, the local conversation row
    is already gone, so the pipeline's stored owner stands in — but (a) if the
    row still exists it must MATCH, and (b) with the row gone the claim is
    accepted only when a pending ``kind='purge'`` job actually binds this
    conversation to that parent, otherwise the delete is refused (403), so no
    caller can rename the owner of a conversation.
    """
    owner = identity.resolve_parent_user_id(session_id)
    user_id = str(user_id or "").strip()
    if owner and user_id and owner != user_id:
        raise HTTPException(status_code=403, detail={"code": "OV_SESSION_OWNER_MISMATCH"})
    if owner:
        parent_user_id = owner
    else:
        # Fallback: the local row is gone. Only the withdrawal queue may
        # nominate an owner here — a pending purge row is the one record that
        # ties this conversation id to this parent. Deferred import, same as
        # ``memory.read_allowed``: the gateway surface stays loadable without
        # the pipeline module.
        from minna.domains.memory_commit import service as memory_commit_service

        if not user_id or not memory_commit_service.has_pending_purge_job(session_id, user_id):
            raise HTTPException(
                status_code=403 if user_id else 404,
                detail={"code": "OV_SESSION_OWNER_MISMATCH" if user_id else "OV_SESSION_NOT_FOUND"},
            )
        parent_user_id = user_id
    if not parent_user_id:
        raise HTTPException(status_code=404, detail={"code": "OV_SESSION_NOT_FOUND"})
    try:
        result = session_manager.delete_session(session_id, parent_user_id)
    except identity.GatewayIdentityError as exc:
        return _uri_error(exc)
    except client.OVUpstreamError as exc:
        return _upstream_error(exc)
    return {"status": "ok", "result": result}


# ---------------------------------------------------------------------------
# Phase 2 memory plane: brain read side + consent-withdrawal deletion.
# ---------------------------------------------------------------------------

@router.post("/memory/recall", dependencies=[Depends(require_internal_token)])
def memory_recall(request: MemoryRecallRequest) -> Any:
    """Top-k episodic memories from the parent's own namespace."""
    parent_user_id = _parent_or_404(request.session_id)
    if not memory.read_allowed(parent_user_id):
        # Per-parent switch off (or unreadable): the empty answer, same shape
        # as "no memory yet", so the conversation proceeds unchanged (D-9).
        return {"status": "ok", "result": {"memories": [], "elapsed_ms": 0}}
    try:
        result = memory.recall_episodic(
            request.query,
            parent_user_id,
            limit=request.limit,
            threshold=request.threshold,
        )
    except identity.GatewayIdentityError as exc:
        return _uri_error(exc)
    except client.OVUpstreamError as exc:
        return _upstream_error(exc)
    return {"status": "ok", "result": result}


@router.get("/memory/facts", dependencies=[Depends(require_internal_token)])
def memory_facts(session_id: str) -> Any:
    """The durable-facts document, fetched once per session restore."""
    parent_user_id = _parent_or_404(session_id)
    if not memory.read_allowed(parent_user_id):
        # Same empty shape as "no memory yet" (D-9 per-parent switch).
        return {"status": "ok", "result": {"exists": False, "length": 0,
                                           "content": "", "mod_time": ""}}
    try:
        result = memory.fetch_facts(parent_user_id)
    except identity.GatewayIdentityError as exc:
        return _uri_error(exc)
    except client.OVUpstreamError as exc:
        return _upstream_error(exc)
    return {"status": "ok", "result": result}


@router.get("/memory/file", dependencies=[Depends(require_internal_token)])
def memory_file(uri: str, session_id: str) -> Any:
    """One raw memory file inside the owning parent's namespace.

    Same D-9 read gate as ``facts``/``recall``: with the per-parent switch off
    (or unreadable) the empty "no memory yet" shape answers and nothing leaves
    the namespace.
    """
    parent_user_id = _parent_or_404(session_id)
    if not memory.read_allowed(parent_user_id):
        return {"status": "ok", "result": {"exists": False, "content": ""}}
    try:
        content = memory.fetch_memory_file(uri, parent_user_id)
    except identity.GatewayIdentityError as exc:
        return _uri_error(exc)
    except client.OVUpstreamError as exc:
        return _upstream_error(exc)
    return {"status": "ok", "result": {"exists": content is not None, "content": content or ""}}


@router.post("/memory/write", dependencies=[Depends(require_internal_token)])
def memory_write(request: MemoryWriteRequest) -> Any:
    """Backfill one memory file (fixed-format six-slot supplement).

    Gated by the same per-parent switch: a parent who turned long-term memory
    off gets no backfill writes either — the pipeline reads ``written`` as a
    refusal, never as a gateway failure.
    """
    parent_user_id = _parent_or_404(request.session_id)
    if not memory.read_allowed(parent_user_id):
        return {"status": "ok", "result": {"written": False}}
    try:
        result = memory.write_memory_file(request.uri, request.content, parent_user_id)
    except identity.GatewayIdentityError as exc:
        return _uri_error(exc)
    except client.OVUpstreamError as exc:
        return _upstream_error(exc)
    return {"status": "ok", "result": {"written": True}}


@router.post("/memory/delete", dependencies=[Depends(require_internal_token)])
def memory_delete(request: MemoryDeleteRequest) -> Any:
    """Delete one parent's committed memories (consent withdrawal).

    The parent id arrives from the consent/withdrawal flow itself (there is no
    conversation id at that point); the route is internal-token gated and the
    URI allowlist still confines the delete to that parent's namespace.
    """
    parent_user_id = str(request.user_id or "").strip()
    if not parent_user_id:
        raise HTTPException(status_code=400, detail={"code": "OV_PARENT_UNRESOLVED"})
    try:
        identity.require_uri_allowed(
            identity.ov_user_uri(parent_user_id, memory.MEMORY_SUBTREE_TAIL), parent_user_id)
        result = memory.delete_parent_memory(parent_user_id, scope=request.scope)
    except identity.GatewayIdentityError as exc:
        return _uri_error(exc)
    except client.OVUpstreamError as exc:
        return _upstream_error(exc)
    return {"status": "ok", "result": {"uri": result["uri"], "deleted": result["deleted"]}}
