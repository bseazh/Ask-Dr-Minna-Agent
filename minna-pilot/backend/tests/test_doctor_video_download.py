from __future__ import annotations

import httpx
import pytest
from scripts.download_doctor_videos import (
    DriveConfirmationParser,
    drive_file_id,
    response_media_suffix,
)

from app.services.video_import import VideoImportValidationError


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        (
            "https://drive.google.com/file/d/abc_123/view?usp=sharing",
            "abc_123",
        ),
        (
            "https://drive.google.com/uc?export=download&id=abc_123",
            "abc_123",
        ),
    ],
)
def test_drive_file_id_accepts_supplied_link_formats(url: str, expected: str) -> None:
    assert drive_file_id(url) == expected


def test_drive_file_id_rejects_other_hosts() -> None:
    with pytest.raises(VideoImportValidationError, match="Unsupported source host"):
        drive_file_id("https://example.com/video.mp4")


def test_drive_confirmation_parser_reads_only_the_download_form() -> None:
    parser = DriveConfirmationParser()
    parser.feed(
        """
        <form id="other"><input name="ignore" value="1"></form>
        <form id="download-form" action="https://drive.usercontent.google.com/download">
          <input name="id" value="abc_123">
          <input name="confirm" value="t">
          <input name="uuid" value="confirmation-id">
        </form>
        """
    )

    assert parser.action == "https://drive.usercontent.google.com/download"
    assert parser.inputs == {
        "id": "abc_123",
        "confirm": "t",
        "uuid": "confirmation-id",
    }


def test_octet_stream_uses_safe_video_filename_suffix() -> None:
    response = httpx.Response(
        200,
        headers={
            "content-type": "application/octet-stream",
            "content-disposition": 'attachment; filename="V002E_example.mov"',
        },
    )

    assert response_media_suffix(response) == ".mov"
