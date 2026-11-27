#!/usr/bin/env python3
"""A/B synthesis of the cloned MiniMax voice at several speech rates.

Synthesizes the same acceptance text with the production voice/model at each
speed in --speeds (REST t2a_v2, auto emotion = no emotion field, matching the
bidi production default). Artifacts land in
000-Assets/voice-clone-src/samples/speed-compare/.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import requests

# Project root is three directories above the retired cv-engine-work snapshot;
# from github-repo/cv-engine/scripts it is four levels up.
PROJECT = Path(__file__).resolve().parents[3]
DEFAULT_ENV = PROJECT / "private-workspace" / "minimax.env"
BASE_URL = "https://api.minimax.cn"

DEFAULT_TEXT = (
    "你好，我是敏敏博士。很多父母问我，孩子写作业磨蹭怎么办？"
    "其实磨蹭背后往往不是懒，而是心里有了压力。"
    "我们先看见压力，孩子才动得起来。"
)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--voice-id", default="minna_cn_clone02")
    parser.add_argument("--model", default="speech-2.8-hd")
    parser.add_argument("--text", default=DEFAULT_TEXT)
    parser.add_argument("--speeds", default="1.0,1.1,1.2",
                        help="comma-separated speech_rate values")
    parser.add_argument("--language-boost", default="auto",
                        help="MiniMax language_boost tag, e.g. Chinese / 'Chinese,Yue' / English / auto")
    parser.add_argument("--env", type=Path, default=DEFAULT_ENV)
    parser.add_argument("--outdir", type=Path,
                        default=PROJECT / "000-Assets" / "voice-clone-src"
                        / "samples" / "speed-compare")
    args = parser.parse_args()

    api_key = ""
    for line in args.env.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line.startswith("MINIMAX_API_KEY=") and "your_" not in line:
            api_key = line.split("=", 1)[1].strip()
    if not api_key:
        raise SystemExit(f"MINIMAX_API_KEY not found in {args.env}")
    args.outdir.mkdir(parents=True, exist_ok=True)

    # trust_env=False: local proxies hijack TLS to api.minimax.cn.
    session = requests.Session()
    session.trust_env = False

    for speed in (s.strip() for s in args.speeds.split(",")):
        resp = session.post(
            f"{BASE_URL}/v1/t2a_v2",
            json={
                "model": args.model,
                "text": args.text,
                "stream": False,
                "language_boost": args.language_boost,
                "voice_setting": {
                    "voice_id": args.voice_id,
                    "speed": float(speed),
                    "vol": 1.0,
                    "pitch": 0,
                },
                "audio_setting": {
                    "sample_rate": 32000,
                    "bitrate": 128000,
                    "format": "mp3",
                    "channel": 1,
                },
            },
            headers={"Authorization": f"Bearer {api_key}"},
            timeout=90,
        )
        body = resp.json()
        base = body.get("base_resp") or {}
        if base.get("status_code") not in (0, None):
            raise SystemExit(
                f"[FAIL] speed={speed}: {base.get('status_code')} "
                f"{base.get('status_msg')}"
            )
        audio_hex = (body.get("data") or {}).get("audio") or ""
        if not audio_hex:
            raise SystemExit(f"[FAIL] speed={speed}: empty audio")
        out = args.outdir / f"speed-{speed}.mp3"
        out.write_bytes(bytes.fromhex(audio_hex))
        usage = body.get("extra_info") or {}
        print(
            f"speed={speed}: {out} ({out.stat().st_size} bytes, "
            f"{usage.get('audio_length', '?')} ms)"
        )

    print(f"\ntext: {args.text}")


if __name__ == "__main__":
    main()
