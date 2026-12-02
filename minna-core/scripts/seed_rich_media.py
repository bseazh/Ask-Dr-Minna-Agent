#!/usr/bin/env python
"""Seed the rich-media catalog with real, streamable files (Spec 14 T1.4).

Generates actual H.264 MP4 videos (8 parenting categories x 2), four calm MP3
relaxation audios and four toolbox entries (demo MP4 + real Chinese A4
printable PDF) through ffmpeg, then registers them in the real catalog model
(``catalog.service.create_*_item``) so the parent home shelf and the Wave 8
admin upload center list them like any other published item.

Idempotency: catalog rows are keyed by ``(section, title_zh)`` -- a rerun never
duplicates a row; media files are keyed by their storage key -- an existing
non-empty file is reused, a missing file is regenerated (self-healing after a
storage wipe). The legacy Wave-0 sample rows (``vid_01`` ... ``tool_03``) also
get their fixed storage keys materialised so the home shelf never 404s.

Usage:
    python scripts/seed_rich_media.py                 # seed + summary
    python scripts/seed_rich_media.py --verify        # seed + full HTTP check
    MINNA_STORE_BACKEND=postgres python scripts/seed_rich_media.py
                                                      # production (default memory)

Media synthesis needs the ``ffmpeg`` binary on PATH and ``reportlab`` from
requirements.txt. PDF Chinese typography needs one CJK font: set
``MINNA_CJK_FONT`` to a TTF/TTC path or rely on the built-in probe list (Linux
Noto CJK / WQY, macOS Arial Unicode / STHeiti / Songti). The script refuses to
emit a PDF with missing glyphs -- it exits with an explicit error instead.
"""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from minna.domains.catalog import service as catalog  # noqa: E402
from minna.domains.catalog.signing import resolve_local_media_path  # noqa: E402

VIDEO_SECONDS = 4
AUDIO_SECONDS = 20
TOOL_DEMO_SECONDS = 4
MIN_VALID_FILE_BYTES = 1024

# (category_code, title_zh, title_en, color_a, color_b, tone_hz)
VIDEO_LIBRARY: tuple[tuple[str, str, str, str, str, int], ...] = (
    ("emotion_behavior", "孩子在超市躺地大哭：当下的第一步怎么做", "Tantrum in public: the very first step", "4A6FA5", "E8C475", 196),
    ("emotion_behavior", "早上叫了三遍还不动，一催就发脾气怎么办", "Morning nagging turns into a meltdown", "5B8C5A", "F2D7A7", 220),
    ("adhd_attention", "写作业坐不住，五分钟喝一次水怎么破", "Homework wiggles: the five-minute water run", "7B6FA8", "C9E4DE", 246),
    ("adhd_attention", "把专注开关找回来：三个在家能玩的小游戏", "Three at-home focus games", "6A8FBF", "EFD9B4", 261),
    ("autism_spectrum", "谱系孩子换活动就崩溃：视觉过渡卡这样用", "Transition cards for autistic routines", "3F7E8C", "D8E8D8", 174),
    ("autism_spectrum", "提前预告与计时器：让日常过渡不再失控", "Timers and previews for smoother transitions", "4E8D7C", "EAE2CF", 164),
    ("learning_difficulty", "作业拖到半夜：把大任务切成小块", "Slice big homework into small wins", "9C6B9E", "D6E4F0", 233),
    ("learning_difficulty", "陪写作业不吼叫：先练启动，再谈坚持", "Start first, sustain later: no-yelling homework", "8C7B6B", "F0E6D2", 207),
    ("screens_games", "约定时间到了收平板就大哭，怎么温和而坚定", "Holding the screen rule with warmth", "6B5B8C", "F2C9B4", 185),
    ("screens_games", "和孩子一起定「屏幕公约」：参与才有执行", "Co-sign the family screen pact", "5C6B9C", "D2E8F2", 210),
    ("family_relation", "老大觉得我们偏心弟弟妹妹，怎么跟老大连心", "Reaching the jealous older child", "A86B6B", "E8D8C4", 198),
    ("family_relation", "二胎争抢玩具：不当法官，当翻译", "Sibling fights: translate, don't judge", "9C7B5B", "D8E8E4", 176),
    ("school_issues", "孩子说在学校没朋友、被抢东西也不敢说", "When school feels friendless", "6B8CA8", "F2E2C9", 217),
    ("school_issues", "帮害羞的孩子迈出社交第一步：角色扮演练习", "Role-play the first social step", "7B9C8C", "E4D6F0", 229),
    ("adolescence", "青春期一回家就锁门，说两句就嫌烦顶嘴", "The locked bedroom years", "5B6B7C", "C9D8E8", 168),
    ("adolescence", "打开话匣子：先接情绪，再谈事情", "Feelings first, facts later with teens", "6B7C5B", "E8F2D8", 192),
)

# Spec 14 T1.4 exact audio titles.
AUDIO_LIBRARY: tuple[tuple[str, str, int, float, int], ...] = (
    ("睡前三分钟：放下今天的自责", "Three minutes tonight: put down the self-blame", 174, 0.25, 180),
    ("不小心朝孩子发火后，如何温和修复", "How to repair gently after losing your temper", 196, 0.35, 150),
    ("早高峰出门前的一分钟深呼吸", "One mindful minute before the morning rush", 220, 0.5, 60),
    ("给疲惫家长的肯定练习：你已经做得够好了", "Affirmation practice: you are doing enough", 164, 0.2, 240),
)

# Spec 14 T1.4 exact toolbox titles; bullets become the real printable PDF body.
TOOLBOX_LIBRARY: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    (
        "早晚日常视觉时间表（可打印贴墙版）",
        "Morning & Evening Visual Schedule (print-and-stick)",
        (
            "把一天分成「早上」「放学后」「睡前」三段，每段只贴 4-6 张图卡，宁少勿多。",
            "图卡顺序和孩子一起排：他参与排的顺序，他更愿意跟着走。",
            "完成一张翻一张或贴一张贴纸，让进展看得见，不用催。",
            "早上段建议只保留：起床、上厕所、穿衣、吃早餐、背包、出门。",
            "孩子卡住时，指图卡说话（「下一张是什么？」），不重复口头催促。",
            "坚持同一张表至少两周再调整；调整时和孩子说明改了什么、为什么。",
        ),
    ),
    (
        "家庭情绪温度计与冷静角指南",
        "Family Emotion Thermometer & Calm Corner Guide",
        (
            "温度计分 5 格：蓝色平静、绿色有点烦、黄色生气、橙色很生气、红色爆发。",
            "全家每人一个夹子，一天中随时移动自己的夹子，让孩子看到大人也会生气。",
            "冷静角不是罚站角：放软垫、抱枕、绘本和情绪瓶，孩子可以自己选择去。",
            "约定「红色之前可以先去冷静角」，在黄色阶段就练习离开现场。",
            "孩子平静后复盘：刚才是什么把你推高的？下次哪一格就可以开始求助？",
            "大人发火后要用行动修复：道歉、说明、拥抱，示范「情绪可以恢复」。",
        ),
    ),
    (
        "电子屏幕温和约定卡（亲子共签版）",
        "Family Screen-Time Pact (parent-child co-signed)",
        (
            "约定由亲子共同起草：孩子先说「我想要的」，家长再说「我担心的」。",
            "写清三件事：什么时候可以玩、一次玩多久、在哪里存放设备。",
            "时间用「集数/局数」代替「分钟」，孩子自己看得到结束点。",
            "结束前 5 分钟给一次提醒，结束时由孩子自己按下暂停，而不是大人抢夺。",
            "违规后果提前写好并与屏幕无关：不翻倍没收、不当众羞辱、不连坐。",
            "全家签名贴在客厅；每两周家庭会议回顾一次，孩子可以提案修改。",
        ),
    ),
    (
        "具体夸奖（Praise）每日练习速查卡",
        "Daily Specific-Praise Quick Reference Card",
        (
            "夸具体行为，不夸聪明：「你把积木按颜色分类了」优于「你真棒」。",
            "夸过程和策略：「你试了三种方法才拼好」，不夸结果。",
            "夸可见的细节：说出你看到的那一瞬间，孩子才知道你真的在注意他。",
            "每天至少 3 次具体夸奖，错开时间点：早餐后、放学后、睡前。",
            "孩子失败时夸尝试：「这次没成，但你没有扔积木，还检查了每一层。」",
            "避免比较式夸奖（「比弟弟强」）；只和孩子自己的过去比。",
        ),
    ),
)

PDF_FOOTNOTE = "Dr Minna 家庭支持中心 · 本卡片可自由打印、贴墙使用 · 配合视频演示效果更佳"

# Shared body for the fixed-key legacy sample printables (tool_01..03); honest
# generic guidance instead of pretending they match a specific tool's theme.
_LEGACY_TOOL_BULLETS: tuple[str, ...] = (
    "打印本页并贴在家庭常用区域，和孩子一起逐条阅读。",
    "先选一条最容易的开始，坚持一周后再增加下一条。",
    "配套演示视频在 Dr Minna 首页工具箱中可以随时观看。",
    "每周家庭会议回顾：哪一条最有效？哪一条需要调整？",
    "遇到困难时，可以在对话页把具体情况告诉 Dr Minna。",
)


# ---------------------------------------------------------------------------
# CJK font resolution (PDF must never render missing glyphs)
# ---------------------------------------------------------------------------

_FONT_CANDIDATES: tuple[str, ...] = (
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/opentype/noto/NotoSerifCJK-Regular.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
    "/usr/share/fonts/wqy-zenhei/wqy-zenhei.ttc",
    "/usr/share/fonts/truetype/arphic/uming.ttc",
    "/System/Library/Fonts/Supplemental/Arial Unicode.ttf",
    "/System/Library/Fonts/STHeiti Light.ttc",
    "/System/Library/Fonts/STHeiti Medium.ttc",
    "/System/Library/Fonts/Supplemental/Songti.ttc",
    "/System/Library/Fonts/Hiragino Sans GB.ttc",
)

_GLYPH_PROBE = "育儿情绪工具箱早上起床温和坚定约定卡"


def _probe_ttf(path: str) -> str | None:
    """Return the reportlab-registered font name for ``path`` covering the probe string."""
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont, TTFontFile

    indices = range(0, 6) if path.lower().endswith(".ttc") else [None]
    for idx in indices:
        try:
            face = TTFontFile(path, subfontIndex=idx) if idx is not None else TTFontFile(path)
            if not all(ord(ch) in face.charToGlyph for ch in _GLYPH_PROBE):
                continue
            name = f"MinnaCJK-{abs(hash(path)) % 10000}{idx or 0}"
            pdfmetrics.registerFont(TTFont(name, path, subfontIndex=idx or 0))
            return name
        except Exception:
            continue
    return None


def register_cjk_font() -> str:
    """Register and return one CJK-capable TTF for PDF embedding."""
    candidates = []
    env_font = os.environ.get("MINNA_CJK_FONT", "").strip()
    if env_font:
        candidates.append(env_font)
    candidates.extend(_FONT_CANDIDATES)
    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            name = _probe_ttf(candidate)
            if name:
                return name
    raise SystemExit(
        "seed_rich_media: no CJK-capable font found. Install fonts-noto-cjk "
        "(Debian/Ubuntu: `sudo apt-get install -y fonts-noto-cjk`) or set "
        "MINNA_CJK_FONT=/path/to/a/Chinese.ttf. Refusing to emit a PDF with "
        "missing Chinese glyphs."
    )


# ---------------------------------------------------------------------------
# Media synthesis (ffmpeg) with atomic self-healing writes
# ---------------------------------------------------------------------------

def _ensure_file(storage_key: str, build) -> Path:
    """Reuse the existing non-empty file, otherwise build it atomically.

    The in-flight name keeps the real suffix (``x.mp4.partial.mp4``) because
    ffmpeg infers the muxer from the output extension -- a bare ``.tmp`` would
    fail with "Unable to choose an output format".
    """
    path = resolve_local_media_path(storage_key)
    if path.is_file() and path.stat().st_size >= MIN_VALID_FILE_BYTES:
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.partial{path.suffix}")
    try:
        build(tmp)
        if not tmp.is_file() or tmp.stat().st_size < MIN_VALID_FILE_BYTES:
            raise RuntimeError(f"media synthesis produced nothing usable for {storage_key}")
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)
    return path


def _run_ffmpeg(args: list[str]) -> None:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise SystemExit("seed_rich_media: ffmpeg binary not found on PATH.")
    subprocess.run([ffmpeg, "-y", "-hide_banner", "-loglevel", "error", *args], check=True)


def build_video(path: Path, *, color_a: str, color_b: str, seconds: int, tone_hz: int) -> None:
    """Light H.264 MP4: slow colour-gradient visual + a soft tone bed, streamable."""
    _run_ffmpeg(
        [
            "-f", "lavfi", "-i",
            f"gradients=s=640x360:d={seconds}:speed=0.03:c0=0x{color_a}:c1=0x{color_b}",
            "-f", "lavfi", "-i", f"sine=frequency={tone_hz}:sample_rate=44100",
            "-shortest",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "veryfast",
            "-movflags", "+faststart",
            "-c:a", "aac", "-b:a", "48k",
            str(path),
        ]
    )


def build_audio(path: Path, *, tone_hz: int, tremolo_hz: float, seconds: int) -> None:
    """Calm MP3: slow-breathing sine with a gentle tremolo, playable anywhere."""
    _run_ffmpeg(
        [
            "-f", "lavfi", "-i", f"sine=frequency={tone_hz}:duration={seconds}:sample_rate=44100",
            "-af", f"tremolo=f={tremolo_hz}:d=0.7,volume=0.5",
            "-c:a", "libmp3lame", "-q:a", "9",
            str(path),
        ]
    )


def build_tool_pdf(path: Path, *, title: str, bullets: tuple[str, ...]) -> None:
    """Real Chinese A4 printable: title, ruled sections and wrapped body text."""
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    font = register_cjk_font()
    width, height = A4
    margin = 54
    c = canvas.Canvas(str(path), pagesize=A4)
    c.setTitle(title)

    # Header band + title.
    c.setFillColorRGB(0.29, 0.44, 0.65)
    c.rect(0, height - 110, width, 110, stroke=0, fill=1)
    c.setFillColorRGB(1, 1, 1)
    c.setFont(font, 22)
    c.drawString(margin, height - 64, title)
    c.setFont(font, 11)
    c.drawString(margin, height - 88, "Dr Minna 家长实用工具 · 可打印 A4")

    # Body: numbered, width-wrapped bullets.
    y = height - 150
    c.setFillColorRGB(0.12, 0.12, 0.14)
    max_chars = 34  # conservative wrap for 12pt CJK across the A4 text column
    for i, bullet in enumerate(bullets, start=1):
        c.setFont(font, 12)
        c.setFillColorRGB(0.29, 0.44, 0.65)
        c.drawString(margin, y, f"{i}.")
        c.setFillColorRGB(0.12, 0.12, 0.14)
        line_x = margin + 22
        for chunk in _wrap_cjk(bullet, max_chars):
            c.drawString(line_x, y, chunk)
            y -= 20
        y -= 14
        if y < 120:
            c.showPage()
            y = height - 90

    # Footer.
    c.setFillColorRGB(0.45, 0.45, 0.5)
    c.setFont(font, 9)
    c.drawString(margin, 46, PDF_FOOTNOTE)
    c.showPage()
    c.save()


def _wrap_cjk(text: str, max_chars: int) -> list[str]:
    """Character-level wrap that never splits a sentence mid-punctuation badly."""
    lines: list[str] = []
    current = ""
    for ch in text:
        current += ch
        if len(current) >= max_chars and ch in "，。；：、）」！？ ":
            lines.append(current)
            current = ""
    if current:
        lines.append(current)
    return lines or [""]


# ---------------------------------------------------------------------------
# Catalog registration (idempotent by section + title)
# ---------------------------------------------------------------------------

def _existing_titles() -> set[tuple[str, str]]:
    return {(item.get("section") or "", item.get("title_zh") or "") for item in catalog.list_published_items()}


def _materialise_legacy_samples() -> int:
    """Give the fixed-key Wave-0 sample rows real files (home shelf never 404s)."""
    built = 0
    for row_index, row in enumerate(catalog.seed_items(catalog.DEFAULT_SCHOOL_ID)):
        media_key = row.get("cos_key")
        printable_key = row.get("printable_cos_key")
        if media_key:
            before = resolve_local_media_path(media_key)
            if media_key.lower().endswith(".mp3"):
                builder = lambda p, i=row_index: build_audio(  # noqa: E731
                    p, tone_hz=174 + i * 14, tremolo_hz=0.3, seconds=AUDIO_SECONDS
                )
            else:
                builder = lambda p, i=row_index: build_video(  # noqa: E731
                    p, color_a="4A6FA5", color_b="E8C475", seconds=VIDEO_SECONDS, tone_hz=196 + i * 6
                )
            _ensure_file(media_key, builder)
            if not before.is_file():
                built += 1
        if printable_key:
            before = resolve_local_media_path(printable_key)
            _ensure_file(
                printable_key,
                lambda p, r=row: build_tool_pdf(
                    p,
                    title=f"{r['title_zh']}（可打印版）",
                    bullets=_LEGACY_TOOL_BULLETS,
                ),
            )
            if not before.is_file():
                built += 1
    return built


def seed_rich_media(school_id: str = catalog.DEFAULT_SCHOOL_ID) -> dict[str, int]:
    """Seed everything; returns counters of what was actually created."""
    stats = {"video": 0, "audio": 0, "toolbox": 0, "legacy_files": 0}
    stats["legacy_files"] = _materialise_legacy_samples()
    known = _existing_titles()

    for index, (code, title_zh, title_en, color_a, color_b, tone) in enumerate(VIDEO_LIBRARY):
        if (catalog.SECTION_VIDEO, title_zh) in known:
            continue
        key = f"catalog/videos/seed_w8b_{index:02d}.mp4"
        _ensure_file(key, lambda p, a=color_a, b=color_b, t=tone: build_video(p, color_a=a, color_b=b, seconds=VIDEO_SECONDS, tone_hz=t))
        catalog.create_video_item(
            category_code=code,
            title_zh=title_zh,
            title_en=title_en,
            duration_sec=VIDEO_SECONDS,
            cos_key=key,
            school_id=school_id,
        )
        stats["video"] += 1

    for index, (title_zh, title_en, tone, tremolo, seconds) in enumerate(AUDIO_LIBRARY):
        if (catalog.SECTION_AUDIO, title_zh) in known:
            continue
        key = f"catalog/audio/seed_w8b_{index:02d}.mp3"
        _ensure_file(key, lambda p, t=tone, tr=tremolo, s=seconds: build_audio(p, tone_hz=t, tremolo_hz=tr, seconds=s))
        catalog.create_audio_item(
            title_zh=title_zh,
            title_en=title_en,
            duration_sec=seconds,
            cos_key=key,
            school_id=school_id,
        )
        stats["audio"] += 1

    for index, (title_zh, title_en, bullets) in enumerate(TOOLBOX_LIBRARY):
        if (catalog.SECTION_TOOLBOX, title_zh) in known:
            continue
        pdf_key = f"catalog/tools/seed_w8b_{index:02d}.pdf"
        demo_key = f"catalog/tools/demo/seed_w8b_{index:02d}.mp4"
        _ensure_file(pdf_key, lambda p, t=title_zh, b=bullets: build_tool_pdf(p, title=t, bullets=b))
        _ensure_file(demo_key, lambda p, i=index: build_video(p, color_a="6B5B8C", color_b="C9E4DE", seconds=TOOL_DEMO_SECONDS, tone_hz=200 + i * 8))
        catalog.create_toolbox_item(
            title_zh=title_zh,
            title_en=title_en,
            duration_sec=TOOL_DEMO_SECONDS,
            cos_key=demo_key,
            printable_cos_key=pdf_key,
            school_id=school_id,
        )
        stats["toolbox"] += 1
    return stats


# ---------------------------------------------------------------------------
# --verify: real HTTP pass over a throwaway uvicorn port, then cleanup
# ---------------------------------------------------------------------------

def _verify(school_id: str) -> None:
    """Seed into a scratch storage dir, then exercise the real endpoints.

    Isolation contract: forced to the memory backend (never a production
    database) and a scratch MINNA_STORAGE_LOCAL_DIR that is removed afterwards;
    a real uvicorn instance on a pre-bound loopback port exercises the same
    streaming path a browser uses. Nothing outside the scratch dir is touched.
    """
    import socket
    import threading
    import time

    import httpx
    import uvicorn

    os.environ["MINNA_STORE_BACKEND"] = "memory"
    scratch = Path("/tmp/minna_seed_verify_storage")
    shutil.rmtree(scratch, ignore_errors=True)
    os.environ["MINNA_STORAGE_LOCAL_DIR"] = str(scratch)

    from fastapi.testclient import TestClient

    from minna.api.app import create_app

    # In-process pass (memory backend shares default_store with this process).
    with TestClient(create_app()) as client:
        seed_rich_media(school_id)
        _assert_catalog_over_http(client, label="in-process")

    # Real-port pass: same app on a pre-bound ephemeral loopback port.
    with socket.socket() as binder:
        binder.bind(("127.0.0.1", 0))
        port = binder.getsockname()[1]
    config = uvicorn.Config(create_app(), host="127.0.0.1", port=port, log_level="error")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    try:
        base = f"http://127.0.0.1:{port}"
        deadline = time.time() + 15
        while True:
            try:
                if httpx.get(f"{base}/api/v1/health", timeout=2, trust_env=False).status_code == 200:
                    break
            except httpx.HTTPError:
                pass
            if time.time() > deadline:
                raise RuntimeError("verify server did not come up on its port")
            time.sleep(0.1)
        with httpx.Client(base_url=base, timeout=30, trust_env=False) as http:
            login = http.post(
                "/api/v1/auth/password/login", json={"account": "parent", "password": "Minna2026!"}
            )
            login.raise_for_status()
            headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
            home = http.get("/api/v1/catalog/home", headers=headers)
            home.raise_for_status()
            sections = home.json()
            streamed = 0
            for label, items in (
                ("video_library", sections["video_library"]),
                ("audio_calm", sections["audio_calm"]),
                ("toolbox", sections["toolbox"]),
            ):
                assert items, f"{label} empty"
                for item in items:
                    url = http.get(f"/api/v1/catalog/items/{item['id']}/play-url", headers=headers).json()
                    for link in (url.get("play_url"), url.get("printable_url")):
                        if not link:
                            continue
                        resp = http.get(link, headers={"Range": "bytes=0-2047"})
                        assert resp.status_code in (200, 206), f"{item['title_zh']} -> {resp.status_code}"
                        streamed += 1
            print(f"[verify:port {port}] {streamed} signed media streams OK (200/206)")
    finally:
        server.should_exit = True
        thread.join(timeout=10)
    shutil.rmtree(scratch, ignore_errors=True)
    print(f"[verify] scratch storage cleaned: {scratch} removed={not scratch.exists()}")


def _assert_catalog_over_http(client, label: str) -> None:
    login = client.post("/api/v1/auth/password/login", json={"account": "parent", "password": "Minna2026!"})
    assert login.status_code == 200, login.text
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
    home = client.get("/api/v1/catalog/home", headers=headers)
    assert home.status_code == 200, home.text
    sections = home.json()
    assert len(sections["video_library"]) >= 16, sections["video_library"]
    assert len(sections["audio_calm"]) >= 4, sections["audio_calm"]
    assert len(sections["toolbox"]) >= 4, sections["toolbox"]
    for item in sections["toolbox"]:
        assert item["has_printable"], item
    print(f"[verify:{label}] home shelf = {len(sections['video_library'])} videos / "
          f"{len(sections['audio_calm'])} audios / {len(sections['toolbox'])} tools")


def main() -> int:
    parser = argparse.ArgumentParser(description="Seed rich media catalog (Spec 14 T1.4)")
    parser.add_argument("--school-id", default=catalog.DEFAULT_SCHOOL_ID)
    parser.add_argument("--verify", action="store_true", help="seed + full HTTP streaming verification")
    args = parser.parse_args()

    if args.verify:
        _verify(args.school_id)
        return 0

    stats = seed_rich_media(args.school_id)
    items = catalog.list_published_items(args.school_id)
    print(
        "seed_rich_media: "
        + " ".join(f"{k}={v}" for k, v in stats.items())
        + f" | catalog total={len(items)}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
