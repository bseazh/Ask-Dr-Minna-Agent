"""Library methods of the trusted gateway (Phase 1, D-5 / FC-16).

One function per upstream capability the rest of the repository needs:
search / find / content read+overview / shelf listing / upload / task
polling / delete. Every URI parameter passes the allowlist in
:mod:`minna.ov_gateway.identity` before a request is made, and the identity
is always the service identity (tenant account + service user) except where
an explicit parent user id is resolved from a conversation id by the caller.
"""
from __future__ import annotations

import re
import time
from typing import Any

from minna.ov_gateway import client, config, identity

# Upstream paths (kept here so the router and tests share one table).
SEARCH_PATH = "/api/v1/search/search"
FIND_PATH = "/api/v1/search/find"
CONTENT_READ_PATH = "/api/v1/content/read"
CONTENT_OVERVIEW_PATH = "/api/v1/content/overview"
SHELF_PATH = "/api/v1/fs/ls"
TEMP_UPLOAD_PATH = "/api/v1/resources/temp_upload"
RESOURCES_PATH = "/api/v1/resources"
TASKS_PATH = "/api/v1/tasks"
WEBDAV_RESOURCES_PATH = "/webdav/resources"


class GatewaySearchResult(dict):
    """Plain dict with the latency split the brain latency log needs."""

    @property
    def elapsed_ms(self) -> int:
        return int(self.get("elapsed_ms") or 0)


def _allowed(uri: str, parent_user_id: str | None) -> None:
    identity.require_uri_allowed(uri, parent_user_id)


def search(
    query: str,
    *,
    limit: int = 3,
    target_uri: str = "",
    parent_user_id: str | None = None,
    timeout: float = config.SEARCH_TIMEOUT,
) -> GatewaySearchResult:
    """``POST /api/v1/search/search`` with a raw UTF-8 body.

    Returns ``{"sources": [...], "elapsed_ms": int}``; raises
    :class:`client.OVUpstreamError` on transport/HTTP failure so the caller
    decides how to degrade (KB_FALLBACK_MODE ladder stays in the brain).
    """
    body: dict[str, Any] = {"query": str(query or ""), "limit": max(1, int(limit))}
    if target_uri:
        _allowed(target_uri, parent_user_id)
        body["target_uri"] = target_uri
    raw = _dumps(body)
    started = time.monotonic()
    payload = client.request(
        "POST",
        SEARCH_PATH,
        account=identity.service_account(),
        user=identity.service_user(),
        raw_body=raw,
        timeout=timeout,
    )
    elapsed = int((time.monotonic() - started) * 1000)
    result = payload.get("result") or {}
    sources = result.get("sources") or result.get("resources") or []
    return GatewaySearchResult(sources=list(sources), elapsed_ms=elapsed)


def find(
    query: str,
    *,
    target_uri: str = config.PRESET_BOOK_PREFIX,
    parent_user_id: str | None = None,
    threshold: float | None = None,
    top_k: int | None = None,
    timeout: float = config.SEARCH_TIMEOUT,
) -> GatewaySearchResult:
    """``POST /api/v1/search/find`` with the FC-16 threshold/top-k applied.

    Hits below :func:`config.find_threshold` are dropped and the remaining
    list is capped at :func:`config.find_top_k`. The upstream returns more
    candidates on purpose so the threshold has something to filter.
    """
    _allowed(target_uri, parent_user_id)
    cap = config.find_top_k() if top_k is None else max(1, int(top_k))
    body = {
        "query": str(query or ""),
        "target_uri": target_uri,
        # Ask upstream for extra candidates so the threshold has something
        # to filter instead of silently truncating.
        "limit": cap * 2,
    }
    raw = _dumps(body)
    started = time.monotonic()
    payload = client.request(
        "POST",
        FIND_PATH,
        account=identity.service_account(),
        user=identity.service_user(),
        raw_body=raw,
        timeout=timeout,
    )
    elapsed = int((time.monotonic() - started) * 1000)
    result = payload.get("result") or {}
    sources = result.get("sources") or result.get("resources") or []
    floor = config.find_threshold() if threshold is None else float(threshold)
    kept = [
        hit
        for hit in sources
        if isinstance(hit, dict)
        and isinstance(hit.get("score"), (int, float))
        and float(hit["score"]) >= floor
    ]
    kept.sort(key=lambda hit: float(hit.get("score") or 0.0), reverse=True)
    return GatewaySearchResult(sources=kept[:cap], elapsed_ms=elapsed)


def content_read(
    uri: str,
    *,
    parent_user_id: str | None = None,
    timeout: float = config.READ_TIMEOUT,
) -> dict[str, Any]:
    """``GET /api/v1/content/read`` (L2 full text)."""
    _allowed(uri, parent_user_id)
    payload = client.request(
        "GET",
        CONTENT_READ_PATH,
        account=identity.service_account(),
        user=identity.service_user(),
        params={"uri": uri},
        timeout=timeout,
    )
    return payload.get("result") or {}


def content_overview(
    uri: str,
    *,
    parent_user_id: str | None = None,
    timeout: float = config.READ_TIMEOUT,
) -> dict[str, Any]:
    """``GET /api/v1/content/overview`` (L1 chapter tree)."""
    _allowed(uri, parent_user_id)
    payload = client.request(
        "GET",
        CONTENT_OVERVIEW_PATH,
        account=identity.service_account(),
        user=identity.service_user(),
        params={"uri": uri},
        timeout=timeout,
    )
    return payload.get("result") or {}


def shelf(
    target_uri: str = identity.RESOURCES_PREFIX,
    *,
    timeout: float = config.SHELF_TIMEOUT,
) -> list[dict[str, Any]]:
    """``GET /api/v1/fs/ls`` — directory listing used by the backoffice shelf
    view and the reimport tool. Library scope only, no parent identity."""
    _allowed(target_uri, None)
    payload = client.request(
        "GET",
        SHELF_PATH,
        account=identity.service_account(),
        user=identity.service_user(),
        params={"uri": target_uri},
        timeout=timeout,
    )
    result = payload.get("result")
    if isinstance(result, list):
        # OV 0.5.x fs/ls returns the entry list directly as ``result``.
        return list(result)
    result = result or {}
    entries = result.get("entries") or result.get("items") or []
    return list(entries)


def temp_upload(
    filename: str,
    content: bytes,
    *,
    timeout: float = config.UPLOAD_TIMEOUT,
) -> dict[str, Any]:
    """``POST /api/v1/resources/temp_upload`` — step one of the two-step
    ingest; returns the temp file id the caller then commits."""
    payload = client.request(
        "POST",
        TEMP_UPLOAD_PATH,
        account=identity.service_account(),
        user=identity.service_user(),
        files={"file": (filename, content, "application/octet-stream")},
        timeout=timeout,
    )
    return payload.get("result") or {}


def commit_resource(
    temp_file_id: str,
    *,
    target_uri: str | None = None,
    timeout: float = config.UPLOAD_TIMEOUT,
) -> dict[str, Any]:
    """``POST /api/v1/resources`` — step two of the two-step ingest.

    The caller's ``target_uri`` maps to the upstream ``parent`` field with
    ``create_parent``: 0.5.6 ``AddResourceRequest`` forbids unknown fields, so
    a literal ``uri`` key would fail the whole ingest with a 422.
    """
    body: dict[str, Any] = {"temp_file_id": temp_file_id}
    if target_uri:
        _allowed(target_uri, None)
        body["parent"] = target_uri.rstrip("/")
        body["create_parent"] = True
    payload = client.request(
        "POST",
        RESOURCES_PATH,
        account=identity.service_account(),
        user=identity.service_user(),
        json_body=body,
        timeout=timeout,
    )
    return payload.get("result") or {}


# Task ids are issued by the upstream commit step (``result.task_id``); the
# route interpolates them into the URL, so anything carrying path syntax
# (dots, separators, escapes) is a traversal attempt, not a real id.
_TASK_ID_RE = re.compile(r"^[A-Za-z0-9_-]+$")


def task_status(task_id: str, *, timeout: float = config.DELETE_TIMEOUT) -> dict[str, Any]:
    """``GET /api/v1/tasks/{task_id}`` — parse/commit progress polling."""
    if not _TASK_ID_RE.fullmatch(str(task_id or "")):
        raise identity.GatewayIdentityError(
            "OV_URI_FORBIDDEN", "task_id outside [A-Za-z0-9_-]")
    payload = client.request(
        "GET",
        f"{TASKS_PATH}/{task_id}",
        account=identity.service_account(),
        user=identity.service_user(),
        timeout=timeout,
    )
    return payload.get("result") or {}


def delete_resource(
    uri: str,
    *,
    timeout: float = config.DELETE_TIMEOUT,
) -> dict[str, Any]:
    """Delete a library resource: WebDAV first (root-key header injected by
    ``client``), then the legacy 0.5.x API fallback. ``{"deleted": bool,
    "attempts": [...]}`` mirrors the semantics the worker used to implement
    inline."""
    _allowed(uri, None)
    import httpx

    headers = client.trusted_headers(
        identity.service_account(), identity.service_user()
    )
    attempts: list[str] = []
    # The WebDAV tree mirrors the URI namespace: viking://resources/<path>.
    relative = uri.split(f"{identity.RESOURCES_PREFIX}", 1)[-1]
    dav_path = f"{config.ov_api_base()}{WEBDAV_RESOURCES_PATH}/{relative}"
    try:
        with httpx.Client(trust_env=False, timeout=timeout) as http:
            response = http.delete(dav_path, headers=headers)
            if response.status_code in (200, 204):
                return {"deleted": True, "attempts": attempts + [f"webdav:{response.status_code}"]}
            if response.status_code == 404:
                # Already gone satisfies the no-orphan goal: idempotent success.
                return {"deleted": True, "already_gone": True,
                        "attempts": attempts + ["webdav:404"]}
            attempts.append(f"webdav:{response.status_code}")
    except httpx.HTTPError as exc:
        attempts.append(f"webdav:{type(exc).__name__}")

    try:
        payload = client.request(
            "DELETE",
            RESOURCES_PATH,
            account=identity.service_account(),
            user=identity.service_user(),
            params={"uri": uri, "recursive": "true"},
            timeout=timeout,
        )
        attempts.append("api:ok")
        return {"deleted": True, "attempts": attempts, "result": payload.get("result")}
    except client.OVUpstreamError as exc:
        attempts.append(f"api:{exc.status or exc.reason}")
        return {"deleted": False, "attempts": attempts}


def _dumps(body: dict[str, Any]) -> bytes:
    """JSON bytes with CJK intact (``ensure_ascii=False``) — see
    :func:`client.request` for why the search body must be raw UTF-8."""
    import json

    return json.dumps(body, ensure_ascii=False).encode("utf-8")


def identity_header_names() -> dict[str, str]:
    """Header name table for tests/docs (values are injected in ``client``)."""
    return {
        "account": client.ACCOUNT_HEADER,
        "user": client.USER_HEADER,
        "role": client.ROLE_HEADER,
        "api_key": client.API_KEY_HEADER,
    }
