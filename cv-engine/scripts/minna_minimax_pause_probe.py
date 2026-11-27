#!/usr/bin/env python3
"""Probe which pause markers MiniMax speech-2.8-hd actually honors.

Synthesizes the same sentence pair with different pause conventions between
the two sentences, then measures the silence gap around the boundary with
ffmpeg silencedetect. Prints a comparison table so we know what works and
how much pause each marker buys.

Usage: python3 minna_minimax_pause_probe.py [--env PATH] [--voice-id ID]
"""

from __future__ import annotations

import argparse
import json
import subprocess
import tempfile
from pathlib import Path

import requests

# Project root is three directories above the retired cv-engine-work snapshot;
# from github-repo/cv-engine/scripts it is four levels up.
PROJECT = Path(__file__).resolve().parents[3]
BASE_URL = "https://api.minimax.cn"
DEFAULT_OUT = PROJECT / "000-Assets" / "voice-clone-src" / "samples" / "pause-probe"

SENT_A = "你好，我是敏敏博士。"
SENT_B = "孩子写作业磨蹭，先别急着催，我们先看看他心里压着什么。"

# Cantonese defaults for --cantonese mode.
SENT_A_YUE = "你好，我係敏敏博士。"
SENT_B_YUE = "小朋友做功課拖拖拉拉，唔使急住催，我哋先睇下佢心入面壓緊啲乜。"

# (label, joiner between SENT_A and SENT_B) — joiner is the variable under test.
VARIANTS = [
    ("baseline 句号", "。"),
    ("省略号 ……", "……"),
    ("break标签 <break time=800ms>", '<break time="800ms"/>'),
    ("换行符 \\n", "\n"),
    ("呼吸标签 (breath)", " (breath) "),
    ("逗号+逗号 ，，", "，，"),
]


def measure_silences(mp3: Path) -> tuple[float, list[tuple[float, float]]]:
    """Return (total duration, list of [start,end] silence intervals)."""
    dur = float(subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=nw=1:nk=1", str(mp3)],
        capture_output=True, text=True, check=True).stdout.strip())
    proc = subprocess.run(
        ["ffmpeg", "-hide_banner", "-i", str(mp3),
         "-af", "silencedetect=noise=-38dB:d=0.25", "-f", "null", "-"],
        capture_output=True, text=True)
    silences: list[tuple[float, float]] = []
    start = None
    for line in proc.stderr.splitlines():
        if "silence_start:" in line:
            start = float(line.split("silence_start:")[1].strip().split()[0])
        elif "silence_end:" in line and start is not None:
            end = float(line.split("silence_end:")[1].split("|")[0].strip())
            silences.append((start, end))
            start = None
    return dur, silences


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--voice-id", default="minna_cn_clone03")
    parser.add_argument("--model", default="speech-2.8-hd")
    parser.add_argument("--env", type=Path,
                        default=PROJECT / "private-workspace" / "minimax-yue.env")
    parser.add_argument("--outdir", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--cantonese", action="store_true",
                        help="use the built-in Cantonese sentences + Chinese,Yue boost")
    parser.add_argument("--language-boost", default=None,
                        help="override language_boost (default auto; cantonese mode pins Chinese,Yue)")
    args = parser.parse_args()

    sent_a, sent_b = SENT_A, SENT_B
    boost = args.language_boost or "auto"
    if args.cantonese:
        sent_a, sent_b = SENT_A_YUE, SENT_B_YUE
        boost = args.language_boost or "Chinese,Yue"

    api_key = ""
    for line in args.env.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line.startswith("MINIMAX_API_KEY=") and "your_" not in line:
            api_key = line.split("=", 1)[1].strip()
    if not api_key:
        raise SystemExit(f"MINIMAX_API_KEY not found in {args.env}")
    args.outdir.mkdir(parents=True, exist_ok=True)

    session = requests.Session()
    session.trust_env = False  # local proxies hijack TLS to api.minimax.cn

    print(f"voice={args.voice_id} model={args.model} speed=1.0 auto-emotion\n")
    header = f"{'标记':<28}{'总时长':>8}  句间停顿位置与长度"
    print(header)
    print("-" * len(header.expandtabs()))
    for label, joiner in VARIANTS:
        text = sent_a + joiner + sent_b
        resp = session.post(
            f"{BASE_URL}/v1/t2a_v2",
            json={
                "model": args.model,
                "text": text,
                "stream": False,
                "language_boost": boost,
                "voice_setting": {"voice_id": args.voice_id, "speed": 1.0,
                                  "vol": 1.0, "pitch": 0},
                "audio_setting": {"sample_rate": 32000, "bitrate": 128000,
                                  "format": "mp3", "channel": 1},
            },
            headers={"Authorization": f"Bearer {api_key}"}, timeout=90)
        body = resp.json()
        base = body.get("base_resp") or {}
        if base.get("status_code") not in (0, None):
            print(f"{label:<28} FAIL {base.get('status_code')} {base.get('status_msg')}")
            continue
        audio_hex = (body.get("data") or {}).get("audio") or ""
        if not audio_hex:
            print(f"{label:<28} FAIL empty audio")
            continue
        mp3 = args.outdir / f"pause-{label.split(' ')[0]}.mp3"
        mp3.write_bytes(bytes.fromhex(audio_hex))
        dur, silences = measure_silences(mp3)
        # silences overlapping the boundary region (after ~1.2s greeting tail)
        gaps = [f"{s:.2f}-{e:.2f}s ({(e - s) * 1000:.0f}ms)" for s, e in silences]
        gap_str = "; ".join(gaps) if gaps else "无 ≥250ms 静音"
        print(f"{label:<28}{dur:>7.2f}s  {gap_str}")

    print(f"\n样音目录: {args.outdir}")


if __name__ == "__main__":
    main()
