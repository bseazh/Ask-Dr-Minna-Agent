"""Brain-side client for the trusted OpenViking gateway (Phase 1, D-5).

The brain is a separate process, so it reaches OpenViking over the gateway's
internal routes with the shared ``X-Internal-Token``. It never holds the root
key and never asserts identity: the conversation id is passed through and the
gateway resolves the parent from ``chat_sessions``. Base URL and token are
read at call time (env may be patched by tests between calls).
"""
from __future__ import annotations

import httpx
import json

from minna.ov_gateway import config

SEARCH_PATH = "/api/v1/internal/ov/knowledge/search"
FIND_PATH = "/api/v1/internal/ov/knowledge/find"
CONTENT_PATH = "/api/v1/internal/ov/knowledge/content"
SHELF_PATH = "/api/v1/internal/ov/knowledge/shelf"
MEMORY_RECALL_PATH = "/api/v1/internal/ov/memory/recall"
MEMORY_FACTS_PATH = "/api/v1/internal/ov/memory/facts"


class GatewayUnavailable(Exception):
    """Gateway unreachable / refused; ``reason`` is a short cause code."""

    def __init__(self, message: str, *, status: int | None = None, reason: str = "") -> None:
        super().__init__(message)
        self.status = status
        self.reason = reason or type(message).__name__


def _headers() -> dict[str, str]:
    return {"X-Internal-Token": config.internal_token()}


def _gateway(base: str = "") -> str:
    """Gateway base: explicit argument wins, else the shared config (per call)."""
    return (base or config.gateway_base()).rstrip("/")


async def search(
    query: str,
    *,
    limit: int = 3,
    target_uri: str = "",
    session_id: str = "",
    timeout: float = 6.0,
    base: str = "",
) -> dict:
    """Gateway ``knowledge/search``; returns ``{"sources": [...], "elapsed_ms": int}``."""
    body: dict = {"query": str(query or "")[:200], "limit": max(1, int(limit))}
    if target_uri:
        body["target_uri"] = target_uri
    if session_id:
        body["session_id"] = session_id
    raw = json.dumps(body, ensure_ascii=False).encode("utf-8")
    try:
        async with httpx.AsyncClient(timeout=timeout, trust_env=False) as client:
            r = await client.post(f"{_gateway(base)}{SEARCH_PATH}", content=raw,
                                  headers={**_headers(), "Content-Type": "application/json"})
    except httpx.HTTPError as exc:
        raise GatewayUnavailable(f"gateway unreachable: {type(exc).__name__}", reason="unreachable") from exc
    if r.status_code >= 400:
        raise GatewayUnavailable(
            f"gateway search -> {r.status_code}", status=r.status_code, reason=f"upstream_{r.status_code}")
    payload = r.json()
    result = payload.get("result") or {}
    return {"sources": result.get("sources") or [], "elapsed_ms": int(payload.get("elapsed_ms") or 0)}


async def content(endpoint: str, uri: str, *, session_id: str = "",
                  timeout: float = 6.0, base: str = "") -> str:
    """Gateway ``content/read`` / ``content/overview``; '' means unusable."""
    try:
        async with httpx.AsyncClient(timeout=timeout, trust_env=False) as client:
            r = await client.get(
                f"{_gateway(base)}{CONTENT_PATH}/{endpoint}",
                params={"uri": uri, "session_id": session_id},
                headers=_headers())
    except httpx.HTTPError as exc:
        raise GatewayUnavailable(f"gateway unreachable: {type(exc).__name__}", reason="unreachable") from exc
    if r.status_code != 200:
        return ''
    payload = r.json()
    if str(payload.get('status', '')) != 'ok':
        return ''
    result = payload.get('result')
    return result if isinstance(result, str) else ''


async def recall_memory(
    query: str,
    *,
    session_id: str,
    limit: int = 3,
    timeout: float = 6.0,
    base: str = "",
) -> dict:
    """Gateway ``memory/recall``: top-k episodic memories of this parent.

    Returns ``{"memories": [...], "elapsed_ms": int}``; memories are the
    parent's own committed events, so they only travel over the internal
    route and never reach a log line.
    """
    body = {"query": str(query or "")[:200], "session_id": session_id, "limit": max(1, int(limit))}
    raw = json.dumps(body, ensure_ascii=False).encode("utf-8")
    try:
        async with httpx.AsyncClient(timeout=timeout, trust_env=False) as client:
            r = await client.post(f"{_gateway(base)}{MEMORY_RECALL_PATH}", content=raw,
                                  headers={**_headers(), "Content-Type": "application/json"})
    except httpx.HTTPError as exc:
        raise GatewayUnavailable(f"gateway unreachable: {type(exc).__name__}", reason="unreachable") from exc
    if r.status_code >= 400:
        raise GatewayUnavailable(
            f"gateway recall -> {r.status_code}", status=r.status_code, reason=f"upstream_{r.status_code}")
    payload = r.json()
    result = payload.get("result") or {}
    return {"memories": result.get("memories") or [], "elapsed_ms": int(result.get("elapsed_ms") or 0)}


async def memory_facts(*, session_id: str, timeout: float = 6.0, base: str = "") -> dict:
    """Gateway ``memory/facts``: the durable-facts document of this parent.

    ``{"exists": bool, "length": int, "content": str}``; ``exists`` is False
    for a parent with nothing committed yet.
    """
    try:
        async with httpx.AsyncClient(timeout=timeout, trust_env=False) as client:
            r = await client.get(f"{_gateway(base)}{MEMORY_FACTS_PATH}",
                                 params={"session_id": session_id}, headers=_headers())
    except httpx.HTTPError as exc:
        raise GatewayUnavailable(f"gateway unreachable: {type(exc).__name__}", reason="unreachable") from exc
    if r.status_code >= 400:
        raise GatewayUnavailable(
            f"gateway facts -> {r.status_code}", status=r.status_code, reason=f"upstream_{r.status_code}")
    payload = r.json()
    result = payload.get("result") or {}
    return {
        "exists": bool(result.get("exists")),
        "length": int(result.get("length") or 0),
        "content": str(result.get("content") or ""),
        "mod_time": str(result.get("mod_time") or ""),
    }
