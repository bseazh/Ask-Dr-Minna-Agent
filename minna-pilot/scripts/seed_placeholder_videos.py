#!/usr/bin/env python3
"""Download verified test clips and upsert placeholder video records through the admin API."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from urllib.parse import quote

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.core.config import Settings

MAX_DOWNLOAD_BYTES = 80 * 1024 * 1024


def file_digest(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def ensure_download(item: dict[str, object], media_dir: Path) -> tuple[Path, bool]:
    file_name = str(item["file_name"])
    if Path(file_name).name != file_name or Path(file_name).suffix.lower() not in {".mp4", ".webm"}:
        raise ValueError(f"Unsafe placeholder filename: {file_name}")
    target = media_dir / file_name
    expected_digest = str(item["sha256"])
    expected_bytes = int(item["expected_bytes"])
    if (
        target.is_file()
        and target.stat().st_size == expected_bytes
        and file_digest(target) == expected_digest
    ):
        return target, False

    part = target.with_name(f"{target.name}.part")
    part.unlink(missing_ok=True)
    digest = hashlib.sha256()
    downloaded = 0
    try:
        with httpx.stream(
            "GET",
            str(item["download_url"]),
            follow_redirects=True,
            timeout=httpx.Timeout(120, connect=30),
            headers={"User-Agent": "Dr-Chau-Hybrid-Pilot-Test-Seed/1.0"},
        ) as response:
            response.raise_for_status()
            if not response.headers.get("content-type", "").lower().startswith("video/"):
                raise ValueError(f"Download is not video media: {file_name}")
            with part.open("wb") as handle:
                for chunk in response.iter_bytes(1024 * 1024):
                    downloaded += len(chunk)
                    if downloaded > MAX_DOWNLOAD_BYTES:
                        raise ValueError(f"Placeholder exceeds 80 MB: {file_name}")
                    digest.update(chunk)
                    handle.write(chunk)
        if downloaded != expected_bytes:
            raise ValueError(
                f"Unexpected size for {file_name}: expected {expected_bytes}, got {downloaded}"
            )
        if digest.hexdigest() != expected_digest:
            raise ValueError(f"SHA-256 mismatch for {file_name}")
        part.replace(target)
    except Exception:
        part.unlink(missing_ok=True)
        raise
    return target, True


def video_payload(item: dict[str, object], public_origin: str) -> dict[str, object]:
    source_url = str(item["source_url"])
    license_url = str(item["license_url"])
    limitations = (
        "TEST ONLY. This openly licensed placeholder validates retrieval and playback; it is not "
        f"Dr. Chau guidance and must not be used in a real pilot. Source: {source_url}. "
        f"Attribution: {item['attribution']}. License: {item['license']} ({license_url}). "
        f"Verified download SHA-256: {item['sha256']}."
    )
    return {
        "id": item["id"],
        "title": item["title"],
        "category": item["category"],
        "video_url": f"{public_origin.rstrip('/')}/test-media/{quote(str(item['file_name']))}",
        "thumbnail_url": "",
        "caption_url": "",
        "summary": item["summary"],
        "transcript": "",
        "when_to_use": item["when_to_use"],
        "example_questions": item["example_questions"],
        "age_range": item["age_range"],
        "limitations": limitations,
        "language": item["language"],
        "duration_seconds": item["duration_seconds"],
        "active": True,
        "placeholder": True,
    }


def main() -> int:
    settings = Settings(_env_file=ROOT / ".env")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--admin-password", default=settings.admin_password)
    parser.add_argument(
        "--manifest",
        type=Path,
        default=ROOT / "backend/app/data/placeholder_videos.json",
    )
    parser.add_argument(
        "--media-dir",
        type=Path,
        default=Path(settings.placeholder_media_dir),
    )
    args = parser.parse_args()

    if settings.app_env == "production":
        raise SystemExit("Refusing to seed placeholder media when APP_ENV=production")
    if not args.admin_password:
        raise SystemExit("An admin password is required to seed placeholder records")

    records = json.loads(args.manifest.read_text())
    args.media_dir.mkdir(parents=True, exist_ok=True)
    with httpx.Client(base_url=args.base_url, timeout=30, follow_redirects=True) as client:
        login = client.post("/api/admin/login", json={"password": args.admin_password})
        login.raise_for_status()
        headers = {"X-CSRF-Token": login.json()["csrfToken"]}

        for item in records:
            target, downloaded = ensure_download(item, args.media_dir)
            payload = video_payload(item, settings.public_origin)
            response = client.post("/api/admin/videos", json=payload, headers=headers)
            if response.status_code == 409:
                response = client.put(
                    f"/api/admin/videos/{item['id']}",
                    json=payload,
                    headers=headers,
                )
            response.raise_for_status()
            action = "downloaded" if downloaded else "verified"
            print(f"{action}: {target.name}; upserted: {item['id']}")

    print(f"Seeded {len(records)} local placeholder videos. Do not use them in a real pilot.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
