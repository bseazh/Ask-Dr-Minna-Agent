"""Spec 16 M-C1: micro-lesson seeding produces real, rich, idempotent rows.

The tests drive the actual script module (importlib) so the production path
(``python scripts/seed_rich_media.py``) is exactly what gets exercised. The
warm-fallback narration bed is monkeypatched down to ~3s to keep the suite
fast (the real 15-25s design target is exercised by ``--verify`` and the
production MiniMax path); every media file is still genuinely synthesised and
streamed back through the catalog endpoints.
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
    # Suite speed-up only: shrink the fallback narration bed; covers, mp4
    # muxing and catalog rows stay on the real production code path.
    monkeypatch.setattr(module, "_voiceover_seconds_hint", lambda script: 3)
    monkeypatch.setattr(module, "AUDIO_SECONDS", 1)
    yield module
    shutil.rmtree(tmp_path / "storage", ignore_errors=True)


def test_seed_rich_media_creates_streamable_rows_and_files(seed_module):
    from fastapi.testclient import TestClient

    from minna.api.app import create_app

    stats = seed_module.seed_rich_media()
    assert stats["video"] == 16
    assert stats["audio"] == 4
    assert stats["toolbox"] == 4
    assert stats["voice_tts"] + stats["voice_fallback"] == 20  # 16 lessons + 4 tool demos

    with TestClient(create_app()) as client:
        # WP2 step 11 (G-11): provision a throwaway parent explicitly
        # (invite -> register -> password login); no seeded default account.
        session = seed_module.provision_parents(
            "http://testserver", client, school_id=seed_module.catalog.DEFAULT_SCHOOL_ID, count=1
        )[0]
        headers = session["headers"]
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


def test_seed_micro_lessons_carry_signed_cover_and_summary(seed_module):
    """Spec 16 M-C1: seeded rows expose cover_url (signed) + summary_zh, and the
    cover really is a 1280x720 PNG (never a colour bar or plain block)."""
    from fastapi.testclient import TestClient

    from minna.api.app import create_app

    seed_module.seed_rich_media()
    with TestClient(create_app()) as client:
        session = seed_module.provision_parents(
            "http://testserver", client, school_id=seed_module.catalog.DEFAULT_SCHOOL_ID, count=1
        )[0]
        headers = session["headers"]
        sections = client.get("/api/v1/catalog/home", headers=headers).json()
        lessons = [i for i in sections["video_library"] if i.get("cover_url")]
        assert len(lessons) >= 16
        for item in lessons:
            assert item["summary_zh"], item["title_zh"]
            cover = client.get(item["cover_url"])
            assert cover.status_code == 200, item["title_zh"]
            assert cover.content[:8] == b"\x89PNG\r\n\x1a\n"
        # 尺寸抽查：首张封面必须正好 1280x720。
        from PIL import Image

        import io

        with Image.open(io.BytesIO(lessons[0] and client.get(lessons[0]["cover_url"]).content)) as im:
            assert im.size == (1280, 720)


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


def test_seed_media_files_are_real_h264_720p_lesson_assets(seed_module):
    seed_module.seed_rich_media()
    storage = Path(os.environ["MINNA_STORAGE_LOCAL_DIR"])
    videos = sorted(storage.glob("catalog/videos/micro_lesson_*.mp4"))
    lesson_audios = sorted(storage.glob("catalog/audio/lessons/micro_lesson_*.mp3"))
    covers = sorted(storage.glob("catalog/covers/micro_lesson_*.png"))
    calm_audios = sorted(storage.glob("catalog/audio/seed_w8b_*.mp3"))
    pdfs = sorted(storage.glob("catalog/tools/seed_w8b_*.pdf"))
    assert len(videos) == 16 and len(lesson_audios) == 20  # 16 lessons + 4 tool demos
    assert len(covers) == 20  # 16 lessons + 4 toolbox demos
    assert len(calm_audios) == 4 and len(pdfs) == 4

    if not shutil.which("ffprobe"):
        pytest.skip("ffprobe unavailable")
    for video in videos[:2]:
        probe = subprocess.run(
            ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
             "stream=codec_name,width,height", "-of", "csv=p=0", str(video)],
            capture_output=True, text=True, check=True,
        )
        assert probe.stdout.strip().startswith("h264,1280,720")
        audio_probe = subprocess.run(
            ["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries",
             "stream=codec_name", "-of", "csv=p=0", str(video)],
            capture_output=True, text=True, check=True,
        )
        assert "aac" in audio_probe.stdout
    for audio in lesson_audios[:1] + calm_audios[:1]:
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


def test_lesson_scripts_match_wording_contract():
    """Spec 16 M-C1 #1: every lesson script is 120-180 chars with a ~30-char blurb."""
    module = _load_script()
    assert len(module.MICRO_LESSONS) == 16
    codes = {lesson[0] for lesson in module.MICRO_LESSONS}
    assert codes == set(module.catalog.VIDEO_CATEGORY_ORDER)
    for _code, _title_zh, _title_en, summary_zh, points, script in module.MICRO_LESSONS:
        assert 120 <= len(script) <= 180, (_title_zh, len(script))
        assert 18 <= len(summary_zh) <= 40, (_title_zh, len(summary_zh))
        assert len(points) == 3


def test_voiceover_uses_clone_voice_contract_and_caches_without_rebilling(seed_module, monkeypatch):
    """Spec 16 M-C1 #3 + Spec 17: MiniMax payload locks the clone voice + speed 1.0, and a
    cached narration file is never re-billed (a second call would explode)."""
    import httpx

    calls: list[dict] = []

    class _FakeResp:
        status_code = 200

        def json(self):
            return {"data": {"audio": "ffd8ff" + "ab" * 2400}}

    def fake_post(self, url, headers=None, json=None, **kwargs):
        calls.append({"url": url, "payload": json, "auth": (headers or {}).get("Authorization")})
        return _FakeResp()

    storage = Path(os.environ["MINNA_STORAGE_LOCAL_DIR"])
    voice_key = "catalog/audio/lessons/billing_probe.mp3"
    script = "测试讲稿" * 40

    # 1) Payload contract: exactly one billed call, clone voice + locked speed.
    monkeypatch.setenv("MINIMAX_API_KEY", "sk-test")
    monkeypatch.setenv("MINIMAX_GROUP_ID", "grp-1")
    monkeypatch.setattr(httpx.Client, "post", fake_post)
    seed_module._ensure_file(voice_key, lambda tmp: seed_module.synthesize_voiceover(tmp, script))
    assert len(calls) == 1
    payload = calls[0]["payload"]
    assert calls[0]["auth"] == "Bearer sk-test"
    assert "?GroupId=grp-1" in calls[0]["url"]
    assert payload["voice_setting"]["voice_id"] == seed_module.CLONE_VOICE_ID == "minna_cn_clone03"
    assert payload["voice_setting"]["speed"] == seed_module.VOICE_SPEED == 1.0
    assert payload["audio_setting"]["format"] == "mp3"

    # 2) Cache contract: replace the probe with a real warm bed, then re-run —
    # any second billed call would raise AssertionError inside fake_post.
    def exploding_post(self, url, **kwargs):
        raise AssertionError("cached narration was re-billed (second MiniMax call)")

    monkeypatch.delenv("MINIMAX_API_KEY", raising=False)
    storage.joinpath(voice_key).unlink()
    backend, seconds = seed_module._lesson_voiceover(voice_key, script)
    assert backend == "warm_fallback" and seconds >= 3
    monkeypatch.setattr(httpx.Client, "post", exploding_post)
    monkeypatch.setenv("MINIMAX_API_KEY", "sk-test")
    backend2, seconds2 = seed_module._lesson_voiceover(voice_key, script)
    assert backend2 == "warm_fallback"  # 缓存命中：文件已存在，未再走 TTS
    assert seconds2 >= 3


def test_voiceover_falls_back_without_key(seed_module, monkeypatch):
    """Key-less environments still get a real (non-silent) warm bed, never a
    fake or empty narration file."""
    monkeypatch.delenv("MINIMAX_API_KEY", raising=False)
    voice_key = "catalog/audio/lessons/no_key_probe.mp3"
    backend, seconds = seed_module._lesson_voiceover(voice_key, "共情先行的讲稿" * 30)
    assert backend == "warm_fallback"
    assert seconds >= 3
    path = Path(os.environ["MINNA_STORAGE_LOCAL_DIR"]) / voice_key
    assert path.is_file() and path.stat().st_size > 1024
    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
        capture_output=True, text=True, check=True,
    )
    assert float(probe.stdout.strip()) >= 3
