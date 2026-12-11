"""Memory-plane methods of the trusted gateway (Phase 2, Spec D-7 / FC-14).

Read side primitives the brain consumes at session start and per turn, plus
the write/delete primitives the async commit pipeline needs. Business rules
(what counts as a filled slot, which suggestion text is ignored, the fixed
backfill format) live in ``minna.domains.memory_commit`` — this module only
moves bytes in and out of one parent's ``viking://user/{parent}/`` namespace.

Layout inside that namespace (OV 0.5.6 defaults):

- ``memories/profile.md`` — the durable facts document (the six-slot facts);
- ``memories/preferences/``, ``memories/entities/``, ``memories/events/`` —
  the episodic/semantic memories the commit extracts, ``events`` being the
  episodic part the recall route searches.

Nothing here logs content. Recall results carry the memory text to the brain
over the internal network, but the gateway's own log lines only ever contain
counts, scores, URIs and reason codes.
"""
from __future__ import annotations

import logging
from typing import Any

from minna.ov_gateway import client, config, identity, session_manager

# Durable-facts document (the six-slot facts) and the episodic directory.
PROFILE_URI_TAIL = "memories/profile.md"
EPISODIC_TAIL = "memories/events/"

# Delineation of "the parent's memories" for consent withdrawal (Spec N-6):
# everything the commit pipeline wrote, i.e. the whole memories/ subtree.
MEMORY_SUBTREE_TAIL = "memories/"

DEFAULT_RECALL_LIMIT = 3

logger = logging.getLogger("minna.ov_gateway.memory")


def _hash(value: str) -> str:
    import hashlib

    return hashlib.sha256(str(value).encode("utf-8")).hexdigest()[:16]


def read_allowed(parent_user_id: str) -> bool:
    """The per-parent memory switch (Spec D-9) on the READ side.

    A parent who turned long-term memory off gets the same answer the
    ``no memory yet`` case gives (empty payload, conversation proceeds
    normally) — the brain never has to know. Fail-closed on any error reading
    the switch: when we cannot prove the parent opted in, nothing leaves their
    namespace.
    """
    try:
        from minna.domains.memory_commit import service as memory_commit_service

        return bool(memory_commit_service.memory_enabled_for_user(parent_user_id))
    except Exception as exc:  # noqa: BLE001 - privacy switch fails closed
        logger.info("memory read gated user_hash=%s reason=switch_unreadable detail=%s",
                    _hash(parent_user_id), str(exc)[:80])
        return False


def profile_uri(parent_user_id: str) -> str:
    """URI of the parent's durable-facts document."""
    return identity.ov_user_uri(parent_user_id, PROFILE_URI_TAIL)


def episodic_root(parent_user_id: str) -> str:
    """URI of the parent's episodic-memory directory."""
    return identity.ov_user_uri(parent_user_id, EPISODIC_TAIL)


def memories_root(parent_user_id: str) -> str:
    """URI of the parent's whole memory subtree."""
    return identity.ov_user_uri(parent_user_id, MEMORY_SUBTREE_TAIL)


def recall_episodic(
    query: str,
    parent_user_id: str,
    *,
    limit: int | None = None,
    threshold: float | None = None,
    timeout: float = config.SEARCH_TIMEOUT,
) -> dict[str, Any]:
    """Top-k episodic memories above the FC-16 threshold.

    Returns ``{"memories": [{"uri","score","memory_type","abstract","content"}],
    "elapsed_ms": int}``; an unreachable upstream raises
    :class:`client.OVUpstreamError` so the caller degrades to "no memory this
    turn" instead of failing the answer.
    """
    return session_manager.search_memories(
        query,
        parent_user_id,
        limit=limit if limit is not None else DEFAULT_RECALL_LIMIT,
        threshold=threshold,
        timeout=timeout,
    )


def fetch_facts(parent_user_id: str, *, timeout: float = config.READ_TIMEOUT) -> dict[str, Any]:
    """The parent's durable-facts document, fetched once per session start.

    ``{"exists": bool, "length": int, "content": str, "mod_time": str}`` —
    ``exists`` is False when the parent has no committed memory yet (first
    conversation). ``mod_time`` is the upstream file mtime and is what the
    brain renders as the 「上次说的日期」 line (Spec D-7); it is '' when the
    upstream does not report one.
    """
    uri = profile_uri(parent_user_id)
    content = session_manager.read_memory_file(uri, parent_user_id, timeout=timeout)
    if content is None:
        return {"exists": False, "length": 0, "content": "", "mod_time": ""}
    mod_time = ""
    try:
        stat = session_manager.stat_memory_file(uri, parent_user_id)
        mod_time = str((stat or {}).get("mod_time") or "")
    except client.OVUpstreamError:
        mod_time = ""  # metadata is optional; the document itself is enough
    return {"exists": True, "length": len(content), "content": content, "mod_time": mod_time}


def fetch_memory_file(uri: str, parent_user_id: str, *, timeout: float = config.READ_TIMEOUT) -> str | None:
    """One memory file, raw; ``None`` when it does not exist."""
    return session_manager.read_memory_file(uri, parent_user_id, timeout=timeout)


def write_memory_file(uri: str, content: str, parent_user_id: str, *, timeout: float = 10.0) -> dict[str, Any]:
    """Backfill one memory file (fixed-format six-slot supplement)."""
    return session_manager.write_memory_file(uri, content, parent_user_id, timeout=timeout)


def delete_parent_memory(parent_user_id: str, *, scope: str = "memories") -> dict[str, Any]:
    """Delete a parent's committed memories.

    ``scope="memories"`` (default) removes the whole committed-memory subtree
    (facts + episodic + preferences/entities, Spec D-7's two categories are
    both inside it); ``scope="all"`` removes the parent's entire user
    namespace. Returns ``{"uri": str, "deleted": bool}``.
    """
    tail = MEMORY_SUBTREE_TAIL if scope == "memories" else ""
    uri = identity.ov_user_uri(parent_user_id, tail)
    result = session_manager.delete_uri(uri, parent_user_id)
    return {"uri": uri, "deleted": True, "result": result}


def delete_session_copy(session_id: str, parent_user_id: str) -> dict[str, Any]:
    """Delete the upstream conversation copy (archive transcripts included)."""
    result = session_manager.delete_session(session_id, parent_user_id)
    return {"session_id": session_id, "deleted": True, "result": result}
