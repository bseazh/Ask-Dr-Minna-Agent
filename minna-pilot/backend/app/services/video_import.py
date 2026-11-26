from __future__ import annotations

import re
from urllib.parse import urlparse


class VideoImportValidationError(ValueError):
    pass


HEADER_ALIASES = {
    "catagory": "category",
    "do not use for": "limitations",
    "video id": "video_id",
    "video url": "video_url",
}

CATEGORY_ALIASES = {
    "Emotional Regulation videos": "Emotional Regulation",
    "Parent Child Relationship": "Parent-Child Relationship",
}

LANGUAGE_ALIASES = {
    "english": "en",
    "en": "en",
    "mandarin": "zh-CN",
    "cantonese": "zh-HK",
}

PENDING_SUMMARY = (
    "Dr. Chau supplied source video. Detailed retrieval summary is pending approval before "
    "activation."
)

PENDING_LIMITATIONS = (
    "Imported inactive from Dr. Chau's supplied Google Sheet. The approved source video has "
    "not yet been copied to the controlled playable-media store."
)


def normalize_header(value: str) -> str:
    normalized = " ".join(value.replace("_", " ").strip().lower().split())
    return HEADER_ALIASES.get(normalized, normalized.replace(" ", "_"))


def normalize_text(value: object) -> str:
    return " ".join(str(value or "").split()).strip()


def normalize_language(value: object) -> str:
    raw = normalize_text(value)
    if not raw:
        return ""
    return LANGUAGE_ALIASES.get(raw.casefold(), raw)


def normalize_category(value: object) -> str:
    raw = normalize_text(value)
    return CATEGORY_ALIASES.get(raw, raw)


def parse_bool(value: object, *, default: bool = False) -> bool:
    raw = normalize_text(value).casefold()
    if not raw:
        return default
    if raw in {"1", "true", "yes", "y", "active"}:
        return True
    if raw in {"0", "false", "no", "n", "inactive"}:
        return False
    raise VideoImportValidationError(f"Unsupported boolean value: {value}")


def parse_duration(value: object) -> int | None:
    raw = normalize_text(value)
    if not raw:
        return None
    try:
        duration = int(float(raw))
    except ValueError as exc:
        raise VideoImportValidationError(f"Invalid duration_seconds: {value}") from exc
    if not 1 <= duration <= 86400:
        raise VideoImportValidationError(f"duration_seconds is out of range: {duration}")
    return duration


def is_drive_viewer_url(url: str) -> bool:
    parsed = urlparse(url)
    return parsed.hostname == "drive.google.com"


def is_approved_local_media_url(url: str) -> bool:
    parsed = urlparse(url)
    return (
        not parsed.scheme
        and not parsed.netloc
        and bool(re.fullmatch(r"/media/videos/[A-Za-z0-9][A-Za-z0-9._-]{0,159}", parsed.path))
    )


def normalize_row(raw_row: dict[str, object]) -> dict[str, str]:
    return {
        normalize_header(str(key)): normalize_text(value)
        for key, value in raw_row.items()
        if key is not None
    }


def build_video_payload(raw_row: dict[str, object], *, row_number: int) -> dict[str, object]:
    row = normalize_row(raw_row)
    required = ("video_id", "category", "language", "title", "video_url")
    missing = [field for field in required if not row.get(field)]
    if missing:
        raise VideoImportValidationError(
            f"Row {row_number} is missing required fields: {', '.join(missing)}"
        )

    item_id = row["video_id"]
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,79}", item_id):
        raise VideoImportValidationError(f"Row {row_number} has an unsafe video_id: {item_id}")

    video_url = row["video_url"]
    parsed_url = urlparse(video_url)
    if not is_approved_local_media_url(video_url) and (
        parsed_url.scheme != "https" or not parsed_url.hostname
    ):
        raise VideoImportValidationError(
            f"Row {row_number} must use an HTTPS or approved local video_url"
        )

    provided_summary = row.get("summary", "")
    transcript = row.get("transcript", "")
    when_to_use = row.get("when_to_use", "")
    example_questions = row.get("example_questions", "")
    limitations = row.get("limitations", "")
    active = parse_bool(row.get("active", ""), default=False)
    if active:
        if len(provided_summary) < 20:
            raise VideoImportValidationError(
                f"Row {row_number} cannot be active without an approved detailed summary"
            )
        if not any((transcript, when_to_use, example_questions)):
            raise VideoImportValidationError(
                f"Row {row_number} cannot be active without approved retrieval cues"
            )
        if not limitations:
            raise VideoImportValidationError(
                f"Row {row_number} cannot be active without approved do_not_use_for boundaries"
            )
        if is_drive_viewer_url(video_url):
            raise VideoImportValidationError(
                f"Row {row_number} cannot be active with a Google Drive viewer URL"
            )

    if not active and PENDING_LIMITATIONS not in limitations:
        limitations = f"{limitations}\n{PENDING_LIMITATIONS}".strip()

    return {
        "id": item_id,
        "title": row["title"],
        "category": normalize_category(row["category"]),
        "video_url": video_url,
        "thumbnail_url": row.get("thumbnail_url", ""),
        "caption_url": row.get("caption_url", ""),
        "summary": provided_summary or PENDING_SUMMARY,
        "transcript": transcript,
        "when_to_use": when_to_use,
        "example_questions": example_questions,
        "age_range": row.get("age_range", ""),
        "limitations": limitations,
        "language": normalize_language(row["language"]),
        "duration_seconds": parse_duration(row.get("duration_seconds", "")),
        "active": active,
        "placeholder": False,
    }
