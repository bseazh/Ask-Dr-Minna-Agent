"""Dual-mode repository for knowledge assets/versions/reviews (Spec 03 Step 2).

Every function branches on ``is_pg_enabled()`` at call time so the routers and
workers never hold backend-specific state:

- memory mode   -> ``default_store`` dicts (reset per test)
- postgres mode -> knowledge_assets / knowledge_versions / knowledge_reviews rows
"""
from __future__ import annotations

import re
from typing import Any

from sqlalchemy import select

from minna.db.models import AuditLog, KnowledgeAsset, KnowledgeReview, KnowledgeVersion
from minna.db.session import get_session_factory, is_pg_enabled
from minna.shared.contracts import PublishStatus, hash_text
from minna.shared.store import default_store, new_id, utc_now_iso

VERSION_COLUMNS = (
    "id",
    "school_id",
    "asset_id",
    "version_no",
    "license_source",
    "storage_key",
    "checksum_sha256",
    "source_filename",
    "ov_resource_uri",
    "parse_status",
    "publish_status",
    "extracted_preview",
    "uploader_id",
    "created_at",
)

PARSING = "parsing"
TRANSCRIBING = "transcribing"
READY = "ready"
FAILED = "failed"


def _version_dict(row: KnowledgeVersion) -> dict[str, Any]:
    return {col: getattr(row, col) for col in VERSION_COLUMNS}


# ---------------------------------------------------------------------------
# Writes
# ---------------------------------------------------------------------------

def create_asset_with_version(
    *,
    title: str,
    asset_type: str,
    license_source: str,
    uploader_id: str,
    school_id: str | None = None,
    storage_key: str | None = None,
    checksum_sha256: str | None = None,
    source_filename: str | None = None,
    ov_resource_uri: str | None = None,
    parse_status: str = READY,
    publish_status: str = PublishStatus.PENDING_REVIEW.value,
    extracted_preview: str = "",
) -> dict[str, Any]:
    """Insert asset + version v1 on the active backend and return both as dicts."""
    asset_id = new_id("ast")
    version_id = new_id("ver")
    now = utc_now_iso()
    school = school_id or "sz_pilot"

    if is_pg_enabled():
        with get_session_factory()() as session:
            asset = KnowledgeAsset(
                id=asset_id,
                school_id=school,
                title=title[:200],
                asset_type=asset_type,
                current_version_id=version_id,
                created_by=uploader_id,
            )
            version = KnowledgeVersion(
                id=version_id,
                school_id=school,
                asset_id=asset_id,
                version_no=1,
                license_source=license_source[:300],
                storage_key=storage_key,
                checksum_sha256=checksum_sha256,
                source_filename=source_filename[:200] if source_filename else None,
                ov_resource_uri=ov_resource_uri,
                parse_status=parse_status,
                publish_status=publish_status,
                extracted_preview=extracted_preview,
                uploader_id=uploader_id,
            )
            session.add(asset)
            session.add(version)
            session.commit()
            return {"asset": _asset_dict(asset), "version": _attach_asset_fields([_version_dict(version)])[0]}

    default_store.knowledge_assets[asset_id] = {
        "id": asset_id,
        "school_id": school,
        "title": title,
        "asset_type": asset_type,
        "current_version_id": version_id,
        "created_by": uploader_id,
        "created_at": now,
    }
    version = {
        "id": version_id,
        "school_id": school,
        "asset_id": asset_id,
        "version_no": 1,
        "license_source": license_source,
        "storage_key": storage_key,
        "checksum_sha256": checksum_sha256,
        "source_filename": source_filename,
        "ov_resource_uri": ov_resource_uri,
        "parse_status": parse_status,
        "publish_status": publish_status,
        "extracted_preview": extracted_preview,
        "uploader_id": uploader_id,
        "created_at": now,
    }
    default_store.knowledge_versions[version_id] = version
    return {"asset": default_store.knowledge_assets[asset_id], "version": _attach_asset_fields([version])[0]}


def _asset_dict(row: KnowledgeAsset) -> dict[str, Any]:
    return {
        "id": row.id,
        "school_id": row.school_id,
        "title": row.title,
        "asset_type": row.asset_type,
        "current_version_id": row.current_version_id,
        "created_by": row.created_by,
        "created_at": row.created_at,
    }


def get_version(version_id: str) -> dict[str, Any] | None:
    if is_pg_enabled():
        with get_session_factory()() as session:
            row = session.get(KnowledgeVersion, version_id)
            return _attach_asset_fields([_version_dict(row)])[0] if row else None
    version = default_store.knowledge_versions.get(version_id)
    return _attach_asset_fields([dict(version)])[0] if version else None


def update_version(version_id: str, **fields: Any) -> dict[str, Any] | None:
    """Patch a whitelist of version columns; returns the refreshed row."""
    allowed = {c: v for c, v in fields.items() if c in VERSION_COLUMNS and c != "id"}
    if not allowed:
        return get_version(version_id)
    if is_pg_enabled():
        with get_session_factory()() as session:
            row = session.get(KnowledgeVersion, version_id)
            if row is None:
                return None
            for col, value in allowed.items():
                setattr(row, col, value)
            session.commit()
            session.refresh(row)
            return _attach_asset_fields([_version_dict(row)])[0]
    version = default_store.knowledge_versions.get(version_id)
    if version is None:
        return None
    version.update(allowed)
    return _attach_asset_fields([version])[0]


def list_versions(
    *,
    uploader_id: str | None = None,
    publish_status: str | None = None,
    parse_status: str | None = None,
    limit: int = 100,
) -> list[dict[str, Any]]:
    """Newest-first version listing used by both backoffice pages."""
    if is_pg_enabled():
        stmt = select(KnowledgeVersion).order_by(KnowledgeVersion.created_at.desc()).limit(limit)
        if uploader_id is not None:
            stmt = stmt.where(KnowledgeVersion.uploader_id == uploader_id)
        if publish_status is not None:
            stmt = stmt.where(KnowledgeVersion.publish_status == publish_status)
        if parse_status is not None:
            stmt = stmt.where(KnowledgeVersion.parse_status == parse_status)
        with get_session_factory()() as session:
            rows = session.execute(stmt).scalars().all()
            return _attach_asset_fields([_version_dict(r) for r in rows])

    items = list(default_store.knowledge_versions.values())
    if uploader_id is not None:
        items = [v for v in items if v["uploader_id"] == uploader_id]
    if publish_status is not None:
        items = [v for v in items if v["publish_status"] == publish_status]
    if parse_status is not None:
        items = [v for v in items if v["parse_status"] == parse_status]
    items.sort(key=lambda v: v.get("created_at") or "", reverse=True)
    return _attach_asset_fields([dict(v) for v in items[:limit]])


def asset_index(asset_ids: list[str]) -> dict[str, dict[str, str]]:
    """Resolve asset_id -> {title, asset_type} in one batched read."""
    wanted = {aid for aid in asset_ids if aid}
    if not wanted:
        return {}
    if is_pg_enabled():
        stmt = select(KnowledgeAsset.id, KnowledgeAsset.title, KnowledgeAsset.asset_type).where(
            KnowledgeAsset.id.in_(wanted)
        )
        with get_session_factory()() as session:
            return {aid: {"title": title, "asset_type": asset_type} for aid, title, asset_type in session.execute(stmt)}
    return {
        aid: {"title": asset["title"], "asset_type": asset["asset_type"]}
        for aid, asset in default_store.knowledge_assets.items()
        if aid in wanted
    }


def asset_titles(asset_ids: list[str]) -> dict[str, str]:
    """Resolve asset_id -> title for version listings (single batched read)."""
    return {aid: meta["title"] for aid, meta in asset_index(asset_ids).items()}


def _attach_asset_fields(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Denormalize asset-level title/asset_type into version dicts (both backends)."""
    index = asset_index([item.get("asset_id") for item in items])
    for item in items:
        meta = index.get(item.get("asset_id") or "")
        if meta:
            item.setdefault("title", meta["title"])
            item.setdefault("asset_type", meta["asset_type"])
    return items


def add_review(
    *,
    version_id: str,
    reviewer_id: str,
    decision: str,
    comment: str = "",
    school_id: str | None = None,
    publish_status: str | None = None,
) -> dict[str, Any]:
    """Append a knowledge_reviews row and (optionally) move the version status.

    ``publish_status`` is applied in the same transaction so an unpublish is
    out of the brain whitelist before the HTTP response is written (<= 60s SLA).
    """
    review_id = new_id("rev")
    now = utc_now_iso()
    if is_pg_enabled():
        with get_session_factory()() as session:
            review = KnowledgeReview(
                id=review_id,
                school_id=school_id or "sz_pilot",
                version_id=version_id,
                reviewer_id=reviewer_id,
                decision=decision,
                comment=comment,
            )
            session.add(review)
            if publish_status:
                row = session.get(KnowledgeVersion, version_id)
                if row is not None:
                    row.publish_status = publish_status
            session.commit()
            session.refresh(review)
            return {
                "id": review.id,
                "version_id": review.version_id,
                "reviewer_id": review.reviewer_id,
                "decision": review.decision,
                "comment": review.comment,
                "created_at": review.created_at,
            }
    review = {
        "id": review_id,
        "school_id": school_id or "sz_pilot",
        "version_id": version_id,
        "reviewer_id": reviewer_id,
        "decision": decision,
        "comment": comment,
        "created_at": now,
    }
    default_store.knowledge_reviews.append(review)
    if publish_status:
        update_version(version_id, publish_status=publish_status)
    return review


def list_reviews(version_id: str, *, limit: int = 50) -> list[dict[str, Any]]:
    """Review history oldest-first so the review page can render an audit trail."""
    if is_pg_enabled():
        stmt = (
            select(KnowledgeReview)
            .where(KnowledgeReview.version_id == version_id)
            .order_by(KnowledgeReview.created_at)
            .limit(limit)
        )
        with get_session_factory()() as session:
            rows = session.execute(stmt).scalars().all()
            return [
                {
                    "id": r.id,
                    "version_id": r.version_id,
                    "reviewer_id": r.reviewer_id,
                    "decision": r.decision,
                    "comment": r.comment,
                    "created_at": r.created_at,
                }
                for r in rows
            ]
    rows = [dict(r) for r in default_store.knowledge_reviews if r["version_id"] == version_id]
    rows.sort(key=lambda r: r.get("created_at") or "")
    return rows[:limit]


# ---------------------------------------------------------------------------
# Reads used by the brain integration
# ---------------------------------------------------------------------------

def published_uris() -> list[str]:
    """Whitelist contract: only ``publish_status == 'published'`` URIs are exposed."""
    if is_pg_enabled():
        stmt = select(KnowledgeVersion.ov_resource_uri).where(
            KnowledgeVersion.publish_status == PublishStatus.PUBLISHED.value,
            KnowledgeVersion.ov_resource_uri.is_not(None),
        )
        with get_session_factory()() as session:
            return sorted({uri for (uri,) in session.execute(stmt) if uri})
    return sorted(default_store.published_ov_uris())


def published_versions(limit: int = 500) -> list[dict[str, Any]]:
    if is_pg_enabled():
        stmt = (
            select(KnowledgeVersion)
            .where(KnowledgeVersion.publish_status == PublishStatus.PUBLISHED.value)
            .order_by(KnowledgeVersion.created_at.desc())
            .limit(limit)
        )
        with get_session_factory()() as session:
            return _attach_asset_fields([_version_dict(r) for r in session.execute(stmt).scalars().all()])
    items = [
        dict(v)
        for v in default_store.knowledge_versions.values()
        if v["publish_status"] == PublishStatus.PUBLISHED.value
    ]
    items.sort(key=lambda v: v.get("created_at") or "", reverse=True)
    return items[:limit]


# ---------------------------------------------------------------------------
# Internal retrieval over the published whitelist only (brain local fallback)
# ---------------------------------------------------------------------------

_SNIPPET_CHARS = 300
_TERM_SPLIT = r"[\s,，、;；!！?？.。/\\|()（）\[\]【】]+"


def _is_cjk(term: str) -> bool:
    return any("一" <= ch <= "鿿" for ch in term)


def _score_text(haystack: str, term: str) -> int:
    """Case-insensitive occurrence count, weighted by term length."""
    return haystack.count(term.lower()) * max(len(term), 1)


def _snippet(preview: str, term: str) -> str:
    """<= 300 char window around the first hit so reviewers can verify context."""
    pos = preview.lower().find(term.lower())
    if pos < 0:
        text = preview[:_SNIPPET_CHARS]
        return f"{text}…" if len(preview) > _SNIPPET_CHARS else text
    start = max(0, pos - 60)
    end = start + _SNIPPET_CHARS
    text = preview[start:end]
    prefix = "…" if start > 0 else ""
    suffix = "…" if end < len(preview) else ""
    return f"{prefix}{text}{suffix}"


def _preview_title(preview: str) -> str:
    first_line = (preview or "").split("\n", 1)[0].strip()
    return first_line.removeprefix("#").strip()[:200]


def search_published(query: str, limit: int = 3) -> list[dict[str, Any]]:
    """Naive keyword scoring over published previews; never logs the query."""
    terms = [t for t in re.split(_TERM_SPLIT, (query or "").strip()) if t]
    if not terms:
        return []
    scored: list[tuple[int, dict[str, Any]]] = []
    for version in published_versions():
        title = _preview_title(version.get("extracted_preview", ""))
        haystack = f"{title}\n{version.get('extracted_preview', '')}".lower()
        score = sum(_score_text(haystack, term) for term in terms)
        if score == 0:
            # CJK queries are usually written without spaces: fall back to 2-grams.
            score += sum(
                haystack.count(term[i : i + 2])
                for term in terms
                if _is_cjk(term) and len(term) > 1
                for i in range(len(term) - 1)
            )
        if score <= 0:
            continue
        hit_term = max(terms, key=lambda t: _score_text(haystack, t))
        scored.append(
            (
                score,
                {
                    "version_id": version["id"],
                    "title": title[:200],
                    "uri": version.get("ov_resource_uri") or "",
                    "snippet": _snippet(version.get("extracted_preview", ""), hit_term),
                    "score": score,
                },
            )
        )
    scored.sort(key=lambda item: item[0], reverse=True)
    return [hit for _, hit in scored[: max(1, limit)]]


def latest_ingest_detail(version_id: str) -> dict[str, Any]:
    """Most recent ``knowledge_ingested`` audit detail for one version.

    The pipeline status endpoint reads the real ``ov_mode`` / transcribe
    backend flags from here (details only ever carry numbers and event codes,
    never content).
    """
    target = hash_text(version_id)
    if is_pg_enabled():
        stmt = (
            select(AuditLog)
            .where(AuditLog.action == "knowledge_ingested", AuditLog.target_id == target)
            .order_by(AuditLog.created_at.desc())
            .limit(1)
        )
        with get_session_factory()() as session:
            row = session.execute(stmt).scalars().first()
            return dict(row.detail or {}) if row else {}
    for entry in reversed(default_store.audit_logs):
        if entry.get("action") == "knowledge_ingested" and entry.get("target_id") == target:
            return dict(entry.get("detail") or {})
    return {}


# ---------------------------------------------------------------------------
# Audit trail (privacy: caller must only pass fingerprints, never raw text)
# ---------------------------------------------------------------------------

def record_audit(
    *,
    action: str,
    actor_id: str | None,
    target_type: str | None = None,
    target_id: str | None = None,
    detail: dict[str, Any] | None = None,
    school_id: str | None = None,
) -> None:
    entry = dict(detail or {})
    if is_pg_enabled():
        with get_session_factory()() as session:
            session.add(
                AuditLog(
                    id=new_id("aud"),
                    school_id=school_id or "sz_pilot",
                    actor_id=actor_id,
                    action=action,
                    target_type=target_type,
                    target_id=target_id,
                    detail=entry,
                )
            )
            session.commit()
        return
    default_store.audit_logs.append(
        {
            "id": new_id("aud"),
            "school_id": school_id or "sz_pilot",
            "actor_id": actor_id,
            "action": action,
            "target_type": target_type,
            "target_id": target_id,
            "detail": entry,
            "created_at": utc_now_iso(),
        }
    )
