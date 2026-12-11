"""Session-plane methods of the trusted gateway (Phase 2, Spec D-6).

Every function here acts **as the parent** (``X-OpenViking-User`` = the parent
user id resolved from the conversation id): the ``viking://user/{parent}/``
namespace OpenViking writes memories into is keyed by that header, so the
gateway must not use the service identity for session or memory calls.

Contract proven against the local 0.5.6 dev instance (2026-12-10 probe,
account ``dr-minna-eval``):

- explicit create with ``auto_commit_policy: null`` disables auto commit; a
  duplicate create answers 409 and is recovered with ``PATCH /config``;
- messages are written in batches of at most 100
  (``POST /sessions/{id}/messages/batch``);
- the two-phase commit returns ``task_id`` + ``archive_uri`` and returns
  immediately (``status: "accepted"``); extraction is polled through
  ``GET /tasks/{task_id}`` (``accepted → pending → running → completed``,
  an empty session ends ``skipped``);
- ``memory_diff.json`` is only readable over HTTP:
  ``GET /api/v1/content/read?uri={archive_uri}/memory_diff.json&raw=true``;
- a failed archive is retried with ``POST .../archives/{archive_id}/retry``
  and the ``expected_messages_sha256`` from ``GET .../archives/{archive_id}``;
- backfill is ``POST /api/v1/content/write``, single deletes are
  ``DELETE /api/v1/fs?uri=...`` (``recursive=true`` for directories).

No function here logs or stores message or memory content: only ids, counts,
status codes and short reason codes cross this layer's log lines.
"""
from __future__ import annotations

import json
import re
import time
from typing import Any

from minna.ov_gateway import client, config, identity, knowledge

# Upstream paths (the session plane; the library plane lives in knowledge.py).
SESSIONS_PATH = "/api/v1/sessions"
SESSION_CONFIG_PATH = "/api/v1/sessions/{session_id}/config"
MESSAGES_BATCH_PATH = "/api/v1/sessions/{session_id}/messages/batch"
COMMIT_PATH = "/api/v1/sessions/{session_id}/commit"
ARCHIVE_PATH = "/api/v1/sessions/{session_id}/archives/{archive_id}"
ARCHIVE_RETRY_PATH = ARCHIVE_PATH + "/retry"
CONTENT_WRITE_PATH = "/api/v1/content/write"
FS_PATH = "/api/v1/fs"
FS_STAT_PATH = "/api/v1/fs/stat"

# Diff file the commit archive carries; only its operation counts are read.
MEMORY_DIFF_NAME = "memory_diff.json"

# The four memory types the product is allowed to let OpenViking extract
# (Spec D-6). ``experiences``/``cases``/``trajectories`` must NOT appear:
# enabling them would activate the case/trajectory plane we deliberately keep
# off. ``working_memory`` stays disabled as well.
MEMORY_TYPES: tuple[str, ...] = ("profile", "preferences", "entities", "events")

# Upstream ``BatchAddMessageRequest`` hard cap.
BATCH_MESSAGE_LIMIT = 100

# Sessions and archives are interpolated into URL paths by this module, so
# both must be proven path-safe before a request is built. Session ids are our
# own chat session ids; archive ids come from the upstream commit reply.
SESSION_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,119}$")
ARCHIVE_ID_RE = re.compile(r"^archive_[0-9]{1,12}$")
# The commit reply's ``messages_sha256`` (64 lowercase hex) is echoed back on
# retry; the upstream rejects anything else.
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")

# Poll/retry budgets for the worker tick (seconds). A tick must never block on
# extraction: single-call timeouts only, no internal waiting loops.
COMMIT_TIMEOUT = 10.0
POLL_TIMEOUT = 6.0
WRITE_TIMEOUT = 10.0


def _require_session_id(session_id: str) -> str:
    value = str(session_id or "")
    if not SESSION_ID_RE.fullmatch(value):
        raise identity.GatewayIdentityError(
            "OV_SESSION_ID_INVALID", "session id outside [A-Za-z0-9._:-]")
    return value


def _require_archive_id(archive_id: str) -> str:
    value = str(archive_id or "")
    if not ARCHIVE_ID_RE.fullmatch(value):
        raise identity.GatewayIdentityError(
            "OV_ARCHIVE_ID_INVALID", "archive id must match archive_[0-9]+")
    return value


def _require_sha256(value: str) -> str:
    text = str(value or "").lower()
    if not SHA256_RE.fullmatch(text):
        raise identity.GatewayIdentityError(
            "OV_ARCHIVE_SHA_INVALID", "messages_sha256 must be 64 hex chars")
    return text


def memory_policy() -> dict[str, Any]:
    """The session memory policy every Minna conversation is created with."""
    return {
        "self": {"enabled": True},
        "peer": {"enabled": False},
        "memory_types": list(MEMORY_TYPES),
        "working_memory": {"enabled": False},
    }


def _act_as(parent_user_id: str) -> dict[str, str]:
    """Identity kwargs that make the gateway act AS this parent."""
    if not parent_user_id:
        raise identity.GatewayIdentityError(
            "OV_PARENT_UNRESOLVED", "parent user id is required for session calls")
    return {"account": identity.service_account(), "user": str(parent_user_id)}


def create_session(
    session_id: str,
    parent_user_id: str,
    *,
    timeout: float = COMMIT_TIMEOUT,
) -> dict[str, Any]:
    """Create the upstream conversation with the 4-type whitelist and auto
    commit OFF; a duplicate create is repaired with ``PATCH /config``.

    Returns ``{"created": bool, "config_forced": bool}`` — ``config_forced``
    marks the already-exists path where the auto-commit policy had to be
    re-applied on the existing session.
    """
    session_id = _require_session_id(session_id)
    body = {
        "session_id": session_id,
        "memory_policy": memory_policy(),
        "auto_commit_policy": None,
    }
    try:
        client.request(
            "POST", SESSIONS_PATH, timeout=timeout, json_body=body, **_act_as(parent_user_id)
        )
        return {"created": True, "config_forced": False}
    except client.OVUpstreamError as exc:
        if exc.status != 409:
            raise
    # Already exists (a previous tick created it): make sure the auto-commit
    # policy really is off instead of trusting whatever the first attempt set.
    patch = {
        "memory_policy": memory_policy(),
        "auto_commit_policy": None,
    }
    try:
        client.request(
            "PATCH",
            SESSION_CONFIG_PATH.format(session_id=session_id),
            timeout=timeout,
            json_body=patch,
            **_act_as(parent_user_id),
        )
    except client.OVUpstreamError as exc:
        if exc.status not in (404, 405):
            raise
    return {"created": False, "config_forced": True}


def add_messages(
    session_id: str,
    parent_user_id: str,
    messages: list[dict[str, Any]],
    *,
    timeout: float = WRITE_TIMEOUT,
) -> int:
    """Append parent/assistant turns to the upstream conversation.

    ``messages`` are ``{"role": "parent"|"minna", "content": str}`` shaped
    rows; they are mapped to the upstream ``user``/``assistant`` roles and
    sent in batches of at most 100. Only the appended-turn count is returned.
    """
    session_id = _require_session_id(session_id)
    mapped = [
        {"role": "assistant" if str(row.get("role")) == "minna" else "user",
         "content": str(row.get("content") or "")}
        for row in messages
        if str(row.get("content") or "")
    ]
    appended = 0
    for start in range(0, len(mapped), BATCH_MESSAGE_LIMIT):
        batch = mapped[start:start + BATCH_MESSAGE_LIMIT]
        if not batch:
            continue
        payload = client.request(
            "POST",
            MESSAGES_BATCH_PATH.format(session_id=session_id),
            timeout=timeout,
            json_body={"messages": batch},
            **_act_as(parent_user_id),
        )
        result = payload.get("result") or {}
        added = result.get("added") if isinstance(result, dict) else None
        appended += int(added) if isinstance(added, int) else len(batch)
    return appended


def commit(
    session_id: str,
    parent_user_id: str,
    *,
    keep_recent_count: int = 0,
    timeout: float = COMMIT_TIMEOUT,
) -> dict[str, Any]:
    """Phase one of the two-phase commit: accept, don't wait.

    Returns ``{"task_id": str, "archive_uri": str, "status": str}``; the
    extraction itself is followed by :func:`task_status`.
    """
    session_id = _require_session_id(session_id)
    payload = client.request(
        "POST",
        COMMIT_PATH.format(session_id=session_id),
        timeout=timeout,
        json_body={"keep_recent_count": max(0, int(keep_recent_count))},
        **_act_as(parent_user_id),
    )
    result = payload.get("result") or {}
    return {
        "task_id": str(result.get("task_id") or ""),
        "archive_uri": str(result.get("archive_uri") or ""),
        "status": str(result.get("status") or ""),
    }


def task_status(
    task_id: str,
    parent_user_id: str,
    *,
    timeout: float = POLL_TIMEOUT,
) -> dict[str, Any]:
    """``GET /api/v1/tasks/{task_id}`` — extraction progress (one poll)."""
    if not knowledge._TASK_ID_RE.fullmatch(str(task_id or "")):
        raise identity.GatewayIdentityError(
            "OV_TASK_ID_INVALID", "task id outside [A-Za-z0-9_-]")
    payload = client.request(
        "GET",
        f"{knowledge.TASKS_PATH}/{task_id}",
        timeout=timeout,
        **_act_as(parent_user_id),
    )
    return payload.get("result") or {}


def archive_detail(
    session_id: str,
    archive_id: str,
    parent_user_id: str,
    *,
    timeout: float = POLL_TIMEOUT,
) -> dict[str, Any]:
    """Archive detail (its ``messages_sha256`` authorizes exactly one retry)."""
    session_id = _require_session_id(session_id)
    archive_id = _require_archive_id(archive_id)
    payload = client.request(
        "GET",
        ARCHIVE_PATH.format(session_id=session_id, archive_id=archive_id),
        timeout=timeout,
        **_act_as(parent_user_id),
    )
    return payload.get("result") or {}


def retry_archive(
    session_id: str,
    archive_id: str,
    expected_messages_sha256: str,
    parent_user_id: str,
    *,
    timeout: float = COMMIT_TIMEOUT,
) -> dict[str, Any]:
    """One hash-bound archive retry; returns the new upstream task handle."""
    session_id = _require_session_id(session_id)
    archive_id = _require_archive_id(archive_id)
    sha = _require_sha256(expected_messages_sha256)
    payload = client.request(
        "POST",
        ARCHIVE_RETRY_PATH.format(session_id=session_id, archive_id=archive_id),
        timeout=timeout,
        json_body={"expected_messages_sha256": sha},
        **_act_as(parent_user_id),
    )
    return payload.get("result") or {}


def read_memory_diff(
    archive_uri: str,
    parent_user_id: str,
    *,
    timeout: float = config.READ_TIMEOUT,
) -> dict[str, Any]:
    """Parse ``{archive_uri}/memory_diff.json`` over the HTTP read path.

    The parsed document stays inside the caller: this module never logs it.
    """
    identity.require_uri_allowed(archive_uri, parent_user_id)
    uri = f"{archive_uri.rstrip('/')}/{MEMORY_DIFF_NAME}"
    payload = client.request(
        "GET",
        knowledge.CONTENT_READ_PATH,
        timeout=timeout,
        params={"uri": uri, "raw": "true"},
        **_act_as(parent_user_id),
    )
    raw = payload.get("result")
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str) and raw.strip():
        try:
            parsed = json.loads(raw)
        except ValueError:
            return {}
        return parsed if isinstance(parsed, dict) else {}
    return {}


def read_memory_file(
    uri: str,
    parent_user_id: str,
    *,
    timeout: float = config.READ_TIMEOUT,
) -> str | None:
    """Raw text of one memory file (the six-facts profile, backfills)."""
    identity.require_uri_allowed(uri, parent_user_id)
    try:
        payload = client.request(
            "GET",
            knowledge.CONTENT_READ_PATH,
            timeout=timeout,
            params={"uri": uri, "raw": "true"},
            **_act_as(parent_user_id),
        )
    except client.OVUpstreamError as exc:
        if exc.status == 404:
            return None
        raise
    raw = payload.get("result")
    return raw if isinstance(raw, str) else None


def stat_memory_file(
    uri: str,
    parent_user_id: str,
    *,
    timeout: float = config.READ_TIMEOUT,
) -> dict[str, Any] | None:
    """fs/stat of one memory file; ``None`` when it does not exist.

    Only the metadata the brain needs for the 「上次说的日期」 line travels
    back: ``mod_time`` (the upstream ``modTime``) and the size.
    """
    identity.require_uri_allowed(uri, parent_user_id)
    try:
        payload = client.request(
            "GET",
            FS_STAT_PATH,
            timeout=timeout,
            params={"uri": uri},
            **_act_as(parent_user_id),
        )
    except client.OVUpstreamError as exc:
        if exc.status == 404:
            return None
        raise
    result = payload.get("result") or {}
    if not isinstance(result, dict):
        return {}
    return {
        "mod_time": str(result.get("modTime") or result.get("mod_time") or ""),
        "size": result.get("size"),
    }


def write_memory_file(
    uri: str,
    content: str,
    parent_user_id: str,
    *,
    timeout: float = WRITE_TIMEOUT,
) -> dict[str, Any]:
    """Backfill one memory file (fixed-format six-slot supplement, FC-14)."""
    identity.require_uri_allowed(uri, parent_user_id)
    payload = client.request(
        "POST",
        CONTENT_WRITE_PATH,
        timeout=timeout,
        json_body={"uri": uri, "content": str(content or "")},
        **_act_as(parent_user_id),
    )
    return payload.get("result") or {}


def delete_uri(
    uri: str,
    parent_user_id: str,
    *,
    recursive: bool = True,
    timeout: float = config.DELETE_TIMEOUT,
) -> dict[str, Any]:
    """``DELETE /api/v1/fs`` — one file, or a directory with ``recursive``."""
    identity.require_uri_allowed(uri, parent_user_id)
    payload = client.request(
        "DELETE",
        FS_PATH,
        timeout=timeout,
        params={"uri": uri, "recursive": "true" if recursive else "false"},
        **_act_as(parent_user_id),
    )
    return payload.get("result") or {}


def delete_session(session_id: str, parent_user_id: str, *, timeout: float = config.DELETE_TIMEOUT) -> dict[str, Any]:
    """Delete the upstream conversation (its archive copies go with it).

    "Already gone" counts as deleted ONLY when the upstream said so: a 404
    whose error body names ``error.code == "NOT_FOUND"``. The deferred
    withdrawal purge retries its jobs, so a conversation whose upstream copy
    was never created — or whose delete reply was lost — must not wedge the
    pipeline; but a route-level 404 (no error code) is an unknown failure and
    stays retryable instead of being settled as success.
    """
    session_id = _require_session_id(session_id)
    try:
        payload = client.request(
            "DELETE",
            f"{SESSIONS_PATH}/{session_id}",
            timeout=timeout,
            **_act_as(parent_user_id),
        )
    except client.OVUpstreamError as exc:
        if exc.status != 404 or exc.upstream_code != "NOT_FOUND":
            raise
        client.log_latency("delete", status="session_already_gone",
                           detail=f"session={session_id}")
        return {"deleted": True, "already_gone": True, "session_id": session_id}
    return payload.get("result") or {}


def search_memories(
    query: str,
    parent_user_id: str,
    *,
    limit: int = 3,
    threshold: float | None = None,
    timeout: float = config.SEARCH_TIMEOUT,
) -> dict[str, Any]:
    """Episodic recall inside one parent's own memory namespace.

    Two contract points the 0.5.6 instance enforces: the body must carry
    ``context_type: "memory"`` (the retriever otherwise defaults to
    ``ContextType.RESOURCE`` and silently excludes memories) and the hits come
    back in the ``result["memories"]`` bucket of the ``mode="list"`` reply.
    Scores below the FC-16 threshold are dropped here so callers never see
    near-miss memories.
    """
    identity.require_uri_allowed(identity.ov_user_uri(parent_user_id), parent_user_id)
    floor = config.find_threshold() if threshold is None else float(threshold)
    body = {
        "query": str(query or ""),
        "limit": max(1, int(limit)),
        "mode": "list",
        "target_uri": identity.ov_user_uri(parent_user_id),
        "context_type": "memory",
    }
    started = time.monotonic()
    payload = client.request(
        "POST", knowledge.SEARCH_PATH, timeout=timeout, raw_body=_dumps(body),
        **_act_as(parent_user_id),
    )
    elapsed_ms = int((time.monotonic() - started) * 1000)
    result = payload.get("result") or {}
    hits = result.get("memories") or []
    kept = [
        {
            "uri": str(hit.get("uri") or ""),
            "score": float(hit.get("score") or 0.0),
            "memory_type": str(hit.get("memory_type") or hit.get("type") or ""),
            "abstract": str(hit.get("abstract") or ""),
            "content": str(hit.get("content") or hit.get("text") or ""),
        }
        for hit in hits
        if isinstance(hit, dict) and isinstance(hit.get("score"), (int, float))
        and float(hit["score"]) >= floor
    ]
    kept.sort(key=lambda hit: hit["score"], reverse=True)
    return {"memories": kept[:max(1, int(limit))], "elapsed_ms": elapsed_ms}


def _dumps(body: dict[str, Any]) -> bytes:
    """Raw UTF-8 body: httpx ``json=`` would ASCII-escape the CJK query."""
    return json.dumps(body, ensure_ascii=False).encode("utf-8")


def summarize_memory_diff(diff: dict[str, Any] | None) -> dict[str, Any]:
    """Reduce a ``memory_diff.json`` document to counts and type keys only.

    The route that serves this to callers must never forward the diff itself:
    its entries carry extracted memory text. Counts, memory-type names and the
    operation totals are the only fields that cross the boundary (Spec D-6
    logging rule), which is also all the reconcile step and the alerts need.
    """
    operations = (diff or {}).get("operations") or {}
    counts: dict[str, int] = {}
    types: set[str] = set()
    for name, entries in operations.items():
        if not isinstance(entries, list):
            continue
        counts[str(name)] = len(entries)
        for entry in entries:
            if isinstance(entry, dict) and entry.get("memory_type"):
                types.add(str(entry["memory_type"]))
    return {
        "counts": counts,
        "memory_types": sorted(types),
        "total_operations": sum(counts.values()),
        "skipped_operations": len((diff or {}).get("skipped_operations") or []),
    }


# Documents one reconcile may re-read for the child real-name scrub (FC-14):
# a commit touches at most the four whitelisted memory types, so this is a
# generous ceiling, not a real limit.
MAX_DIFF_TARGETS = 20


def memory_diff_targets(diff: dict[str, Any] | None) -> list[str]:
    """The URIs a commit's diff touched — ids only, never memory text.

    The reconcile step reads these documents back (raw content read) to scrub
    the child's real name out of what the extraction wrote. URIs are storage
    addresses inside the owning parent's namespace and are allowed to cross
    (same rule as log lines: ids, counts, reason codes); the operation
    payloads are not.
    """
    targets: list[str] = []
    operations = (diff or {}).get("operations") or {}
    for entries in operations.values():
        if not isinstance(entries, list):
            continue
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            uri = str(entry.get("uri") or "")
            if uri and uri not in targets:
                targets.append(uri)
            if len(targets) >= MAX_DIFF_TARGETS:
                return targets
    return targets
