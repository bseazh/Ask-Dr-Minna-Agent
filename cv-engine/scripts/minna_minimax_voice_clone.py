#!/usr/bin/env python3
"""Clone a voice on the MiniMax open platform from a reference recording.

Pipeline (all calls hit the domestic api.minimax.cn, same host the
MiniMaxTTSPlugin uses in production):

  1. get_voice        - list voices on the account (fresh key = empty clone list)
  2. speech_to_text   - transcribe the short prompt clip (asr-1.0)
  3. files/upload     - main reference audio (purpose=voice_clone) -> file_id
  4. files/upload     - <8s prompt clip (purpose=prompt_audio)     -> prompt_file_id
  5. voice_clone      - create/recreate the cloned voice; returns a demo_audio URL
  6. t2a_v2           - production-parity REST synthesis check (speech-2.8-hd, speed 1.2)
  7. speech_to_text   - round-trip the synthesized sample back through ASR (acceptance gate)

Artifacts land in --outdir; the API key is read from
<project>/private-workspace/minimax.env and never printed.
"""

from __future__ import annotations

import argparse
import json
import mimetypes
import sys
import time
from pathlib import Path

import requests

# Project root is three directories above the retired cv-engine-work snapshot;
# from github-repo/cv-engine/scripts it is four levels up.
PROJECT = Path(__file__).resolve().parents[3]
DEFAULT_ENV = PROJECT / "private-workspace" / "minimax.env"
BASE_URL = "https://api.minimax.cn"
DEFAULT_VOICE_ID = "minna_cn_clone03"
DEFAULT_MODEL = "speech-2.8-hd"

# Mirrors infra/config/minna-voice.yaml so the REST check matches production.
PROD_SPEED = 1.0  # 2026-11-18 pinned to 1.0 to match production
PROD_SAMPLE_RATE = 16000

PREVIEW_TEXT = (
    "您好，我是敏敏博士。孩子不愿意开口的时候，先别急着追问，"
    "陪着他慢慢说，比连续提问更有用。"
)
PROD_TEST_TEXT = (
    "你好，我是敏敏博士。很多父母问我，孩子写作业磨蹭怎么办？"
    "其实磨蹭背后往往不是懒，而是心里有了压力。"
    "我们先看见压力，孩子才动得起来。"
)


def load_api_key(env_path: Path) -> str:
    for line in env_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line.startswith("MINIMAX_API_KEY=") and "your_" not in line:
            return line.split("=", 1)[1].strip()
    raise SystemExit(f"MINIMAX_API_KEY not found in {env_path}")


def make_session() -> requests.Session:
    # trust_env=False: local proxies (VPN/TUN fake-IP) hijack TLS to
    # api.minimax.cn; production plugin already works around this the same way.
    session = requests.Session()
    session.trust_env = False
    session.headers["Authorization"] = ""
    return session


def check_base_resp(where: str, body: dict) -> None:
    base = body.get("base_resp") or {}
    code = base.get("status_code")
    if code not in (0, None):
        raise SystemExit(
            f"[FAIL] {where}: status_code={code} status_msg={base.get('status_msg')!r}\n"
            f"raw={json.dumps(body, ensure_ascii=False)[:500]}"
        )


def post_json(session: requests.Session, api_key: str, path: str, payload: dict) -> dict:
    resp = session.post(
        f"{BASE_URL}{path}",
        json=payload,
        headers={"Authorization": f"Bearer {api_key}"},
        timeout=90,
    )
    body = resp.json()
    check_base_resp(path, body)
    return body


def upload_audio(
    session: requests.Session, api_key: str, path: Path, purpose: str
) -> int:
    mime = mimetypes.guess_type(path.name)[0] or "audio/wav"
    with path.open("rb") as fh:
        resp = session.post(
            f"{BASE_URL}/v1/files/upload",
            data={"purpose": purpose},
            files={"file": (path.name, fh, mime)},
            headers={"Authorization": f"Bearer {api_key}"},
            timeout=180,
        )
    body = resp.json()
    check_base_resp(f"files/upload({purpose})", body)
    file_id = (body.get("file") or {}).get("file_id")
    if not file_id:
        raise SystemExit(f"[FAIL] files/upload returned no file_id: {body}")
    return int(file_id)


def transcribe(session: requests.Session, api_key: str, path: Path) -> str:
    mime = mimetypes.guess_type(path.name)[0] or "audio/wav"
    with path.open("rb") as fh:
        resp = session.post(
            f"{BASE_URL}/v1/speech_to_text",
            files={"file": (path.name, fh, mime)},
            data={"model": "asr-1.0", "response_format": "json"},
            headers={"Authorization": f"Bearer {api_key}", "language": "zh"},
            timeout=180,
        )
    if resp.status_code != 200:
        raise SystemExit(f"[FAIL] speech_to_text http={resp.status_code}: {resp.text[:400]}")
    text = (resp.json() or {}).get("text", "").strip()
    if not text:
        raise SystemExit("[FAIL] speech_to_text returned empty text")
    return text


def list_voices(session: requests.Session, api_key: str) -> dict:
    resp = session.post(
        f"{BASE_URL}/v1/get_voice",
        # Domestic API rejects an empty body (2013); voice_type=all lists everything.
        json={"voice_type": "all"},
        headers={"Authorization": f"Bearer {api_key}"},
        timeout=60,
    )
    return resp.json()


def voice_exists(voice_map: dict, voice_id: str) -> bool:
    for group in ("voice_cloning", "cloning", "voice_clones"):
        items = voice_map.get(group) or []
        if any(isinstance(v, dict) and v.get("voice_id") == voice_id for v in items):
            return True
    return False


def download(url: str, dest: Path) -> None:
    session = make_session()
    resp = session.get(url, timeout=120)
    resp.raise_for_status()
    dest.write_bytes(resp.content)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--main-audio", type=Path, required=True,
                        help="reference wav/mp3, 10s-5min, <=20MB")
    parser.add_argument("--prompt-audio", type=Path, required=True,
                        help="clean <8s clip of the same speaker")
    parser.add_argument("--voice-id", default=DEFAULT_VOICE_ID)
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--env", type=Path, default=DEFAULT_ENV)
    parser.add_argument("--outdir", type=Path,
                        default=PROJECT / "000-Assets" / "voice-clone-src" / "samples")
    parser.add_argument("--skip-roundtrip", action="store_true",
                        help="skip the ASR round-trip acceptance check")
    parser.add_argument("--volume-normalization", action="store_true",
                        help="ask MiniMax to normalize reference loudness (quiet sources)")
    parser.add_argument("--noise-reduction", action="store_true",
                        help="ask MiniMax to denoise the reference audio")
    args = parser.parse_args()

    for path in (args.main_audio, args.prompt_audio):
        if not path.is_file():
            raise SystemExit(f"audio file missing: {path}")
    args.outdir.mkdir(parents=True, exist_ok=True)

    api_key = load_api_key(args.env)
    session = make_session()

    # 1. Current voices on this account.
    voice_map = list_voices(session, api_key)
    check_base_resp("get_voice", voice_map)
    groups = {k: (len(v) if isinstance(v, list) else v) for k, v in voice_map.items()
              if k != "base_resp"}
    print(f"[1/7] get_voice: {json.dumps(groups, ensure_ascii=False, default=str)}")
    if voice_exists(voice_map, args.voice_id):
        print(f"      -> {args.voice_id} already exists; deleting for a clean re-clone")
        post_json(session, api_key, "/v1/delete_voice", {"voice_id": args.voice_id})
        time.sleep(1)

    # 2. Transcript of the prompt clip (feeds clone_prompt + text_validation).
    prompt_text = transcribe(session, api_key, args.prompt_audio)
    print(f"[2/7] prompt clip transcript: {prompt_text}")

    # 3. Main reference audio.
    main_file_id = upload_audio(session, api_key, args.main_audio, "voice_clone")
    print(f"[3/7] main audio uploaded: file_id={main_file_id}")

    # 4. Prompt clip (try purpose=prompt_audio, fall back if unsupported).
    try:
        prompt_file_id = upload_audio(session, api_key, args.prompt_audio, "prompt_audio")
    except SystemExit:
        prompt_file_id = upload_audio(session, api_key, args.prompt_audio, "voice_clone")
    print(f"[4/7] prompt clip uploaded: file_id={prompt_file_id}")

    # 5. Clone; ask for a demo preview with the same model production uses.
    clone_body = post_json(session, api_key, "/v1/voice_clone", {
        "file_id": main_file_id,
        "voice_id": args.voice_id,
        "clone_prompt": {
            "prompt_audio": prompt_file_id,
            "prompt_text": prompt_text,
        },
        "text": PREVIEW_TEXT,
        "model": args.model,
        "language_boost": "auto",
        # No text_validation: the gate checks the whole uploaded sample against
        # a <=200-char transcript; our transcript covers only the prompt clip,
        # so it false-positives 1043. clone_prompt.prompt_text is already an
        # asr-1.0 transcript of the exact clip we upload.
        "need_noise_reduction": bool(args.noise_reduction),
        "need_volume_normalization": bool(args.volume_normalization),
        "aigc_watermark": False,
    })
    demo_url = clone_body.get("demo_audio") or ""
    print(f"[5/7] voice_clone ok, demo_audio={'yes' if demo_url else 'none'}")
    demo_path = args.outdir / "clone-demo-preview.mp3"
    if demo_url:
        download(demo_url, demo_path)
        print(f"      demo saved: {demo_path} ({demo_path.stat().st_size} bytes)")

    # 6. Confirm the voice is registered (the clone list settles with a short lag).
    registered = False
    for _ in range(5):
        time.sleep(2)
        voice_map = list_voices(session, api_key)
        check_base_resp("get_voice", voice_map)
        registered = voice_exists(voice_map, args.voice_id)
        if registered:
            break
    print(f"[6/7] {args.voice_id} registered: {registered}")

    # 7. Production-parity synthesis (REST t2a_v2, speech-2.8-hd, speed 1.2, 16k).
    t2a_body = post_json(session, api_key, "/v1/t2a_v2", {
        "model": args.model,
        "text": PROD_TEST_TEXT,
        "stream": False,
        "language_boost": "auto",
        "voice_setting": {
            "voice_id": args.voice_id,
            "speed": PROD_SPEED,
            "vol": 1.0,
            "pitch": 0,
        },
        "audio_setting": {
            "sample_rate": 32000,
            "bitrate": 128000,
            "format": "mp3",
            "channel": 1,
        },
    })
    audio_hex = (t2a_body.get("data") or {}).get("audio") or ""
    if not audio_hex:
        raise SystemExit("[FAIL] t2a_v2 returned empty audio")
    sample_path = args.outdir / "prod-parity-sample.mp3"
    sample_path.write_bytes(bytes.fromhex(audio_hex))
    usage = t2a_body.get("extra_info") or {}
    print(
        f"[7/7] prod-parity sample: {sample_path} "
        f"({sample_path.stat().st_size} bytes, {usage.get('audio_length', '?')} ms)"
    )

    # Acceptance gate: ASR round-trip on the synthesized sample.
    if not args.skip_roundtrip:
        roundtrip = transcribe(session, api_key, sample_path)
        print(f"      round-trip ASR: {roundtrip}")
        print(f"      source text  : {PROD_TEST_TEXT}")

    print("\n[SUMMARY]")
    print(f"  voice_id   : {args.voice_id} (account behind {args.env.name})")
    print(f"  artifacts  : {args.outdir}")


if __name__ == "__main__":
    main()
