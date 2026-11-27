from __future__ import annotations

import pytest
from scripts.import_video_sheet import load_payloads_with_media

from app.services.video_import import (
    PENDING_LIMITATIONS,
    VideoImportValidationError,
    build_video_payload,
)


def test_sheet_row_is_normalized_and_imported_inactive() -> None:
    payload = build_video_payload(
        {
            "video_id": "V018E",
            "catagory": "  Parent   Child Relationship ",
            "language ": "English",
            "title": " When my child says it's not fair ",
            "video_url": "https://drive.google.com/file/d/example/view?usp=sharing",
        },
        row_number=2,
    )

    assert payload["id"] == "V018E"
    assert payload["category"] == "Parent-Child Relationship"
    assert payload["language"] == "en"
    assert payload["active"] is False
    assert payload["placeholder"] is False
    assert PENDING_LIMITATIONS in str(payload["limitations"])


def test_active_row_requires_approved_retrieval_metadata() -> None:
    with pytest.raises(VideoImportValidationError, match="approved detailed summary"):
        build_video_payload(
            {
                "video_id": "V001E",
                "category": "Learning and Motivation",
                "language": "English",
                "title": "When your child says I can't",
                "video_url": "https://media.example.test/v001e.mp4",
                "active": "true",
            },
            row_number=2,
        )


def test_active_row_rejects_drive_viewer_url() -> None:
    with pytest.raises(VideoImportValidationError, match="Google Drive viewer URL"):
        build_video_payload(
            {
                "video_id": "V001E",
                "category": "Learning and Motivation",
                "language": "English",
                "title": "When your child says I can't",
                "video_url": "https://drive.google.com/uc?export=download&id=example",
                "summary": "An approved and sufficiently detailed retrieval summary.",
                "when_to_use": "A parent is concerned about a child saying they cannot do a task.",
                "do_not_use_for": "Situations requiring urgent professional intervention.",
                "active": "true",
            },
            row_number=2,
        )


def test_active_row_accepts_hosted_media_and_approved_cues() -> None:
    payload = build_video_payload(
        {
            "video_id": "V001E",
            "category": "Learning and Motivation",
            "language": "English",
            "title": "When your child says I can't",
            "video_url": "https://media.example.test/v001e.mp4",
            "summary": "An approved and sufficiently detailed retrieval summary.",
            "when_to_use": "A parent is concerned about a child saying they cannot do a task.",
            "do_not_use_for": "Situations requiring urgent professional intervention.",
            "active": "yes",
        },
        row_number=2,
    )

    assert payload["active"] is True
    assert payload["video_url"] == "https://media.example.test/v001e.mp4"


def test_active_row_requires_approved_do_not_use_for_boundaries() -> None:
    with pytest.raises(VideoImportValidationError, match="approved do_not_use_for"):
        build_video_payload(
            {
                "video_id": "V001E",
                "category": "Learning and Motivation",
                "language": "English",
                "title": "When your child says I can't",
                "video_url": "https://media.example.test/v001e.mp4",
                "summary": "An approved and sufficiently detailed retrieval summary.",
                "when_to_use": "A parent is concerned about a child saying they cannot do a task.",
                "active": "yes",
            },
            row_number=2,
        )


def test_do_not_use_for_maps_to_limitations() -> None:
    payload = build_video_payload(
        {
            "video_id": "V006E",
            "category": "Emotional Regulation videos",
            "language": "English",
            "title": "When your child says they are bullied",
            "video_url": "/media/videos/V006E.mp4",
            "summary": "An approved and sufficiently detailed retrieval summary.",
            "when_to_use": "My child told me that a classmate is bullying them.",
            "do_not_use_for": "Immediate physical danger requiring urgent adult intervention.",
            "active": "true",
        },
        row_number=7,
    )

    assert payload["active"] is True
    assert payload["category"] == "Emotional Regulation"
    assert payload["limitations"] == (
        "Immediate physical danger requiring urgent adult intervention."
    )


def test_local_media_activation_is_all_or_nothing(tmp_path) -> None:
    csv_path = tmp_path / "videos.csv"
    csv_path.write_text(
        "video_id,category,language,title,video_url,summary,when_to_use,do_not_use_for\n"
        "V001E,Learning and Motivation,English,Learning through effort,"
        "https://drive.google.com/file/d/example/view,"
        "An approved and sufficiently detailed retrieval summary.,"
        "My child gives up when learning becomes difficult.,None\n"
    )

    with pytest.raises(VideoImportValidationError, match="no local media file"):
        load_payloads_with_media(csv_path, language="en", media_dir=tmp_path)

    (tmp_path / "V001E.mp4").write_bytes(b"video")
    payloads = load_payloads_with_media(csv_path, language="en", media_dir=tmp_path)

    assert payloads[0]["active"] is True
    assert payloads[0]["video_url"] == "/media/videos/V001E.mp4"
    assert "Doctor-supplied source:" in str(payloads[0]["limitations"])
