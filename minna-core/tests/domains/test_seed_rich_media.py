"""Spec 14 T1.4: rich-media seeding produces real, streamable, idempotent rows.

The tests drive the actual script module (importlib) so the production path
(``python scripts/seed_rich_media.py``) is exactly what gets exercised. ffmpeg
durations are monkeypatched down to keep the suite fast; every media file is
still genuinely synthesised and streamed back through the catalog endpoints.
"""
from __future__ import annotations

import importlib.util
import os
import shutil
import subprocess
from pathlib import Path

import pytest

_SCRIPT_PATH = Path(__file__).resolve().parents[2] / "scripts" / "seed_rich_media.py"


def _load_script():
    spec = importlib.util.spec_from_file_location("seed_rich_media_under_test", _SCRIPT_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture()
def seed_module(tmp_path, monkeypatch):
    monkeypatch.setenv("MINNA_STORAGE_LOCAL_DIR", str(tmp_path / "storage"))
    module = _load_script()
    monkeypatch.setattr(module, "VIDEO_SECONDS", 1)
    monkeypatch.setattr(module, "AUDIO_SECONDS", 1)
    monkeypatch.setattr(module, "TOOL_DEMO_SECONDS", 1)
    yield module
    shutil.rmtree(tmp_path / "storage", ignore_errors=True)


def test_seed_rich_media_creates_streamable_rows_and_files(seed_module):
    from fastapi.testclient import TestClient

    from minna.api.app import create_app

    stats = seed_module.seed_rich_media()
    assert stats["video"] == 16
    assert stats["audio"] == 4
    assert stats["toolbox"] == 4

    with TestClient(create_app()) as client:
        login = client.post(
            "/api/v1/auth/password/login", json={"account": "parent", "password": "Minna2026!"}
        )
        assert login.status_code == 200
        headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
        home = client.get("/api/v1/catalog/home", headers=headers)
        assert home.status_code == 200
        sections = home.json()
        assert len(sections["video_library"]) >= 16
        assert len(sections["audio_calm"]) >= 4
        assert len(sections["toolbox"]) >= 4

        # Every seeded item must stream: 200/206, never 404.
        for item in [*sections["video_library"], *sections["audio_calm"], *sections["toolbox"]]:
            url = client.get(f"/api/v1/catalog/items/{item['id']}/play-url", headers=headers)
            assert url.status_code == 200
            payload = url.json()
            for link in (payload.get("play_url"), payload.get("printable_url")):
                if not link:
                    continue
                stream = client.get(link, headers={"Range": "bytes=0-1023"})
                assert stream.status_code in (200, 206), (item["title_zh"], link)
            if payload.get("printable_url"):
                pdf = client.get(payload["printable_url"])
                assert pdf.content[:5] == b"%PDF-"


def test_seed_rich_media_is_idempotent_by_title(seed_module):
    first = seed_module.seed_rich_media()
    second = seed_module.seed_rich_media()
    assert first["video"] == 16 and second["video"] == 0
    assert first["audio"] == 4 and second["audio"] == 0
    assert first["toolbox"] == 4 and second["toolbox"] == 0

    # Same process, same store: no duplicated titles, catalog total stable.
    from minna.domains.catalog import service as catalog

    titles = [(i["section"], i["title_zh"]) for i in catalog.list_published_items()]
    assert len(titles) == len(set(titles))


def test_seed_media_files_are_real_h264_mp3_pdf(seed_module):
    seed_module.seed_rich_media()
    storage = Path(os.environ["MINNA_STORAGE_LOCAL_DIR"])
    videos = sorted(storage.glob("catalog/videos/seed_w8b_*.mp4"))
    audios = sorted(storage.glob("catalog/audio/seed_w8b_*.mp3"))
    pdfs = sorted(storage.glob("catalog/tools/seed_w8b_*.pdf"))
    assert len(videos) == 16 and len(audios) == 4 and len(pdfs) == 4

    if not shutil.which("ffprobe"):
        pytest.skip("ffprobe unavailable")
    for video in videos[:2]:
        probe = subprocess.run(
            ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
             "stream=codec_name,width,height", "-of", "csv=p=0", str(video)],
            capture_output=True, text=True, check=True,
        )
        assert probe.stdout.strip().startswith("h264,640,360")
    for audio in audios[:1]:
        probe = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=format_name", "-of", "csv=p=0", str(audio)],
            capture_output=True, text=True, check=True,
        )
        assert "mp3" in probe.stdout
    for pdf in pdfs[:1]:
        assert pdf.read_bytes()[:5] == b"%PDF-"


def test_toolbox_pdf_embeds_working_cjk_font(seed_module):
    """The registered CJK font must cover the Chinese titles (never tofu boxes)."""
    from reportlab.pdfbase import pdfmetrics

    font_name = seed_module.register_cjk_font()
    assert font_name in pdfmetrics.getRegisteredFontNames()
    width = pdfmetrics.stringWidth("育儿情绪工具箱", font_name, 12)
    assert width > 6 * 10  # real glyphs, not 0-width fallbacks
