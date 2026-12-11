"""Outbound OpenViking HTTP client of the trusted gateway (Phase 1, D-5).

Everything that leaves this module towards OpenViking goes through
:func:`request`: root key injection, the three trusted identity headers,
raw UTF-8 body forwarding and error normalization. The root key is never
logged and never returned; latency logging carries a query fingerprint
(``sha256[:16]``) only, never the query text or any conversation content.
"""
from __future__ import annotations

import hashlib
import httpx
import logging
import time
from typing import Any

from minna.ov_gateway import config

logger = logging.getLogger("minna.ov_gateway")

ACCOUNT_HEADER = "X-OpenViking-Account"
USER_HEADER = "X-OpenViking-User"
# Trusted-mode role assertion (OV docs: only ``user`` or ``admin`` are
# accepted). The gateway always asserts ``user`` — it never claims admin.
ROLE_HEADER = "X-OpenViking-Role"
API_KEY_HEADER = "X-API-Key"

DEFAULT_TIMEOUT = 10.0


class OVUpstreamError(Exception):
    """Normalized upstream failure; ``reason`` carries a short cause code.

    ``upstream_code`` is the ``error.code`` the upstream error body named
    (``None`` when the body carried none or could not be parsed): a bare HTTP
    status alone is not enough to decide "this thing does not exist", so the
    idempotent-success paths key on this code instead.
    """

    def __init__(
        self,
        message: str,
        *,
        status: int | None = None,
        reason: str = "",
        upstream_code: str | None = None,
    ) -> None:
        super().__init__(message)
        self.status = status
        self.reason = reason or f"{type(message).__name__}"
        self.upstream_code = upstream_code


def trusted_headers(
    account: str | None = None,
    user: str | None = None,
    *,
    role: str = "user",
) -> dict[str, str]:
    """Headers every self-hosted OpenViking call must carry.

    ``X-API-Key`` is the instance root key (trusted mode) and is omitted when
    unset, which keeps the client working against a dev-mode instance too —
    that dual compatibility is what step 1.9 (health watchdog) relies on.
    """
    headers: dict[str, str] = {
        ACCOUNT_HEADER: account or config.account(),
        USER_HEADER: user or config.service_user(),
        ROLE_HEADER: role,
    }
    key = config.root_api_key()
    if key:
        headers[API_KEY_HEADER] = key
    return headers


def fingerprint(text: str | None) -> str:
    """``sha256[:16]`` of ``text``; the only form a query may take in logs."""
    if not text:
        return ""
    return hashlib.sha256(str(text).encode("utf-8")).hexdigest()[:16]


def upstream_error_code(response: httpx.Response) -> str | None:
    """``error.code`` of an OpenViking error body; ``None`` when absent.

    The 0.5.x instance answers ``{"error": {"code": "NOT_FOUND", ...}}``; a
    route-level 404 (plain body, non-dict ``error`` or non-JSON body) carries
    no code, and callers must treat that as "unknown failure", not as proof
    that the resource never existed.
    """
    try:
        payload = response.json()
    except ValueError:
        return None
    error = payload.get("error") if isinstance(payload, dict) else None
    if isinstance(error, dict) and error.get("code"):
        return str(error["code"])
    return None


def log_latency(
    event: str,
    *,
    status: str,
    query: str | None = None,
    elapsed_ms: int = 0,
    detail: str = "",
) -> None:
    """Latency/health log line: status prefix + fingerprint only.

    ``status`` keeps the two prefixes the voice e2e gate matches on
    (``selfhost_error:`` and ``error:``) so a dead upstream still reads as a
    SKIP in ``e2e_livekit_voice_verify.py`` instead of a red run.
    """
    logger.info(
        "ov_gateway %s status=%s query_sha256=%s elapsed_ms=%s detail=%s",
        event,
        status,
        fingerprint(query),
        elapsed_ms,
        str(detail)[:120],
    )


def request(
    method: str,
    path: str,
    *,
    account: str | None = None,
    user: str | None = None,
    params: dict[str, Any] | None = None,
    json_body: dict[str, Any] | None = None,
    raw_body: bytes | None = None,
    files: Any = None,
    data: dict[str, Any] | None = None,
    timeout: float = DEFAULT_TIMEOUT,
) -> dict[str, Any]:
    """One OpenViking call, normalized.

    ``raw_body`` forwards bytes untouched — httpx's ``json=`` ASCII-escapes
    CJK, which made the self-hosted instance miss hits and even 504 (see the
    historical note on ``brain/knowledge.py::_selfhost_search``), so search
    bodies must always take this path.
    """
    base = config.ov_api_base()
    url = f"{base}{path}"
    headers = trusted_headers(account, user)
    if raw_body is not None:
        headers["Content-Type"] = "application/json"
    started = time.monotonic()
    try:
        with httpx.Client(trust_env=False, timeout=timeout) as client:
            response = client.request(
                method,
                url,
                headers=headers,
                params=params,
                content=raw_body,
                json=json_body,
                files=files,
                data=data,
            )
    except httpx.HTTPError as exc:
        elapsed = int((time.monotonic() - started) * 1000)
        raise OVUpstreamError(
            f"openviking unreachable: {type(exc).__name__}",
            reason="unreachable",
        ) from exc
    elapsed = int((time.monotonic() - started) * 1000)
    if response.status_code >= 400:
        raise OVUpstreamError(
            f"openviking {method} {path} -> {response.status_code}",
            status=response.status_code,
            reason=f"upstream_{response.status_code}",
            upstream_code=upstream_error_code(response),
        )
    try:
        body = response.json()
    except ValueError as exc:
        raise OVUpstreamError(
            f"openviking {method} {path} returned non-JSON body",
            status=response.status_code,
            reason="non_json",
        ) from exc
    logger.info(
        "ov_gateway %s %s status=ok elapsed_ms=%s",
        method,
        path,
        elapsed,
    )
    return body if isinstance(body, dict) else {"result": body}
