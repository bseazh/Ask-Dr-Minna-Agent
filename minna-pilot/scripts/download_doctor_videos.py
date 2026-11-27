#!/usr/bin/env python3
"""Download Dr. Chau's authorized source videos into the private media directory."""

from __future__ import annotations

import argparse
import csv
import re
import sys
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.core.config import Settings  # noqa: E402
from app.services.video_import import (  # noqa: E402
    VideoImportValidationError,
    normalize_row,
)

SUPPORTED_MEDIA = {
    "video/mp4": ".mp4",
    "video/quicktime": ".mov",
    "video/webm": ".webm",
}
MAX_CONFIRMATION_BYTES = 1024 * 1024
DEFAULT_MAX_VIDEO_BYTES = 2 * 1024 * 1024 * 1024


class DriveConfirmationParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.action = ""
        self.inputs: dict[str, str] = {}
        self._in_download_form = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = {name: value or "" for name, value in attrs}
        if tag == "form" and values.get("id") == "download-form":
            self.action = values.get("action", "")
            self._in_download_form = True
        elif tag == "input" and self._in_download_form and values.get("name"):
            self.inputs[values["name"]] = values.get("value", "")

    def handle_endtag(self, tag: str) -> None:
        if tag == "form":
            self._in_download_form = False


def drive_file_id(url: str) -> str:
    parsed = urlparse(url)
    if parsed.hostname != "drive.google.com":
        raise VideoImportValidationError(f"Unsupported source host: {url}")
    path_match = parsed.path.split("/")
    if len(path_match) >= 4 and path_match[1:3] == ["file", "d"]:
        return path_match[3]
    query_id = parse_qs(parsed.query).get("id", [""])[0]
    if query_id:
        return query_id
    raise VideoImportValidationError(f"Could not read a Google Drive file ID from: {url}")


def existing_media(video_id: str, media_dir: Path) -> Path | None:
    matches = [
        path
        for suffix in SUPPORTED_MEDIA.values()
        if (path := media_dir / f"{video_id}{suffix}").is_file()
    ]
    if len(matches) > 1:
        names = ", ".join(path.name for path in matches)
        raise VideoImportValidationError(f"Multiple media files found for {video_id}: {names}")
    return matches[0] if matches else None


def response_media_suffix(response: httpx.Response) -> str | None:
    media_type = response.headers.get("content-type", "").split(";", 1)[0].lower()
    if media_type in SUPPORTED_MEDIA:
        return SUPPORTED_MEDIA[media_type]
    disposition = response.headers.get("content-disposition", "")
    match = re.search(r"filename\*?=(?:UTF-8''|\")?([^\";]+)", disposition, re.IGNORECASE)
    if match:
        suffix = Path(unquote(match.group(1))).suffix.lower()
        if suffix in SUPPORTED_MEDIA.values():
            return suffix
    return None


def _stream_video_response(
    response: httpx.Response,
    *,
    video_id: str,
    media_dir: Path,
    max_bytes: int,
) -> tuple[Path, int]:
    media_type = response.headers.get("content-type", "").split(";", 1)[0].lower()
    suffix = response_media_suffix(response)
    if suffix is None:
        raise VideoImportValidationError(
            f"{video_id} returned {media_type or 'an unknown content type'}, not video media"
        )
    target = media_dir / f"{video_id}{suffix}"
    part = media_dir / f".{video_id}{suffix}.part"
    downloaded = 0
    try:
        with part.open("wb") as handle:
            for chunk in response.iter_bytes(1024 * 1024):
                downloaded += len(chunk)
                if downloaded > max_bytes:
                    raise VideoImportValidationError(
                        f"{video_id} exceeds the configured {max_bytes}-byte limit"
                    )
                handle.write(chunk)
        if downloaded == 0:
            raise VideoImportValidationError(f"{video_id} downloaded an empty file")
        part.replace(target)
    except Exception:
        part.unlink(missing_ok=True)
        raise
    return target, downloaded


def download_drive_video(
    client: httpx.Client,
    *,
    video_id: str,
    source_url: str,
    media_dir: Path,
    max_bytes: int,
) -> tuple[Path, int]:
    file_id = drive_file_id(source_url)
    initial_url = "https://drive.google.com/uc"
    initial_params = {"export": "download", "id": file_id}
    with client.stream("GET", initial_url, params=initial_params) as response:
        response.raise_for_status()
        if response_media_suffix(response) is not None:
            return _stream_video_response(
                response,
                video_id=video_id,
                media_dir=media_dir,
                max_bytes=max_bytes,
            )
        body = bytearray()
        for chunk in response.iter_bytes():
            body.extend(chunk)
            if len(body) > MAX_CONFIRMATION_BYTES:
                raise VideoImportValidationError(
                    f"{video_id} returned an oversized non-video response"
                )

    parser = DriveConfirmationParser()
    parser.feed(body.decode("utf-8", errors="replace"))
    if not parser.action or not parser.inputs:
        raise VideoImportValidationError(
            f"{video_id} is not downloadable with the current Google Drive sharing settings"
        )
    with client.stream("GET", parser.action, params=parser.inputs) as response:
        response.raise_for_status()
        return _stream_video_response(
            response,
            video_id=video_id,
            media_dir=media_dir,
            max_bytes=max_bytes,
        )


def load_sources(source: Path, only: set[str]) -> list[tuple[str, str]]:
    with source.open(newline="", encoding="utf-8-sig") as handle:
        rows = [normalize_row(row) for row in csv.DictReader(handle)]
    sources = [
        (row.get("video_id", ""), row.get("video_url", ""))
        for row in rows
        if not only or row.get("video_id", "") in only
    ]
    if not sources:
        raise VideoImportValidationError("No matching video sources were found")
    missing = [video_id or "<missing video_id>" for video_id, url in sources if not url]
    if missing:
        raise VideoImportValidationError(
            f"Missing video_url for: {', '.join(missing)}"
        )
    return sources


def main() -> int:
    settings = Settings(_env_file=ROOT / ".env")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "source",
        nargs="?",
        type=Path,
        default=ROOT / "backend/app/data/dr_minna_videos_english.csv",
    )
    parser.add_argument(
        "--media-dir",
        type=Path,
        default=Path(settings.video_media_dir),
    )
    parser.add_argument(
        "--only",
        default="",
        help="Comma-separated video IDs to download; the default downloads every row.",
    )
    parser.add_argument("--max-video-bytes", type=int, default=DEFAULT_MAX_VIDEO_BYTES)
    args = parser.parse_args()

    if not args.source.is_file():
        raise SystemExit(f"CSV source not found: {args.source}")
    selected = {item.strip() for item in args.only.split(",") if item.strip()}
    try:
        sources = load_sources(args.source, selected)
    except VideoImportValidationError as exc:
        raise SystemExit(str(exc)) from exc

    args.media_dir.mkdir(parents=True, exist_ok=True)
    failures: list[str] = []
    with httpx.Client(
        follow_redirects=True,
        timeout=httpx.Timeout(300, connect=30),
        headers={"User-Agent": "Dr-Chau-Hybrid-Pilot-Media-Sync/1.0"},
    ) as client:
        for video_id, source_url in sources:
            try:
                present = existing_media(video_id, args.media_dir)
                if present is not None:
                    print(f"present: {present.name} ({present.stat().st_size} bytes)")
                    continue
                target, size = download_drive_video(
                    client,
                    video_id=video_id,
                    source_url=source_url,
                    media_dir=args.media_dir,
                    max_bytes=args.max_video_bytes,
                )
                print(f"downloaded: {target.name} ({size} bytes)")
            except (httpx.HTTPError, OSError, VideoImportValidationError) as exc:
                failures.append(f"{video_id}: {exc}")
                print(f"failed: {video_id}: {exc}", file=sys.stderr)

    if failures:
        raise SystemExit(
            f"Downloaded or verified {len(sources) - len(failures)} of {len(sources)} videos; "
            f"{len(failures)} failed. Records were not activated."
        )
    print(f"Downloaded or verified all {len(sources)} authorized videos.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
