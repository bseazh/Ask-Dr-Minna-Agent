"""Repository for the parent home catalog (Spec 04 Step 2).

Rows live in ``media_catalog_items`` and are seeded once, idempotently, up to
the prototype v1.13 set (8 video categories + audio + toolbox).

Redline: every function here is read-only for billing. Nothing in this domain
may write to ``minute_ledger`` or change a parent's balance.
"""
from __future__ import annotations

from typing import Any

from sqlalchemy import func, select

from minna.db.models import MediaCatalogItem
from minna.db.session import get_session_factory

BILLING_RULE_COPY_ZH = "每月 20 分钟面对面交流，从你第一次开口说话才开始计时。"
BILLING_RULE_NOTE_ZH = (
    "每月有 20 分钟可以和 Dr Minna 的 AI 分身面对面聊。你开始说话时才计时。"
    "用完后，还可以和 AI 分身接着用语音聊。"
)

SECTION_VIDEO = "video_library"
SECTION_AUDIO = "audio_calm"
SECTION_TOOLBOX = "toolbox"
SECTION_ORDER = (SECTION_VIDEO, SECTION_AUDIO, SECTION_TOOLBOX)

# WP3a review gate (C1/C2): a row is parent-visible only when it is published
# AND approved. The column carries no DB default — writers set it explicitly.
REVIEW_PENDING = "pending_review"
REVIEW_APPROVED = "approved"
REVIEW_REJECTED = "rejected"
REVIEW_STATUSES = (REVIEW_PENDING, REVIEW_APPROVED, REVIEW_REJECTED)

# WP3b articles (C3/C4): content rows are 'media' (videos/audio/tools);
# articles are separate long-form entries kept out of the home three blocks.
CONTENT_MEDIA = "media"
CONTENT_ARTICLE = "article"

# Prototype v1.13 fixed order of the eight library categories (Spec 04 rule #1).
VIDEO_CATEGORY_ORDER = (
    "emotion_behavior",
    "adhd_attention",
    "autism_spectrum",
    "learning_difficulty",
    "screens_games",
    "family_relation",
    "school_issues",
    "adolescence",
)

DEFAULT_SCHOOL_ID = "sz_pilot"

_SAMPLE_VIDEO_SECONDS = 200  # "3:20" sample duration from the prototype.
_SAMPLE_TOOL_SECONDS = 150


def _seed_row(
    item_id: str,
    section: str,
    category_code: str,
    category_label_zh: str,
    title_zh: str,
    title_en: str,
    duration_sec: int,
    cos_key: str,
    printable_cos_key: str | None = None,
    sort_order: int = 0,
) -> dict[str, Any]:
    """Wave-0 sample row shape (id/section/duration/cos_key fields unchanged)."""
    return {
        "id": item_id,
        "section": section,
        "category_code": category_code,
        "category_label_zh": category_label_zh,
        "title_zh": title_zh,
        "title_en": title_en,
        "duration_sec": duration_sec,
        "cos_key": cos_key,
        "printable_cos_key": printable_cos_key,
        "is_published": True,
        "review_status": REVIEW_APPROVED,  # sample seed: treated as published (C1)
        "content_type": CONTENT_MEDIA,
        "uploader_id": "seed",
        "sort_order": sort_order,
    }


def _category_rows(sort_base: int) -> list[dict[str, Any]]:
    """One sample video per category; labels/titles come from the prototype."""
    return [
        _seed_row(
            "vid_01",
            SECTION_VIDEO,
            "emotion_behavior",
            "情绪与行为",
            "孩子发脾气时，我可以怎样陪他？",
            "How to stay with my child during a tantrum?",
            _SAMPLE_VIDEO_SECONDS,
            "catalog/videos/emotion_01.mp4",
            sort_order=sort_base + 1,
        ),
        _seed_row(
            "vid_02",
            SECTION_VIDEO,
            "adhd_attention",
            "ADHD 注意力问题",
            "ADHD 注意力问题",
            "ADHD and attention",
            _SAMPLE_VIDEO_SECONDS,
            "catalog/videos/adhd_01.mp4",
            sort_order=sort_base + 2,
        ),
        _seed_row(
            "vid_03",
            SECTION_VIDEO,
            "autism_spectrum",
            "自闭谱系",
            "自闭谱系",
            "Autism spectrum",
            _SAMPLE_VIDEO_SECONDS,
            "catalog/videos/autism_01.mp4",
            sort_order=sort_base + 3,
        ),
        _seed_row(
            "vid_04",
            SECTION_VIDEO,
            "learning_difficulty",
            "学习困难",
            "学习困难",
            "Learning difficulties",
            _SAMPLE_VIDEO_SECONDS,
            "catalog/videos/learning_01.mp4",
            sort_order=sort_base + 4,
        ),
        _seed_row(
            "vid_05",
            SECTION_VIDEO,
            "screens_games",
            "电子产品与游戏",
            "电子产品与游戏",
            "Screens and games",
            _SAMPLE_VIDEO_SECONDS,
            "catalog/videos/screens_01.mp4",
            sort_order=sort_base + 5,
        ),
        _seed_row(
            "vid_06",
            SECTION_VIDEO,
            "family_relation",
            "亲子关系",
            "亲子关系",
            "Parent-child relationship",
            _SAMPLE_VIDEO_SECONDS,
            "catalog/videos/family_01.mp4",
            sort_order=sort_base + 6,
        ),
        _seed_row(
            "vid_07",
            SECTION_VIDEO,
            "school_issues",
            "学校问题",
            "学校问题",
            "School issues",
            _SAMPLE_VIDEO_SECONDS,
            "catalog/videos/school_01.mp4",
            sort_order=sort_base + 7,
        ),
        _seed_row(
            "vid_08",
            SECTION_VIDEO,
            "adolescence",
            "青春期",
            "青春期",
            "Adolescence",
            _SAMPLE_VIDEO_SECONDS,
            "catalog/videos/teens_01.mp4",
            sort_order=sort_base + 8,
        ),
    ]


def seed_items(school_id: str = DEFAULT_SCHOOL_ID) -> list[dict[str, Any]]:
    """Prototype v1.13 sample set: 8 video categories + calm audio + 3 tools."""
    rows = _category_rows(sort_base=0)
    rows.append(
        _seed_row(
            "aud_01",
            SECTION_AUDIO,
            "tired_parent",
            "给疲惫的你",
            "当你觉得自己快撑不下去时",
            "When you feel you can barely hold on",
            245,
            "catalog/audio/calm_01.mp3",
            sort_order=101,
        )
    )
    rows.extend(
        [
            _seed_row(
                "tool_01",
                SECTION_TOOLBOX,
                "morning_routine",
                "工具箱",
                "视觉时间表",
                "Visual Schedule",
                _SAMPLE_TOOL_SECONDS,
                "catalog/tools/visual_schedule_demo.mp4",
                "catalog/tools/visual_schedule_printable.pdf",
                sort_order=201,
            ),
            _seed_row(
                "tool_02",
                SECTION_TOOLBOX,
                "behavior_record",
                "工具箱",
                "行为记录表",
                "Behaviour Record",
                _SAMPLE_TOOL_SECONDS,
                "catalog/tools/behavior_record_demo.mp4",
                "catalog/tools/behavior_record_printable.pdf",
                sort_order=202,
            ),
            _seed_row(
                "tool_03",
                SECTION_TOOLBOX,
                "development_checklist",
                "工具箱",
                "孩子发展检查清单",
                "Child Development Checklist",
                _SAMPLE_TOOL_SECONDS,
                "catalog/tools/development_checklist_demo.mp4",
                "catalog/tools/development_checklist_printable.pdf",
                sort_order=203,
            ),
        ]
    )
    for row in rows:
        row["school_id"] = school_id
    return rows


# ---------------------------------------------------------------------------
# Idempotent seeding (startup / first touch)
# ---------------------------------------------------------------------------

def ensure_catalog_seed(school_id: str = DEFAULT_SCHOOL_ID) -> None:
    """Insert missing sample rows only; never overwrite or republish live rows."""
    wanted = seed_items(school_id)
    ids = [row["id"] for row in wanted]
    with get_session_factory()() as session:
        existing = set(
            session.execute(select(MediaCatalogItem.id).where(MediaCatalogItem.id.in_(ids))).scalars()
        )
        for row in wanted:
            if row["id"] in existing:
                continue
            session.add(
                MediaCatalogItem(
                    id=row["id"],
                    school_id=row["school_id"],
                    section=row["section"],
                    category_code=row["category_code"],
                    category_label_zh=row["category_label_zh"],
                    title_zh=row["title_zh"],
                    title_en=row["title_en"],
                    duration_sec=row["duration_sec"],
                    cos_key=row["cos_key"],
                    printable_cos_key=row["printable_cos_key"],
                    is_published=row["is_published"],
                    review_status=row["review_status"],
                    content_type=row["content_type"],
                    uploader_id=row["uploader_id"],
                    sort_order=row["sort_order"],
                )
            )
        session.commit()


# ---------------------------------------------------------------------------
# Reads (published rows only, fixed ordering)
# ---------------------------------------------------------------------------

def _row_dict(row: Any) -> dict[str, Any]:
    if isinstance(row, dict):
        return dict(row)
    return {
        "id": row.id,
        "school_id": row.school_id,
        "section": row.section,
        "category_code": row.category_code,
        "category_label_zh": row.category_label_zh or "",
        "title_zh": row.title_zh,
        "title_en": row.title_en or "",
        "duration_sec": int(row.duration_sec or 0),
        "cos_key": row.cos_key,
        "printable_cos_key": row.printable_cos_key,
        "cover_key": getattr(row, "cover_key", None),
        "summary_zh": getattr(row, "summary_zh", "") or "",
        "summary_en": getattr(row, "summary_en", "") or "",
        "is_published": bool(row.is_published),
        "review_status": getattr(row, "review_status", None),
        "uploader_id": getattr(row, "uploader_id", None),
        "reviewer_id": getattr(row, "reviewer_id", None),
        "reviewed_at": getattr(row, "reviewed_at", None),
        "review_comment": getattr(row, "review_comment", None),
        "self_review": getattr(row, "self_review", None),
        "content_type": getattr(row, "content_type", None) or CONTENT_MEDIA,
        "body_zh": getattr(row, "body_zh", None),
        "sort_order": int(row.sort_order or 0),
    }


def _section_rank(item: dict[str, Any]) -> int:
    try:
        return SECTION_ORDER.index(item.get("section") or "")
    except ValueError:
        return len(SECTION_ORDER)


def _category_rank(item: dict[str, Any]) -> int:
    try:
        return VIDEO_CATEGORY_ORDER.index(item.get("category_code") or "")
    except ValueError:
        return len(VIDEO_CATEGORY_ORDER)


def _sort_key(item: dict[str, Any]) -> tuple[int, int, int, str]:
    return (
        _section_rank(item),
        _category_rank(item) if item.get("section") == SECTION_VIDEO else 0,
        int(item.get("sort_order") or 0),
        str(item.get("id") or ""),
    )


def list_published_items(school_id: str | None = None) -> list[dict[str, Any]]:
    """Parent-visible items: published AND review-approved (WP3a C1 gate).

    Pending and rejected rows never reach the parent, even when a stale
    ``is_published`` flag says otherwise — approval is the stricter of the
    two conditions and the sample seed is approved up front.
    """
    stmt = select(MediaCatalogItem).where(
        MediaCatalogItem.is_published.is_(True),
        MediaCatalogItem.review_status == REVIEW_APPROVED,
    )
    if school_id:
        stmt = stmt.where(
            (MediaCatalogItem.school_id == school_id) | (MediaCatalogItem.school_id.is_(None))
        )
    stmt = stmt.order_by(MediaCatalogItem.sort_order.asc(), MediaCatalogItem.id.asc())
    with get_session_factory()() as session:
        items = [_row_dict(row) for row in session.execute(stmt).scalars()]
    items = [item for item in items if item.get("content_type") != CONTENT_ARTICLE]
    items.sort(key=_sort_key)
    return items


def get_published_item(item_id: str, school_id: str | None = None) -> dict[str, Any] | None:
    for item in list_published_items(school_id):
        if item["id"] == item_id:
            return item
    return None


def serialize_item(item: dict[str, Any], media_user_id: str | None = None) -> dict[str, Any]:
    """Public catalog shape: no storage keys ever leave the signed-URL endpoint.

    Spec 16 M-C1 backward-compatible additions: ``summary_zh`` / ``summary_en``
    are plain strings ("" when the row predates micro-lessons) and
    ``cover_url`` is a 15-minute signed link issued only when a ``cover_key``
    exists *and* a ``media_user_id`` is supplied by the caller — storage keys
    themselves still never leave the server.
    """
    from minna.domains.catalog.signing import (
        PLAY_URL_TTL_SECONDS,
        sign_media_url,
    )

    cover_key = item.get("cover_key")
    cover_url = sign_media_url(cover_key, media_user_id, PLAY_URL_TTL_SECONDS) if (cover_key and media_user_id) else None
    return {
        "id": item["id"],
        "section": item.get("section") or "",
        "category_code": item.get("category_code") or "",
        "category_label_zh": item.get("category_label_zh") or "",
        "title_zh": item.get("title_zh") or "",
        "title_en": item.get("title_en") or "",
        "duration_sec": int(item.get("duration_sec") or 0),
        "sort_order": int(item.get("sort_order") or 0),
        "has_printable": bool(item.get("printable_cos_key")),
        "cover_url": cover_url,
        "summary_zh": item.get("summary_zh") or "",
        "summary_en": item.get("summary_en") or "",
    }


def grouped_home_sections(
    school_id: str | None = None, media_user_id: str | None = None
) -> dict[str, list[dict[str, Any]]]:
    """Split the published list into the three home-screen blocks."""
    grouped: dict[str, list[dict[str, Any]]] = {section: [] for section in SECTION_ORDER}
    for item in list_published_items(school_id):
        grouped.setdefault(item.get("section") or "", []).append(
            serialize_item(item, media_user_id=media_user_id)
        )
    return grouped


_CATEGORY_LABELS_ZH = {
    "emotion_behavior": "情绪与行为",
    "adhd_attention": "ADHD 注意力问题",
    "autism_spectrum": "自闭谱系",
    "learning_difficulty": "学习困难",
    "screens_games": "电子产品与游戏",
    "family_relation": "亲子关系",
    "school_issues": "学校问题",
    "adolescence": "青春期",
}


def create_video_item(
    *,
    category_code: str,
    title_zh: str,
    title_en: str,
    duration_sec: int,
    cos_key: str,
    school_id: str | None = None,
    cover_key: str | None = None,
    summary_zh: str = "",
    summary_en: str = "",
    uploader_id: str | None = None,
    review_status: str = REVIEW_PENDING,
    item_id: str | None = None,
) -> dict[str, Any]:
    """Persist an admin-uploaded video into media_catalog_items (dual-mode)."""
    code = category_code if category_code in _CATEGORY_LABELS_ZH else "emotion_behavior"
    return create_catalog_item(
        section=SECTION_VIDEO,
        category_code=code,
        category_label_zh=_CATEGORY_LABELS_ZH[code],
        title_zh=title_zh,
        title_en=title_en,
        duration_sec=duration_sec,
        cos_key=cos_key,
        printable_cos_key=None,
        school_id=school_id,
        cover_key=cover_key,
        summary_zh=summary_zh,
        summary_en=summary_en,
        uploader_id=uploader_id,
        review_status=review_status,
        item_id=item_id,
    )


def create_audio_item(
    *,
    title_zh: str,
    title_en: str,
    duration_sec: int,
    cos_key: str,
    school_id: str | None = None,
    uploader_id: str | None = None,
    review_status: str = REVIEW_PENDING,
) -> dict[str, Any]:
    """Persist an admin-uploaded calm audio ("给疲惫的你", Spec 13 T1.2 #2)."""
    return create_catalog_item(
        section=SECTION_AUDIO,
        category_code="calm",
        category_label_zh="给疲惫的你",
        title_zh=title_zh,
        title_en=title_en,
        duration_sec=duration_sec,
        cos_key=cos_key,
        printable_cos_key=None,
        school_id=school_id,
        uploader_id=uploader_id,
        review_status=review_status,
    )


def create_toolbox_item(
    *,
    title_zh: str,
    title_en: str,
    duration_sec: int,
    cos_key: str,
    printable_cos_key: str,
    school_id: str | None = None,
    cover_key: str | None = None,
    summary_zh: str = "",
    summary_en: str = "",
    uploader_id: str | None = None,
    review_status: str = REVIEW_PENDING,
) -> dict[str, Any]:
    """Persist a toolbox entry (printable PDF mandatory, demo video optional).

    ``cos_key`` carries the demo video key, or stays empty as an honest
    placeholder when only the printable was uploaded.
    """
    return create_catalog_item(
        section=SECTION_TOOLBOX,
        category_code="toolbox",
        category_label_zh="工具箱",
        title_zh=title_zh,
        title_en=title_en,
        duration_sec=duration_sec,
        cos_key=cos_key,
        printable_cos_key=printable_cos_key,
        school_id=school_id,
        cover_key=cover_key,
        summary_zh=summary_zh,
        summary_en=summary_en,
        uploader_id=uploader_id,
        review_status=review_status,
    )


def create_catalog_item(
    *,
    section: str,
    category_code: str,
    category_label_zh: str,
    title_zh: str,
    title_en: str,
    duration_sec: int,
    cos_key: str,
    printable_cos_key: str | None = None,
    school_id: str | None = None,
    sort_order: int = 50,
    cover_key: str | None = None,
    summary_zh: str = "",
    summary_en: str = "",
    uploader_id: str | None = None,
    review_status: str = REVIEW_PENDING,
    item_id: str | None = None,
) -> dict[str, Any]:
    """Persist one admin-uploaded catalog row, gated to pending review (WP3a C1).

    The row's review status is always written explicitly — uploads default to
    ``pending_review`` (parents cannot see the row until a reviewer approves,
    and no schema default could silently publish it); the sample-seed path
    passes ``approved`` for content that predates the gate.
    """
    from minna.shared.store import new_id

    resolved_id = (item_id or "").strip() or new_id("cat")
    row_dict = {
        "id": resolved_id,
        "school_id": school_id,
        "section": section,
        "category_code": category_code,
        "category_label_zh": category_label_zh,
        "title_zh": title_zh.strip() or category_label_zh,
        "title_en": title_en.strip() or title_zh.strip() or category_code,
        "duration_sec": max(1, int(duration_sec)),
        "cos_key": cos_key,
        "printable_cos_key": printable_cos_key,
        "cover_key": cover_key,
        "summary_zh": (summary_zh or "").strip(),
        "summary_en": (summary_en or "").strip(),
        "is_published": True,
        "review_status": review_status,
        "content_type": CONTENT_MEDIA,
        "uploader_id": uploader_id,
        "sort_order": sort_order,
    }
    with get_session_factory()() as session:
        session.add(
            MediaCatalogItem(
                id=resolved_id,
                school_id=school_id,
                section=section,
                category_code=category_code,
                category_label_zh=category_label_zh,
                title_zh=row_dict["title_zh"],
                title_en=row_dict["title_en"],
                duration_sec=row_dict["duration_sec"],
                cos_key=cos_key,
                printable_cos_key=printable_cos_key,
                cover_key=cover_key,
                summary_zh=row_dict["summary_zh"],
                summary_en=row_dict["summary_en"],
                is_published=True,
                review_status=review_status,
                content_type=CONTENT_MEDIA,
                uploader_id=uploader_id,
                sort_order=sort_order,
            )
        )
        session.commit()
    return row_dict


def find_item_by_cos_key(cos_key: str) -> dict[str, Any] | None:
    """Resolve the catalog row created for a knowledge storage_key (Spec 15 一鱼两吃).

    The upload center writes one media file into both the knowledge base and
    ``media_catalog_items``; the pipeline status endpoint uses this to surface
    the ``catalog_item_id`` for the newly published parent-side entry.
    """
    if not cos_key:
        return None
    stmt = select(MediaCatalogItem).where(MediaCatalogItem.cos_key == cos_key).limit(1)
    with get_session_factory()() as session:
        row = session.execute(stmt).scalars().first()
        return _row_dict(row) if row else None


def get_item(item_id: str) -> dict[str, Any] | None:
    """Fetch a catalog row regardless of publish state (admin takedown path)."""
    with get_session_factory()() as session:
        row = session.get(MediaCatalogItem, item_id)
        return _row_dict(row) if row else None


def unpublish_item(item_id: str) -> dict[str, Any] | None:
    """Set ``is_published=False`` synchronously; parents lose it immediately."""
    with get_session_factory()() as session:
        row = session.get(MediaCatalogItem, item_id)
        if row is None:
            return None
        row.is_published = False
        session.commit()
        return _row_dict(row)


def delete_item(item_id: str) -> dict[str, Any] | None:
    """Hard-delete a catalog row from Postgres and return its prior snapshot."""
    with get_session_factory()() as session:
        row = session.get(MediaCatalogItem, item_id)
        if row is None:
            return None
        snapshot = _row_dict(row)
        session.delete(row)
        session.commit()
        return snapshot


# ---------------------------------------------------------------------------
# WP3a review queue (C1/C2): approve / reject with separation of duties
# ---------------------------------------------------------------------------

def list_review_queue(school_id: str | None = None) -> list[dict[str, Any]]:
    """Pending-review rows across all four content kinds, oldest first."""
    stmt = select(MediaCatalogItem).where(MediaCatalogItem.review_status == REVIEW_PENDING)
    if school_id:
        stmt = stmt.where(
            (MediaCatalogItem.school_id == school_id) | (MediaCatalogItem.school_id.is_(None))
        )
    stmt = stmt.order_by(MediaCatalogItem.created_at.asc(), MediaCatalogItem.id.asc())
    with get_session_factory()() as session:
        return [_row_dict(row) for row in session.execute(stmt).scalars()]


def review_item(
    item_id: str,
    *,
    reviewer_id: str,
    decision: str,
    comment: str = "",
) -> dict[str, Any] | None:
    """Apply an approve/reject decision to one catalog row.

    ``approved`` publishes (parents see it immediately through the stricter
    gate); ``rejected`` keeps it invisible and records the reason. The caller
    enforces the separation-of-duties rule (uploader cannot review their own
    upload unless they are the ops super admin) — the ``self_review`` flag is
    stamped here so the backoffice can filter those rows.
    """
    if decision not in (REVIEW_APPROVED, REVIEW_REJECTED):
        return None
    with get_session_factory()() as session:
        row = session.get(MediaCatalogItem, item_id)
        if row is None:
            return None
        row.review_status = decision
        row.reviewer_id = reviewer_id
        row.reviewed_at = func.now()
        row.review_comment = (comment or "").strip() or None
        row.self_review = bool(row.uploader_id) and row.uploader_id == reviewer_id
        if decision == REVIEW_APPROVED:
            row.is_published = True
        session.commit()
        return _row_dict(row)


def admin_list_items(
    school_id: str | None = None,
    *,
    review_status: str | None = None,
) -> list[dict[str, Any]]:
    """Backoffice inventory, optionally filtered by review status.

    ``None`` keeps the legacy published-only view (is_published + approved);
    an explicit status returns every row carrying it.
    """
    stmt = select(MediaCatalogItem)
    if review_status is None:
        stmt = stmt.where(
            MediaCatalogItem.is_published.is_(True),
            MediaCatalogItem.review_status == REVIEW_APPROVED,
        )
    else:
        stmt = stmt.where(MediaCatalogItem.review_status == review_status)
    if school_id:
        stmt = stmt.where(
            (MediaCatalogItem.school_id == school_id) | (MediaCatalogItem.school_id.is_(None))
        )
    stmt = stmt.order_by(MediaCatalogItem.created_at.desc(), MediaCatalogItem.id.desc())
    with get_session_factory()() as session:
        return [_row_dict(row) for row in session.execute(stmt).scalars()]


# ---------------------------------------------------------------------------
# WP3b articles (C3/C4): long-form 图文 entries outside the home blocks
# ---------------------------------------------------------------------------

def create_article_item(
    *,
    title_zh: str,
    title_en: str = "",
    summary_zh: str = "",
    summary_en: str = "",
    body_zh: str,
    cover_key: str | None = None,
    school_id: str | None = None,
    uploader_id: str | None = None,
) -> dict[str, Any]:
    """Persist a long-form article; same review gate as uploads (WP3b C3)."""
    from minna.shared.store import new_id

    item_id = new_id("art")
    with get_session_factory()() as session:
        session.add(
            MediaCatalogItem(
                id=resolved_id,
                school_id=school_id,
                section="article",
                category_code="article",
                category_label_zh="文章",
                title_zh=title_zh.strip(),
                title_en=(title_en or "").strip(),
                duration_sec=0,
                cos_key=None,
                printable_cos_key=None,
                cover_key=cover_key,
                summary_zh=(summary_zh or "").strip(),
                summary_en=(summary_en or "").strip(),
                is_published=True,
                review_status=REVIEW_PENDING,
                content_type=CONTENT_ARTICLE,
                uploader_id=uploader_id,
                body_zh=body_zh,
                sort_order=50,
            )
        )
        session.commit()
    return get_item(item_id)  # type: ignore[return-value]


def update_article_item(
    item_id: str,
    *,
    title_zh: str | None = None,
    title_en: str | None = None,
    summary_zh: str | None = None,
    summary_en: str | None = None,
    body_zh: str | None = None,
    cover_key: str | None = None,
) -> dict[str, Any] | None:
    """Edit an article; content changes re-enter pending review (WP3b).

    Only articles are editable here — media rows are immutable re-upload
    artifacts. Any edit invalidates the previous approval: the row goes back
    to ``pending_review`` and disappears from the parent side until re-approved.
    """
    with get_session_factory()() as session:
        row = session.get(MediaCatalogItem, item_id)
        if row is None or (row.content_type or CONTENT_MEDIA) != CONTENT_ARTICLE:
            return None
        if title_zh is not None and title_zh.strip():
            row.title_zh = title_zh.strip()
        if title_en is not None:
            row.title_en = title_en.strip()
        if summary_zh is not None:
            row.summary_zh = summary_zh.strip()
        if summary_en is not None:
            row.summary_en = summary_en.strip()
        if body_zh is not None and body_zh.strip():
            row.body_zh = body_zh
        if cover_key is not None:
            row.cover_key = cover_key
        row.review_status = REVIEW_PENDING
        row.reviewer_id = None
        row.reviewed_at = None
        row.review_comment = None
        row.self_review = None
        row.is_published = True
        session.commit()
        return _row_dict(row)


def list_articles(
    school_id: str | None = None,
    *,
    published_only: bool = True,
) -> list[dict[str, Any]]:
    """Article rows. Parents get approved+published without bodies; the
    backoffice passes ``published_only=False`` for the full inventory."""
    stmt = select(MediaCatalogItem).where(MediaCatalogItem.content_type == CONTENT_ARTICLE)
    if published_only:
        stmt = stmt.where(
            MediaCatalogItem.is_published.is_(True),
            MediaCatalogItem.review_status == REVIEW_APPROVED,
        )
    if school_id:
        stmt = stmt.where(
            (MediaCatalogItem.school_id == school_id) | (MediaCatalogItem.school_id.is_(None))
        )
    stmt = stmt.order_by(MediaCatalogItem.created_at.desc(), MediaCatalogItem.id.desc())
    with get_session_factory()() as session:
        return [_row_dict(row) for row in session.execute(stmt).scalars()]


def get_article(item_id: str, *, published_only: bool = True) -> dict[str, Any] | None:
    """One article row (with body for the reader page)."""
    for article in list_articles(published_only=published_only):
        if article["id"] == item_id:
            return article
    return None
