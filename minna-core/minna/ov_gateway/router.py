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

from minna.ov_gateway import client, config, identity, knowledge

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
