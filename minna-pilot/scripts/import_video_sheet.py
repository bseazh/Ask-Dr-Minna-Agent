#!/usr/bin/env python3
"""Import a reviewed Google Sheet CSV export into the local video catalog."""

from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path
from urllib.parse import quote

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.core.config import Settings  # noqa: E402
from app.services.video_import import (  # noqa: E402
    VideoImportValidationError,
    build_video_payload,
    normalize_language,
    normalize_row,
)


def load_payloads(source: Path, *, language: str) -> list[dict[str, object]]:
    return load_payloads_with_media(source, language=language)


def find_local_media(item_id: str, media_dir: Path) -> Path | None:
    matches = [
        candidate
        for suffix in (".mp4", ".webm", ".mov")
        if (candidate := media_dir / f"{item_id}{suffix}").is_file()
    ]
    if len(matches) > 1:
        names = ", ".join(path.name for path in matches)
        raise VideoImportValidationError(f"Multiple local media files found for {item_id}: {names}")
    return matches[0] if matches else None


def load_payloads_with_media(
    source: Path,
    *,
    language: str,
    media_dir: Path | None = None,
) -> list[dict[str, object]]:
    with source.open(newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        if not reader.fieldnames:
            raise VideoImportValidationError("The CSV has no header row")
        payloads: list[dict[str, object]] = []
        errors: list[str] = []
        for row_number, row in enumerate(reader, start=2):
            normalized = normalize_row(row)
            if language and normalize_language(normalized.get("language", "")) != language:
                continue
            try:
                if media_dir is not None:
                    item_id = normalized.get("video_id", "")
                    media = find_local_media(item_id, media_dir)
                    if media is None:
                        raise VideoImportValidationError(
                            f"Row {row_number} has no local media file for {item_id}"
                        )
                    source_url = normalized.get("video_url", "")
                    normalized["video_url"] = f"/media/videos/{quote(media.name)}"
                    normalized["active"] = "true"
                    provenance = f"Doctor-supplied source: {source_url}"
                    limitations = normalized.get("limitations", "")
                    normalized["limitations"] = f"{limitations}\n{provenance}".strip()
                payloads.append(build_video_payload(normalized, row_number=row_number))
            except VideoImportValidationError as exc:
                errors.append(str(exc))
        if errors:
            raise VideoImportValidationError("\n".join(errors))
        if not payloads:
            raise VideoImportValidationError("No matching video rows were found")
        return payloads


def upsert_payloads(
    payloads: list[dict[str, object]],
    *,
    base_url: str,
    admin_password: str,
) -> tuple[int, int]:
    created = 0
    updated = 0
    with httpx.Client(base_url=base_url, timeout=30, follow_redirects=True) as client:
        login = client.post("/api/admin/login", json={"password": admin_password})
        login.raise_for_status()
        headers = {"X-CSRF-Token": login.json()["csrfToken"]}
        for payload in payloads:
            response = client.post("/api/admin/videos", json=payload, headers=headers)
            if response.status_code == 409:
                response = client.put(
                    f"/api/admin/videos/{payload['id']}",
                    json=payload,
                    headers=headers,
                )
                updated += 1
            else:
                created += 1
            response.raise_for_status()
    return created, updated


def main() -> int:
    settings = Settings(_env_file=ROOT / ".env")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "source",
        nargs="?",
        type=Path,
        default=ROOT / "backend/app/data/dr_minna_videos_english.csv",
    )
    parser.add_argument("--language", default="en")
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--admin-password", default=settings.admin_password)
    parser.add_argument(
        "--activate-local-media",
        action="store_true",
        help="Require a local media file for every row and activate the imported records.",
    )
    parser.add_argument(
        "--media-dir",
        type=Path,
        default=Path(settings.video_media_dir),
    )
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    if not args.source.is_file():
        raise SystemExit(f"CSV source not found: {args.source}")
    if not args.admin_password and not args.dry_run:
        raise SystemExit("An admin password is required to import video records")

    try:
        payloads = load_payloads_with_media(
            args.source,
            language=normalize_language(args.language),
            media_dir=args.media_dir if args.activate_local_media else None,
        )
    except VideoImportValidationError as exc:
        raise SystemExit(str(exc)) from exc

    if args.dry_run:
        print(f"Validated {len(payloads)} video records; no database changes made.")
        return 0

    created, updated = upsert_payloads(
        payloads,
        base_url=args.base_url,
        admin_password=args.admin_password,
    )
    print(
        f"Imported {len(payloads)} video records: {created} created, {updated} updated. "
        + (
            "All imported records use verified local media and are active."
            if args.activate_local_media
            else "Source-only rows remain inactive until local playback media is available."
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
