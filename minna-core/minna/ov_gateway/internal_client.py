"""HTTP client for OUR OWN trusted gateway routes (Phase 2).

The worker is a separate process and the business rules in
``minna.domains.memory_commit`` run outside the business API process, so every
OpenViking touch they need goes over ``/api/v1/internal/ov/*`` with the shared
``X-Internal-Token`` — exactly the rule Phase 1 set for the ingest worker
(``worker/ov_ingest.py``): only the gateway process holds the OpenViking root
key; nobody else dials the upstream directly.

Base URL and token are read at call time (env may be patched between calls).
Failures normalize into :class:`GatewayUnavailable` with a short reason code;
nothing here logs request bodies (they carry conversation or memory text).
"""
from __future__ import annotations

import httpx
import json
from typing import Any

from minna.ov_gateway import config

SESSIONS_PATH = "/api/v1/internal/ov/sessions"
MEMORY_RECALL_PATH = "/api/v1/internal/ov/memory/recall"
MEMORY_FACTS_PATH = "/api/v1/internal/ov/memory/facts"
MEMORY_FILE_PATH = "/api/v1/internal/ov/memory/file"
MEMORY_WRITE_PATH = "/api/v1/internal/ov/memory/write"
MEMORY_DELETE_PATH = "/api/v1/internal/ov/memory/delete"

DEFAULT_TIMEOUT = 10.0


class GatewayUnavailable(Exception):
    """Gateway unreachable / refused; ``reason`` is a short cause code."""

    def __init__(self, message: str, *, status: int | None = None, reason: str = "") -> None:
        super().__init__(message)
        self.status = status
        self.reason = reason or type(message).__name__


def _headers() -> dict[str, str]:
    return {"X-Internal-Token": config.internal_token()}


def gateway_base() -> str:
    return config.gateway_base().rstrip("/")


def request(
    method: str,
    path: str,
    *,
    json_body: dict[str, Any] | None = None,
    params: dict[str, Any] | None = None,
    timeout: float = DEFAULT_TIMEOUT,
) -> dict[str, Any]:
    """One gateway call; returns the ``result`` object of the reply.

    Non-2xx answers raise :class:`GatewayUnavailable`; 404 raises with
    ``reason="not_found"`` so callers can distinguish "absent" from "broken".
    """
    url = f"{gateway_base()}{path}"
    try:
        with httpx.Client(trust_env=False, timeout=timeout) as client:
            response = client.request(method, url, headers=_headers(),
                                      json=json_body, params=params)
    except httpx.HTTPError as exc:
        raise GatewayUnavailable(
            f"gateway unreachable: {type(exc).__name__}", reason="unreachable") from exc
    if response.status_code >= 400:
        reason = "not_found" if response.status_code == 404 else f"gateway_{response.status_code}"
        raise GatewayUnavailable(
            f"gateway {method} {path} -> {response.status_code}",
            status=response.status_code, reason=reason)
    try:
        payload = response.json()
    except ValueError as exc:
        raise GatewayUnavailable("gateway returned non-JSON body", reason="non_json") from exc
    result = payload.get("result")
    return result if isinstance(result, dict) else {}


def create_session(session_id: str, timeout: float = DEFAULT_TIMEOUT) -> dict[str, Any]:
    return request("POST", f"{SESSIONS_PATH}/create",
                   json_body={"session_id": session_id}, timeout=timeout)


def add_messages(session_id: str, messages: list[dict[str, str]], timeout: float = 20.0) -> dict[str, Any]:
    return request("POST", f"{SESSIONS_PATH}/{session_id}/messages",
                   json_body={"messages": messages}, timeout=timeout)


def commit_session(session_id: str, keep_recent_count: int = 0, timeout: float = DEFAULT_TIMEOUT) -> dict[str, Any]:
    return request("POST", f"{SESSIONS_PATH}/{session_id}/commit",
                   json_body={"keep_recent_count": int(keep_recent_count)}, timeout=timeout)


def task_status(session_id: str, task_id: str, timeout: float = DEFAULT_TIMEOUT) -> dict[str, Any]:
    return request("GET", f"{SESSIONS_PATH}/{session_id}/tasks/{task_id}", timeout=timeout)


def memory_diff_summary(session_id: str, archive_uri: str, timeout: float = DEFAULT_TIMEOUT) -> dict[str, Any]:
    return request("GET", f"{SESSIONS_PATH}/{session_id}/memory_diff",
                   params={"archive_uri": archive_uri}, timeout=timeout)


def archive_detail(session_id: str, archive_id: str, timeout: float = DEFAULT_TIMEOUT) -> dict[str, Any]:
    return request("GET", f"{SESSIONS_PATH}/{session_id}/archives/{archive_id}", timeout=timeout)


def retry_archive(
    session_id: str, archive_id: str, expected_messages_sha256: str,
    timeout: float = DEFAULT_TIMEOUT,
) -> dict[str, Any]:
    return request(
        "POST", f"{SESSIONS_PATH}/{session_id}/archives/{archive_id}/retry",
        json_body={"expected_messages_sha256": expected_messages_sha256}, timeout=timeout)


def delete_session(session_id: str, user_id: str | None = None,
                   timeout: float = DEFAULT_TIMEOUT) -> dict[str, Any]:
    """Delete the upstream conversation copy.

    ``user_id`` is the pipeline's stored owner, used only when the local
    conversation row is already gone (the deferred withdrawal purge); the
    gateway refuses a mismatch, so a caller still cannot rename the owner.
    """
    params = {"user_id": user_id} if user_id else None
    return request("DELETE", f"{SESSIONS_PATH}/{session_id}", params=params, timeout=timeout)


def recall(query: str, session_id: str, limit: int = 3, timeout: float = DEFAULT_TIMEOUT) -> dict[str, Any]:
    raw = json.dumps({"query": str(query or "")[:200], "session_id": session_id,
                      "limit": max(1, int(limit))}, ensure_ascii=False).encode("utf-8")
    url = f"{gateway_base()}{MEMORY_RECALL_PATH}"
    try:
        with httpx.Client(trust_env=False, timeout=timeout) as client:
            response = client.post(url, content=raw,
                                   headers={**_headers(), "Content-Type": "application/json"})
    except httpx.HTTPError as exc:
        raise GatewayUnavailable(
            f"gateway unreachable: {type(exc).__name__}", reason="unreachable") from exc
    if response.status_code >= 400:
        raise GatewayUnavailable(
            f"gateway recall -> {response.status_code}",
            status=response.status_code, reason=f"gateway_{response.status_code}")
    payload = response.json()
    result = payload.get("result") or {}
    return result if isinstance(result, dict) else {"memories": [], "elapsed_ms": 0}


def facts(session_id: str, timeout: float = DEFAULT_TIMEOUT) -> dict[str, Any]:
    return request("GET", MEMORY_FACTS_PATH, params={"session_id": session_id}, timeout=timeout)


def memory_file(uri: str, session_id: str, timeout: float = DEFAULT_TIMEOUT) -> dict[str, Any]:
    return request("GET", MEMORY_FILE_PATH,
                   params={"uri": uri, "session_id": session_id}, timeout=timeout)


def write_memory(uri: str, content: str, session_id: str, timeout: float = 20.0) -> dict[str, Any]:
    return request("POST", MEMORY_WRITE_PATH,
                   json_body={"uri": uri, "content": content, "session_id": session_id},
                   timeout=timeout)


def delete_parent_memory(user_id: str, scope: str = "memories", timeout: float = DEFAULT_TIMEOUT) -> dict[str, Any]:
    return request("POST", MEMORY_DELETE_PATH,
                   json_body={"user_id": user_id, "scope": scope}, timeout=timeout)
