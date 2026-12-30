#!/usr/bin/env python3
"""Idempotent importer: load videos_catalog.json + S3 keys into media_catalog_items.

Usage:
    PYTHONPATH=minna-core MINNA_DATABASE_URL=... python3 minna-core/scripts/import_s3_video_catalog.py \
        --catalog /opt/minna-hk/gdrive-videos/videos_catalog.json \
        --s3-prefix raw \
        --posters-prefix raw/_Posters \
        --unpublish-samples
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

from sqlalchemy import select

from minna.db.models import MediaCatalogItem
from minna.db.session import get_session_factory
from minna.domains.catalog.service import (
    CONTENT_MEDIA,
    DEFAULT_SCHOOL_ID,
    REVIEW_APPROVED,
    SECTION_VIDEO,
    VIDEO_CATEGORY_ORDER,
)

CATEGORY_LABELS_ZH: dict[str, str] = {
    "emotion_behavior": "情绪与行为",
    "adhd_attention": "ADHD 注意力问题",
    "autism_spectrum": "自闭谱系",
    "learning_difficulty": "学习困难",
    "screens_games": "电子产品与游戏",
    "family_relation": "亲子关系",
    "school_issues": "学校问题",
    "adolescence": "青春期",
}

SAMPLE_VIDEO_IDS = {f"vid_0{i}" for i in range(1, 9)}


def _clamp(value: str | None, limit: int) -> str:
    text = " ".join(str(value or "").split()).strip()
    if len(text) <= limit:
        return text
    return text[: max(0, limit - 1)].rstrip() + "…"


def normalize_category(raw: str | None) -> str:
    code = (raw or "").strip().lower()
    if code in CATEGORY_LABELS_ZH:
        return code
    # Fallback mapping for non-core tags (e.g. parent_wellbeing / founder_brand).
    aliases = {
        "parent_wellbeing": "family_relation",
        "founder_brand": "family_relation",
        "sleep_play": "emotion_behavior",
        "exams_pressure": "school_issues",
        "friendships_bullying": "school_issues",
    }
    return aliases.get(code, "family_relation")


def stable_item_id(entry: dict[str, Any]) -> str:
    raw_id = str(entry.get("video_id") or "").strip()
    if raw_id and len(raw_id) <= 40 and all(c.isalnum() or c in "_-" for c in raw_id):
        return raw_id
    basis = str(entry.get("rel_path") or entry.get("filename") or raw_id)
    digest = hashlib.sha1(basis.encode("utf-8")).hexdigest()[:16]
    return f"gdv_{digest}"


def build_s3_key(prefix: str, rel_path: str) -> str:
    clean_prefix = prefix.strip("/")
    clean_rel = rel_path.lstrip("/")
    if not clean_prefix:
        return clean_rel
    if clean_rel.startswith(clean_prefix + "/"):
        return clean_rel
    return f"{clean_prefix}/{clean_rel}"


def build_poster_key(entry: dict[str, Any], posters_prefix: str, s3_prefix: str) -> str | None:
    explicit = str(entry.get("poster_s3_key") or entry.get("cover_key") or "").strip()
    if explicit:
        return explicit[:300]
    poster_rel = str(entry.get("poster_rel_path") or "").strip()
    if poster_rel:
        return build_s3_key(s3_prefix if poster_rel.startswith("_Posters/") else posters_prefix, poster_rel)[:300]
    rel_path = str(entry.get("rel_path") or "").strip()
    if not rel_path:
        return None
    video_hash = hashlib.sha1(rel_path.encode("utf-8")).hexdigest()[:12]
    return build_s3_key(posters_prefix, f"{video_hash}.jpg")[:300]


def load_catalog_entries(path: Path) -> list[dict[str, Any]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        for key in ("videos", "items", "entries"):
            if isinstance(data.get(key), list):
                return data[key]
    raise ValueError(f"Unsupported catalog JSON shape in {path}")


def import_catalog(
    entries: list[dict[str, Any]],
    *,
    school_id: str = DEFAULT_SCHOOL_ID,
    s3_prefix: str = "raw",
    posters_prefix: str = "raw/_Posters",
    unpublish_samples: bool = False,
    dry_run: bool = False,
) -> dict[str, Any]:
    factory = get_session_factory()
    inserted = 0
    updated = 0
    skipped = 0
    by_category: dict[str, int] = {cat: 0 for cat in VIDEO_CATEGORY_ORDER}

    with factory() as session:
        for idx, entry in enumerate(entries, start=1):
            rel_path = str(entry.get("rel_path") or "").strip()
            s3_key = str(entry.get("s3_key") or "").strip() or (
                build_s3_key(s3_prefix, rel_path) if rel_path else ""
            )
            if not s3_key:
                skipped += 1
                continue
            if len(s3_key) > 300:
                skipped += 1
                continue

            item_id = stable_item_id(entry)
            cat_code = normalize_category(entry.get("app_category_code") or entry.get("category_code"))
            cat_label = CATEGORY_LABELS_ZH[cat_code]
            filename = str(entry.get("filename") or Path(s3_key).name)
            stem_title = Path(filename).stem
            title_zh = _clamp(entry.get("title_zh") or stem_title, 200)
            title_en = _clamp(entry.get("title_en") or title_zh, 200)
            summary_zh = _clamp(entry.get("summary_zh") or "", 300)
            summary_en = _clamp(entry.get("summary_en") or "", 300)
            duration_sec = int(round(float(entry.get("duration_seconds") or entry.get("duration_sec") or 0)))
            cover_key = build_poster_key(entry, posters_prefix, s3_prefix)

            by_category[cat_code] = by_category.get(cat_code, 0) + 1
            if dry_run:
                continue

            existing = session.get(MediaCatalogItem, item_id)
            if existing is None:
                session.add(
                    MediaCatalogItem(
                        id=item_id,
                        school_id=school_id,
                        section=SECTION_VIDEO,
                        category_code=cat_code,
                        category_label_zh=cat_label,
                        title_zh=title_zh,
                        title_en=title_en,
                        duration_sec=duration_sec,
                        cos_key=s3_key,
                        cover_key=cover_key,
                        summary_zh=summary_zh,
                        summary_en=summary_en,
                        is_published=True,
                        review_status=REVIEW_APPROVED,
                        content_type=CONTENT_MEDIA,
                        uploader_id="s3_import",
                        sort_order=1000 + idx,
                    )
                )
                inserted += 1
            else:
                existing.school_id = school_id
                existing.section = SECTION_VIDEO
                existing.category_code = cat_code
                existing.category_label_zh = cat_label
                existing.title_zh = title_zh
                existing.title_en = title_en
                existing.duration_sec = duration_sec
                existing.cos_key = s3_key
                existing.cover_key = cover_key
                existing.summary_zh = summary_zh
                existing.summary_en = summary_en
                existing.is_published = True
                existing.review_status = REVIEW_APPROVED
                existing.content_type = CONTENT_MEDIA
                existing.sort_order = 1000 + idx
                updated += 1

        unpublished_samples = 0
        if unpublish_samples and not dry_run:
            stmt = select(MediaCatalogItem).where(MediaCatalogItem.id.in_(SAMPLE_VIDEO_IDS))
            for row in session.scalars(stmt):
                if row.is_published:
                    row.is_published = False
                    unpublished_samples += 1

        if not dry_run:
            session.commit()

    return {
        "total_input": len(entries),
        "inserted": inserted,
        "updated": updated,
        "skipped": skipped,
        "unpublished_samples": unpublished_samples,
        "by_category": by_category,
        "dry_run": dry_run,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Import videos_catalog.json into media_catalog_items.")
    parser.add_argument("--catalog", required=True, help="Path to videos_catalog.json")
    parser.add_argument("--school-id", default=DEFAULT_SCHOOL_ID)
    parser.add_argument("--s3-prefix", default="raw")
    parser.add_argument("--posters-prefix", default="raw/_Posters")
    parser.add_argument("--unpublish-samples", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)

    entries = load_catalog_entries(Path(args.catalog))
    result = import_catalog(
        entries,
        school_id=args.school_id,
        s3_prefix=args.s3_prefix,
        posters_prefix=args.posters_prefix,
        unpublish_samples=args.unpublish_samples,
        dry_run=args.dry_run,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
