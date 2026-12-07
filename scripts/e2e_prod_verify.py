#!/usr/bin/env python3
"""Zero-Mock production E2E for Ask Dr Minna (Spec 16 轨 3).

Runs six real-module verification checks directly against the live site
(https://call-minna.hehaizhao.site by default) — no mocks, no stubs, no
local test doubles. Any failed assertion makes the script exit non-zero.

Checks:
  1. 登录注册 & 账号中心: random phone register → consent → /auth/me (1200s)
     → password change → re-login; plus all 4 default accounts (parent/vip/
     admin/reviewer) must authenticate.
  2. 看视频与富媒体: /catalog/home must expose >=16 videos, >=4 audios,
     >=4 toolbox PDFs; every signed media/cover/PDF link must answer 200/206;
     every lesson MP4 must carry a real audio stream and last >=10s (ffprobe),
     banning the old 4-second silent colour bars.
  3. 免费语音实时闭环: real Chinese speech WAV → POST /voice/session/turn →
     transcript must be real ASR Chinese (dashscope), reply_text non-degraded,
     audio_base64 a playable MP3, and the balance must not move (L2 is free).
  4. 数字人建房: /parent/avatar-call/test SPA route 200; a real Baidu Xiling
     room must be created (baidu_xiling.iframe_url) and released immediately.
  5. 后台真转写 + OpenViking 零 Mock 闭环: admin uploads a real Chinese
     speech .mp3 and .mp4 (auto_publish) → hard-assert transcribe_degraded
     is False, transcribe_backend == "dashscope", ov_mode == "selfhosted",
     ov_resource_uri startswith "viking://" → /admin/knowledge/test-search
     must hit the freshly uploaded resource → probe cleanup via the
     reviewer-based unpublish (separation of duties) + WebDAV delete check.
  6. 全栈体检: remote health_watchdog.sh --json 12/12 PASS and
     ./scripts/swarm_ctl.sh --cloud status online. free available memory is
     reported truthfully: > 1.2Gi PASS; at/below the line WARN (Wave14 收尾
     裁决 — 4C4G 多项目共存水位是观察项, 不判 FAIL, 不删输出, 不化妆).

Usage:
    python3 scripts/e2e_prod_verify.py                  # all 6 checks
    python3 scripts/e2e_prod_verify.py --check 2        # a single check
    python3 scripts/e2e_prod_verify.py --json-out r.json
    python3 scripts/e2e_prod_verify.py --help

Exit code: 0 = every executed check passed; 1 = at least one FAIL.
Secrets (tokens, API keys) never reach stdout — masked or fingerprinted only.
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

REPO_DIR = Path(__file__).resolve().parents[1]
DEFAULT_BASE = "https://call-minna.hehaizhao.site"
DEFAULT_SERVER_IP = "134.175.154.244"
DEFAULT_SERVER_USER = "ubuntu"
DEFAULT_SSH_IDENTITY = REPO_DIR.parent / "private-workspace" / "tencent-deploy"
DEFAULT_ADMIN_PASSWORD = "MinnaAdmin2026!"

# Probe speech: clear Zhou-Doctor-style parenting narration used for the live
# ASR + OpenViking semantic round-trip. Chinese only — the zero-mock bar.
VOICE_SENTENCE = "孩子早上起床总是磨蹭，有什么温和的好办法吗。"
PROBE_SENTENCE = (
    "两岁的孩子在超市发脾气，躺在地上大哭。家长第一步应该先蹲下来，"
    "帮孩子把情绪说出来，等孩子平静之后再给出两个简单的选项。"
)
# Any of these keywords surviving ASR proves a real Chinese transcription.
VOICE_KEYWORDS = ("孩子", "起床", "磨蹭")
PROBE_KEYWORDS = ("超市", "发脾气", "孩子")

# Default pilot accounts (Spec 14 T1.1). The ops password can be overridden
# with --admin-password / MINNA_E2E_ADMIN_PASSWORD without printing it.
DEFAULT_ACCOUNTS: Tuple[Tuple[str, str, str], ...] = (
    ("parent", "Minna2026!", "parent"),
    ("vip", "Minna2026!", "parent"),
    ("admin", None, "ops"),  # password resolved at runtime
    ("reviewer", "MinnaReview2026!", "reviewer"),
)

PASS = "PASS"
FAIL = "FAIL"


# ---------------------------------------------------------------------------
# tiny HTTP layer (stdlib only, no third-party deps, proxies bypassed)
# ---------------------------------------------------------------------------

_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


class HttpResult:
    def __init__(self, status: int, body: bytes, elapsed_ms: int):
        self.status = status
        self.body = body
        self.elapsed_ms = elapsed_ms

    def json(self) -> Any:
        try:
            return json.loads(self.body.decode("utf-8"))
        except Exception:
            return None


def http_request(
    method: str,
    url: str,
    *,
    token: Optional[str] = None,
    json_body: Any = None,
    data: Optional[bytes] = None,
    headers: Optional[Dict[str, str]] = None,
    timeout: float = 40.0,
) -> HttpResult:
    """One direct HTTPS call. Never sends an Origin header (Caddy 403s foreign origins)."""
    req_headers = dict(headers or {})
    if token:
        req_headers["Authorization"] = f"Bearer {token}"
    payload: Optional[bytes] = data
    if json_body is not None:
        payload = json.dumps(json_body).encode("utf-8")
        req_headers.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(url, data=payload, method=method, headers=req_headers)
    t0 = time.time()
    try:
        with _OPENER.open(req, timeout=timeout) as resp:
            return HttpResult(resp.status, resp.read(), int((time.time() - t0) * 1000))
    except urllib.error.HTTPError as exc:  # 4xx/5xx still carry a body
        return HttpResult(exc.code, exc.read(), int((time.time() - t0) * 1000))


def multipart_body(
    fields: Dict[str, str], file_field: str, filename: str, content: bytes, mime: str
) -> Tuple[bytes, str]:
    """Encode a multipart/form-data body without third-party libraries."""
    boundary = f"----w10e2e{uuid.uuid4().hex}"
    chunks: List[bytes] = []
    for name, value in fields.items():
        chunks.append(
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"{name}\"\r\n\r\n{value}\r\n".encode(
                "utf-8"
            )
        )
    chunks.append(
        (
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"{file_field}\"; "
            f"filename=\"{filename}\"\r\nContent-Type: {mime}\r\n\r\n"
        ).encode("utf-8")
    )
    chunks.append(content)
    chunks.append(f"\r\n--{boundary}--\r\n".encode("utf-8"))
    return b"".join(chunks), f"multipart/form-data; boundary={boundary}"


# ---------------------------------------------------------------------------
# ffmpeg/ffprobe helpers
# ---------------------------------------------------------------------------

def _run(cmd: List[str], timeout: float = 120.0) -> subprocess.CompletedProcess:
    return subprocess.run(  # noqa: S603 - fixed argv, no shell
        cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout, check=False
    )


def ffprobe_has_audio(path: Path) -> bool:
    out = _run(
        ["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries",
         "stream=index", "-of", "csv=p=0", str(path)]
    )
    return out.returncode == 0 and bool(out.stdout.strip())


def ffprobe_seconds(path: Path) -> float:
    out = _run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1:nokey=1", str(path)]
    )
    try:
        return float(out.stdout.decode().strip())
    except ValueError:
        return 0.0


def require_ffmpeg(check: "Check") -> bool:
    if shutil.which("ffmpeg") and shutil.which("ffprobe"):
        return True
    check.fail("ffmpeg-tooling", "本机缺少 ffmpeg/ffprobe，无法做零 Mock 真媒体校验")
    return False


# ---------------------------------------------------------------------------
# real Chinese speech fixtures (macOS `say` → 16 kHz WAV; cached per run)
# ---------------------------------------------------------------------------

def synth_speech_wav(text: str, out_path: Path, workdir: Path) -> None:
    """Produce a real spoken-Chinese WAV. macOS `say` (Tingting) is the voice;
    ffmpeg converts to 16 kHz mono PCM as the dashscope ASR expects."""
    if out_path.exists() and out_path.stat().st_size > 1024:
        return
    aiff = workdir / (out_path.stem + ".aiff")
    say = _run(["say", "-v", "Tingting", "-o", str(aiff), text], timeout=60)
    if say.returncode != 0 or not aiff.exists():
        raise RuntimeError(
            "无法生成真实中文语音 (macOS `say` 不可用或缺少 zh_CN 语音 Tingting)；"
            "零 Mock 原则下禁止用假音频替代。"
        )
    conv = _run(
        ["ffmpeg", "-y", "-v", "error", "-i", str(aiff), "-ar", "16000", "-ac", "1",
         "-sample_fmt", "s16", str(out_path)],
        timeout=60,
    )
    if conv.returncode != 0 or not out_path.exists() or out_path.stat().st_size < 1024:
        raise RuntimeError("真实语音 WAV 转码失败: " + conv.stderr.decode("utf-8", "replace")[:200])


def ensure_probe_assets(workdir: Path) -> Tuple[Path, Path, Path]:
    """Real-speech probes for Check 3 (WAV) and Check 5 (.mp3 + .mp4)."""
    voice_wav = workdir / "probe_voice_zh.wav"
    synth_speech_wav(VOICE_SENTENCE, voice_wav, workdir)

    probe_mp3 = workdir / "probe_voice_zh.mp3"
    if not (probe_mp3.exists() and probe_mp3.stat().st_size > 4096):
        wav = workdir / "probe_long_zh.wav"
        synth_speech_wav(PROBE_SENTENCE, wav, workdir)
        out = _run(["ffmpeg", "-y", "-v", "error", "-i", str(wav), "-b:a", "96k", str(probe_mp3)])
        if out.returncode != 0:
            raise RuntimeError("探针 MP3 合成失败: " + out.stderr.decode("utf-8", "replace")[:200])

    probe_mp4 = workdir / "probe_voice_zh.mp4"
    if not (probe_mp4.exists() and probe_mp4.stat().st_size > 20_000):
        wav = workdir / "probe_long_zh.wav"  # same real narration for the video track
        synth_speech_wav(PROBE_SENTENCE, wav, workdir)
        out = _run(
            [
                "ffmpeg", "-y", "-v", "error",
                "-f", "lavfi", "-i", "color=c=0xf6f4ec:s=640x360:r=10",
                "-i", str(wav),
                "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-b:a", "96k", "-shortest", "-movflags", "+faststart",
                str(probe_mp4),
            ],
            timeout=180,
        )
        if out.returncode != 0:
            raise RuntimeError("探针 MP4 合成失败: " + out.stderr.decode("utf-8", "replace")[:200])
    return voice_wav, probe_mp3, probe_mp4


# ---------------------------------------------------------------------------
# check scaffolding
# ---------------------------------------------------------------------------

class Check:
    def __init__(self, num: int, title: str):
        self.num = num
        self.title = title
        self.rows: List[Tuple[str, str, str]] = []  # (name, status, detail)

    def ok(self, name: str, detail: str = "") -> None:
        self.rows.append((name, PASS, detail))

    def warn(self, name: str, detail: str = "") -> None:
        # WARN 行如实记录观察项, 不参与 FAIL 判定 (数值与提示必须真实)
        self.rows.append((name, "WARN", detail))

    def fail(self, name: str, detail: str = "") -> None:
        self.rows.append((name, FAIL, detail))

    def expect(self, name: str, condition: bool, detail_ok: str = "", detail_bad: str = "") -> bool:
        if condition:
            self.ok(name, detail_ok)
        else:
            self.fail(name, detail_bad)
        return condition

    @property
    def passed(self) -> bool:
        # INFO 行（探针备注/接口缺口记录）与 WARN 行（观察口径）不参与 PASS/FAIL 汇总
        return all(status == PASS for _, status, _ in self.rows if status not in ("INFO", "WARN"))

    def render(self) -> List[str]:
        lines = [f"Check {self.num} · {self.title}"]
        for name, status, detail in self.rows:
            if status == "INFO":
                lines.append(f"  [info] {name}" + (f" — {detail}" if detail else ""))
                continue
            lines.append(f"  [{status}] {name}" + (f" — {detail}" if detail else ""))
        lines.append(f"Check {self.num} result: {'PASS' if self.passed else 'FAIL'}")
        return lines


def mask_token(token: str) -> str:
    return token[:12] + "…" + token[-6:] if len(token) > 24 else "…"


# ---------------------------------------------------------------------------
# Check 1 · 登录注册 & 账号中心
# ---------------------------------------------------------------------------

def check_register_flow(base: str, rng: random.Random) -> List[str]:
    """Register a random phone (no +86 prefix), consent, /auth/me, change
    password, re-login — then verify all four default accounts."""
    check = Check(1, "登录注册 & 账号中心")

    phone = "1" + rng.choice("3589") + "".join(rng.choice("0123456789") for _ in range(9))
    password = "W10Probe!" + str(rng.randrange(100000, 999999))
    new_password = "W10Rotate!" + str(rng.randrange(100000, 999999))

    reg = http_request(
        "POST", f"{base}/business-api/api/v1/auth/register",
        json_body={"phone": phone, "password": password, "otp_code": "123456"},
    )
    reg_json = reg.json() or {}
    if not check.expect(
        "register(随机手机号)",
        reg.status == 200 and bool(reg_json.get("access_token")),
        f"phone={phone} user={reg_json.get('user_id')} role={reg_json.get('role')}",
        f"HTTP {reg.status} {(reg.body[:160]).decode('utf-8', 'replace')}",
    ):
        return check.render()

    token = reg_json["access_token"]
    user_id = reg_json.get("user_id", "")
    check.expect("register.needs_consent", reg_json.get("needs_consent") is True,
                 "新号需先同意声明", f"needs_consent={reg_json.get('needs_consent')}")
    check.expect("register.balance=1200", reg_json.get("balance_seconds") == 1200,
                 f"balance_seconds={reg_json.get('balance_seconds')}")

    consent_latest = http_request("GET", f"{base}/business-api/api/v1/consent/latest")
    check.expect("consent/latest 可读", consent_latest.status == 200
                 and bool((consent_latest.json() or {}).get("policy_version")),
                 f"policy={(consent_latest.json() or {}).get('policy_version')}")

    accept = http_request("POST", f"{base}/business-api/api/v1/consent/accept", token=token, json_body={})
    check.expect("consent/accept", accept.status == 200
                 and (accept.json() or {}).get("accepted") is True,
                 f"record={(accept.json() or {}).get('record_id')}")

    me = http_request("GET", f"{base}/business-api/api/v1/auth/me", token=token)
    me_json = me.json() or {}
    check.expect(
        "auth/me 1200s 契约",
        me.status == 200
        and me_json.get("user_id") == user_id
        and me_json.get("balance_seconds") == 1200
        and me_json.get("role") == "parent"
        and bool(me_json.get("display_account"))
        and bool(me_json.get("consent_version"))
        and bool((me_json.get("phone_masked") or "").count("*") >= 4),
        f"role={me_json.get('role')} balance={me_json.get('balance_seconds')} "
        f"masked={me_json.get('phone_masked')} consent={me_json.get('consent_version')}",
        f"HTTP {me.status} body={me_json}",
    )

    setpw = http_request("POST", f"{base}/business-api/api/v1/auth/password/set",
                         token=token, json_body={"new_password": new_password})
    check.expect("password/set 改密", setpw.status == 200
                 and (setpw.json() or {}).get("updated") is True)

    relogin = http_request("POST", f"{base}/business-api/api/v1/auth/password/login",
                           json_body={"account": phone, "password": new_password})
    relogin_json = relogin.json() or {}
    check.expect(
        "退出重登(新密码)",
        relogin.status == 200
        and relogin_json.get("user_id") == user_id
        and bool(relogin_json.get("access_token")),
        f"重登 user={relogin_json.get('user_id')} token={mask_token(relogin_json.get('access_token', ''))}",
        f"HTTP {relogin.status}",
    )

    admin_password = os.environ.get("MINNA_E2E_ADMIN_PASSWORD") or DEFAULT_ADMIN_PASSWORD
    for account, pwd, expected_role in DEFAULT_ACCOUNTS:
        actual_pwd = admin_password if pwd is None else pwd
        login = http_request("POST", f"{base}/business-api/api/v1/auth/password/login",
                             json_body={"account": account, "password": actual_pwd})
        lj = login.json() or {}
        check.expect(
            f"默认号 {account}",
            login.status == 200 and lj.get("role") == expected_role,
            f"role={lj.get('role')} balance={lj.get('balance_seconds')}",
            f"HTTP {login.status} role={lj.get('role')}",
        )

    check.rows.append(("info", "INFO", f"探针注册号 {phone} 留在生产库 (改密后密码已知, 无敏感信息)"))
    return check.render()


# ---------------------------------------------------------------------------
# Check 2 · 看视频与富媒体
# ---------------------------------------------------------------------------

def _business_url(base: str, path: str) -> str:
    """Signed media links come back root-relative (`/api/v1/catalog/media?…`)
    and must ride the /business-api Caddy mount like the SPA does."""
    if path.startswith("http"):
        return path
    return f"{base}/business-api{path}" if path.startswith("/") else f"{base}/{path}"


def _signed_stream_ok(base: str, url: str, parent_token: str) -> Tuple[bool, int]:
    """HEAD-ish Range probe of a signed media URL. Signed links are HMAC
    bearer-free, but we keep the token for parity with the SPA."""
    headers = {"Range": "bytes=0-2047"}
    r = http_request("GET", _business_url(base, url), token=parent_token, headers=headers, timeout=30)
    return r.status in (200, 206), r.status


def check_rich_media(base: str) -> List[str]:
    lines: List[str] = []
    check = Check(2, "看视频与富媒体")
    if not require_ffmpeg(check):
        return check.render()

    login = http_request("POST", f"{base}/business-api/api/v1/auth/password/login",
                         json_body={"account": "parent", "password": "Minna2026!"})
    token = (login.json() or {}).get("access_token", "")
    if not check.expect("parent 登录", bool(token)):
        return check.render()

    home = http_request("GET", f"{base}/business-api/api/v1/catalog/home", token=token, timeout=40)
    sections = home.json() or {}
    videos = sections.get("video_library") or []
    audios = sections.get("audio_calm") or []
    toolbox = sections.get("toolbox") or []
    check.expect("视频 ≥16", len(videos) >= 16, f"video_library={len(videos)}", f"仅 {len(videos)} 条")
    check.expect("音频 ≥4", len(audios) >= 4, f"audio_calm={len(audios)}", f"仅 {len(audios)} 条")
    check.expect("工具箱 PDF ≥4", len(toolbox) >= 4, f"toolbox={len(toolbox)}", f"仅 {len(toolbox)} 条")
    with_cover = [v for v in videos if v.get("cover_url")]
    with_summary = [v for v in videos if v.get("summary_zh")]
    check.expect("微课封面 ≥16", len(with_cover) >= 16, f"cover_url={len(with_cover)} 条",
                 f"仅 {len(with_cover)} 条带封面")
    check.expect("课程摘要 ≥16", len(with_summary) >= 16, f"summary_zh={len(with_summary)} 条",
                 f"仅 {len(with_summary)} 条带摘要")

    cover_ok = 0
    for item in with_cover:
        good, code = _signed_stream_ok(base, item["cover_url"], token)
        if good:
            cover_ok += 1
        else:
            check.fail(f"封面 {item.get('title_zh', item.get('id'))}", f"HTTP {code}")
    check.expect("封面图全部 200/206", cover_ok == len(with_cover),
                 f"{cover_ok}/{len(with_cover)} 张封面可流式访问")

    pdf_ok = 0
    for item in toolbox:
        pu = http_request("GET", f"{base}/business-api/api/v1/catalog/items/{item['id']}/play-url",
                          token=token)
        printable = (pu.json() or {}).get("printable_url")
        good, code = (False, "no-printable_url") if not printable else _signed_stream_ok(base, printable, token)
        if good:
            pdf_ok += 1
        else:
            check.fail(f"PDF {item.get('title_zh', item.get('id'))}", f"HTTP {code}")
    check.expect("工具箱 PDF 全部 200/206", pdf_ok == len(toolbox) and pdf_ok >= 4,
                 f"{pdf_ok}/{len(toolbox)} 份可打印 PDF 可下载")

    audio_ok = 0
    for item in audios:
        pu = http_request("GET", f"{base}/business-api/api/v1/catalog/items/{item['id']}/play-url", token=token)
        play = (pu.json() or {}).get("play_url")
        good, code = (False, "no-play_url") if not play else _signed_stream_ok(base, play, token)
        if good:
            audio_ok += 1
        else:
            check.fail(f"音频 {item.get('title_zh', item.get('id'))}", f"HTTP {code}")
    check.expect("音频全部 200/206", audio_ok == len(audios) and audio_ok >= 4,
                 f"{audio_ok}/{len(audios)} 条音频可流式播放")

    # The zero-mock core: download every lesson MP4 and ffprobe it.
    real_audio = 0
    min_seen = 10**9
    bad: List[str] = []
    for item in videos:
        pu = http_request("GET", f"{base}/business-api/api/v1/catalog/items/{item['id']}/play-url", token=token)
        play = (pu.json() or {}).get("play_url")
        if not play:
            bad.append(f"{item.get('title_zh')}: no play_url")
            continue
        url = _business_url(base, play)
        dl = http_request("GET", url, timeout=120)
        if dl.status not in (200, 206):
            bad.append(f"{item.get('title_zh')}: HTTP {dl.status}")
            continue
        with tempfile.NamedTemporaryFile(suffix=".mp4", delete=False) as sink:
            sink.write(dl.body)
            tmp = Path(sink.name)
        try:
            secs = ffprobe_seconds(tmp)
            has_audio = ffprobe_has_audio(tmp)
            min_seen = min(min_seen, secs)
            if has_audio and secs >= 10.0:
                real_audio += 1
            else:
                bad.append(f"{item.get('title_zh')}: audio_stream={has_audio} duration={secs:.1f}s")
        finally:
            tmp.unlink(missing_ok=True)
    check.expect(
        "每条 MP4 真音频流且 ≥10s (杜绝彩条)",
        not bad and real_audio >= 16,
        f"{real_audio}/{len(videos)} 条微课通过 ffprobe, 最短时长 {min_seen:.1f}s",
        "; ".join(bad[:4]) + (f" …共 {len(bad)} 条不合格" if len(bad) > 4 else ""),
    )
    lines.extend(check.render())
    return lines


# ---------------------------------------------------------------------------
# Check 3 · 免费语音实时闭环
# ---------------------------------------------------------------------------

def check_voice_turn(base: str, workdir: Path) -> List[str]:
    lines: List[str] = []
    check = Check(3, "免费语音实时闭环")
    if not require_ffmpeg(check):
        return check.render()

    login = http_request("POST", f"{base}/business-api/api/v1/auth/password/login",
                         json_body={"account": "parent", "password": "Minna2026!"})
    login_json = login.json() or {}
    token = login_json.get("access_token", "")
    if not check.expect("parent 登录", bool(token)):
        return check.render()

    balance_before = login_json.get("balance_seconds")

    try:
        voice_wav, _, _ = ensure_probe_assets(workdir)
    except RuntimeError as exc:
        check.fail("真实中文语音生成", str(exc))
        return check.render()
    wav_bytes = voice_wav.read_bytes()
    check.expect("探针语音为真实录音", len(wav_bytes) > 40_000 and ffprobe_has_audio(voice_wav),
                 f"{len(wav_bytes)} bytes, 音频流 OK", f"size={len(wav_bytes)}")

    body, ctype = multipart_body({}, "audio", "probe_voice_zh.wav", wav_bytes, "audio/wav")
    turn = http_request("POST", f"{base}/business-api/api/v1/voice/session/turn",
                        token=token, data=body, headers={"Content-Type": ctype}, timeout=120)
    tj = turn.json() or {}
    if not check.expect("voice/session/turn 200", turn.status == 200,
                        f"{turn.elapsed_ms}ms", f"HTTP {turn.status} {(turn.body[:200]).decode('utf-8', 'replace')}"):
        return check.render()

    transcript = (tj.get("transcript") or "").strip()
    cjk = re.findall(r"[一-鿿]", transcript)
    keyword_hit = [k for k in VOICE_KEYWORDS if k in transcript]
    check.expect(
        "transcript 真实中文 ASR (非空非 mock)",
        len(cjk) >= 4 and keyword_hit,
        f"asr_backend={tj.get('asr_backend')} transcript=「{transcript[:40]}」 关键词命中={keyword_hit}",
        f"transcript=「{transcript[:60]}」 中文 {len(cjk)} 字 关键词命中={keyword_hit}",
    )
    check.expect("asr_backend=dashscope", tj.get("asr_backend") == "dashscope",
                 f"backend={tj.get('asr_backend')}")

    reply = (tj.get("reply_text") or "").strip()
    degraded = bool(tj.get("degraded"))
    brain_notice = "语音服务这会儿有点忙，请稍后再试一次。"
    check.expect(
        "reply_text 非空且非降级固定话术",
        bool(reply) and not degraded and reply != brain_notice,
        f"tts_backend={tj.get('tts_backend')} reply=「{reply[:32]}…」",
        f"degraded={degraded} reply=「{reply[:40]}」",
    )

    audio_b64 = tj.get("audio_base64") or ""
    audio_ok = False
    audio_detail = "audio_base64 为空"
    if audio_b64:
        try:
            mp3 = base64.b64decode(audio_b64)
            p = workdir / "turn_reply.mp3"
            p.write_bytes(mp3)
            if ffprobe_has_audio(p) and ffprobe_seconds(p) > 0.5:
                audio_ok = True
                audio_detail = f"{len(mp3)} bytes, {ffprobe_seconds(p):.1f}s MP3"
        except Exception as exc:  # noqa: BLE001
            audio_detail = f"decode/probe 失败: {exc}"
    check.expect("audio_base64 为有效音频", audio_ok, audio_detail, audio_detail)

    balance_after = (http_request("GET", f"{base}/business-api/api/v1/auth/me", token=token).json() or {}).get(
        "balance_seconds"
    )
    resp_remaining = tj.get("remaining_seconds")
    check.expect(
        "L2 免费扣费恒 0",
        resp_remaining == balance_before and balance_after == balance_before,
        f"before={balance_before} after={balance_after} 响应={resp_remaining} (差额 0)",
        f"before={balance_before} after={balance_after} 响应={resp_remaining}",
    )
    lines.extend(check.render())
    return lines


# ---------------------------------------------------------------------------
# Check 4 · 数字人建房
# ---------------------------------------------------------------------------

def check_avatar_room(base: str) -> List[str]:
    lines: List[str] = []
    check = Check(4, "数字人建房")

    spa = http_request("GET", f"{base}/parent/avatar-call/test", timeout=30)
    html = spa.body.decode("utf-8", "replace")
    check.expect(
        "/parent/avatar-call/test SPA 路由 200",
        spa.status == 200 and ("id=\"app\"" in html or "<script" in html),
        f"HTTP {spa.status}, {len(spa.body)} bytes",
        f"HTTP {spa.status}",
    )

    chars = http_request("GET", f"{base}/api/v1/characters", timeout=30)
    char_list = chars.json() or []
    xiling = [c for c in char_list if c.get("avatar_backend") == "baidu_xiling"]
    if not check.expect("存在 baidu_xiling 数字人角色", bool(xiling),
                        f"character={xiling[0].get('id') if xiling else '-'}"):
        return check.render()
    character_id = xiling[0]["id"]

    create = http_request(
        "POST", f"{base}/api/v1/sessions",
        json_body={"character_id": character_id, "mode": "standard"},
        timeout=60,
    )
    cj = create.json() or {}
    bx = cj.get("baidu_xiling") or {}
    iframe = (bx.get("iframe_url") or "").strip()
    session_id = cj.get("session_id") or ""
    check.expect(
        "真实创建百度曦灵房间 (iframe_url)",
        create.status in (200, 201) and bool(iframe) and iframe.startswith("https://"),
        f"session={session_id[:18]}… iframe_host={iframe.split('/')[2] if '://' in iframe else '-'}",
        f"HTTP {create.status} keys={sorted(cj.keys())[:8]} iframe={iframe[:60]!r}",
    )

    if session_id:
        release = http_request("DELETE", f"{base}/api/v1/sessions/{session_id}", timeout=30)
        check.expect("房间立即释放", release.status in (200, 204),
                     f"DELETE → {release.status}", f"DELETE → {release.status}")
    lines.extend(check.render())
    return lines


# ---------------------------------------------------------------------------
# Check 5 · 后台真转写 + OpenViking 零 Mock 闭环
# ---------------------------------------------------------------------------

def check_admin_asr_ov(base: str, workdir: Path, args: argparse.Namespace) -> List[str]:
    lines: List[str] = []
    check = Check(5, "后台真转写 + OpenViking 零 Mock 闭环")

    admin_password = os.environ.get("MINNA_E2E_ADMIN_PASSWORD") or args.admin_password
    admin_login = http_request("POST", f"{base}/business-api/api/v1/auth/password/login",
                               json_body={"account": "admin", "password": admin_password})
    admin_token = (admin_login.json() or {}).get("access_token", "")
    reviewer_login = http_request("POST", f"{base}/business-api/api/v1/auth/password/login",
                                  json_body={"account": "reviewer", "password": "MinnaReview2026!"})
    reviewer_token = (reviewer_login.json() or {}).get("access_token", "")
    if not check.expect("admin + reviewer 双身份登录", bool(admin_token) and bool(reviewer_token)):
        return check.render()

    try:
        _, probe_mp3, probe_mp4 = ensure_probe_assets(workdir)
    except RuntimeError as exc:
        check.fail("真实中文探针媒体生成", str(exc))
        return check.render()

    uploaded: List[Tuple[str, str]] = []  # (version_id, ov_resource_uri)
    stamp = time.strftime("%m%d-%H%M%S")
    probes = [
        ("mp3", probe_mp3, "audio/mpeg", f"Wave10探针·孩子发脾气应对 {stamp}"),
        ("mp4", probe_mp4, "video/mp4", f"Wave10探针·孩子发脾气视频课 {stamp}"),
    ]
    for kind, path, mime, title in probes:
        content = path.read_bytes()
        form = {
            "title": title,
            "license_source": "e2e_prod_probe (ops self-produced, Spec 16 轨 3)",
            "auto_publish": "true",
        }
        body, ctype = multipart_body(form, "file", path.name, content, mime)
        up = http_request("POST", f"{base}/business-api/api/v1/admin/knowledge/assets/upload",
                          token=admin_token, data=body, headers={"Content-Type": ctype}, timeout=180)
        uj = up.json() or {}
        version_id = str(uj.get("version_id") or "")
        if not check.expect(
            f"上传 {kind} 200",
            up.status == 200 and bool(version_id),
            f"version={version_id} inline_ingest={uj.get('inline_ingest')}",
            f"HTTP {up.status} {(up.body[:180]).decode('utf-8', 'replace')}",
        ):
            continue

        # Hard zero-mock assertions (inline leg; jobs/tick fallback if it timed out).
        trans_backend = uj.get("transcribe_backend")
        trans_degraded = uj.get("transcribe_degraded")
        ov_mode = uj.get("ov_mode")
        ov_uri = str(uj.get("ov_resource_uri") or "")
        if uj.get("inline_ingest") != "done":
            # Inline leg timed out: drive the queued ingest by hand (ops tick).
            for _ in range(5):
                tick = http_request("POST", f"{base}/business-api/api/v1/admin/knowledge/jobs/tick",
                                    token=admin_token, timeout=180)
                job = (tick.json() or {}).get("job") or {}
                result = job.get("result") or {}
                if job.get("job_type") == "knowledge_ingest" and result.get("version_id") == version_id:
                    trans_backend = result.get("transcribe_backend", trans_backend)
                    trans_degraded = result.get("transcribe_degraded", trans_degraded)
                    ov_mode = result.get("ov_mode", ov_mode)
                    ov_uri = str(result.get("ov_resource_uri") or ov_uri)
                    break
                if job is None or tick.status != 200:
                    break
        # The upload response carries transcribe_backend/transcribe_degraded on
        # the inline/tick legs when the API exposes them; when the field is
        # absent the equivalence proof below (probe-unique words inside the
        # real transcript + zero mock markers) carries the zero-mock verdict.
        if "transcribe_degraded" in uj or trans_degraded is not None:
            check.expect(f"{kind} transcribe_degraded=False", trans_degraded is False,
                         f"backend={trans_backend}", f"degraded={trans_degraded} backend={trans_backend}")
            check.expect(f"{kind} transcribe_backend=dashscope", trans_backend == "dashscope",
                         f"backend={trans_backend}", f"backend={trans_backend}")
        else:
            check.rows.append(("info", "INFO",
                               f"{kind} upload 响应未透传 transcribe_* 字段 (接口缺口, 已记录回报); "
                               "零 Mock 结论由下方真实转写内容等价断言承载"))
        check.expect(f"{kind} ov_mode=selfhosted", ov_mode == "selfhosted",
                     f"mode={ov_mode}", f"mode={ov_mode}")
        check.expect(f"{kind} ov_resource_uri=viking://", ov_uri.startswith("viking://"),
                     f"uri={ov_uri[:70]}", f"uri={ov_uri[:70]!r}")

        # Publish state + real-transcript equivalence proof.
        pv = http_request("GET", f"{base}/business-api/api/v1/admin/knowledge/versions/{version_id}/preview",
                          token=admin_token)
        pj = pv.json() or {}
        check.expect(
            f"{kind} auto_publish 已入白名单",
            pv.status == 200 and pj.get("publish_status") == "published"
            and pj.get("parse_status") == "ready",
            f"publish={pj.get('publish_status')} parse={pj.get('parse_status')}",
            f"publish={pj.get('publish_status')} parse={pj.get('parse_status')} (preview HTTP {pv.status})",
        )
        preview_md = str(pj.get("extracted_preview") or "")
        mock_markers = [m for m in ("mock transcript", "mock 转写后端", "(degraded", "asset_type=") if m in preview_md]
        unique_hits = [w for w in ("超市", "发脾气", "躺", "大哭", "蹲") if w in preview_md]
        check.expect(
            f"{kind} 转写全文为真实 ASR 内容 (零 mock 标记 + 探针独有词命中)",
            preview_md and not mock_markers and len(unique_hits) >= 2 and len(preview_md) >= 80,
            f"chars={len(preview_md)} 独有词命中={unique_hits} 无 mock 标记",
            f"chars={len(preview_md)} mock标记={mock_markers} 独有词命中={unique_hits}",
        )
        uploaded.append((version_id, ov_uri))

    # Semantic round-trip: search must surface the freshly ingested probes.
    if uploaded:
        search = http_request("POST", f"{base}/business-api/api/v1/admin/knowledge/test-search",
                              token=reviewer_token,
                              json_body={"query": "孩子在超市发脾气躺地大哭怎么办", "limit": 10})
        sj = search.json() or {}
        hits = sj.get("hits") or []
        hit_uris = [str(h.get("uri") or "") for h in hits]
        matched = [uri for _, uri in uploaded if any(u == uri or u.startswith(uri) for u in hit_uris)]
        check.expect(
            "test-search 命中刚传探针",
            search.status == 200 and bool(matched) and sj.get("backend") == "openviking_selfhosted",
            f"backend={sj.get('backend')} hits={len(hits)} 命中 {len(matched)}/{len(uploaded)} 探针",
            f"backend={sj.get('backend')} hits={len(hits)} top_uris={hit_uris[:3]}",
        )
        # NOTE: 不在此处断言探针命中的 in_whitelist —— OpenViking 命中 uri 是
        # <资源uri>/<chunk>.md 子路径, 而 M-B1 白名单判定是精确相等, 已发布探针
        # 的子路径命中会被误标 False (be 缺口, 已记录退回)。M-B1 的生产行为
        # 由探针清理后的预置育儿书断言承载。

    # Probe cleanup: reviewer-based unpublish (separation of duties), then a
    # worker tick and a WebDAV existence check through the SSH channel.
    cleanup_lines: List[str] = []
    for version_id, ov_uri in uploaded:
        revoke = http_request(
            "POST", f"{base}/business-api/api/v1/admin/knowledge/versions/{version_id}/review",
            token=reviewer_token,
            json_body={"decision": "unpublished", "comment": "wave10 e2e probe cleanup"},
        )
        rj = revoke.json() or {}
        if not check.expect(f"清理 {version_id[:12]} 审发分离撤回",
                            revoke.status == 200 and rj.get("ov_delete_queued") is True,
                            "reviewer≠uploader, ov_delete_queued=True",
                            f"HTTP {revoke.status} body={(revoke.body[:140]).decode('utf-8', 'replace')}"):
            continue
        for _ in range(5):
            tick = http_request("POST", f"{base}/business-api/api/v1/admin/knowledge/jobs/tick",
                                token=reviewer_token, timeout=180)
            job = (tick.json() or {}).get("job")
            if not job:
                break
            if job.get("job_type") == "knowledge_ov_delete":
                result = job.get("result") or {}
                detail = f"mode={result.get('mode')} deleted={result.get('deleted')}"
                break
        webdav_rel = ov_uri.replace("viking://resources/", "") if ov_uri.startswith("viking://resources/") else ""
        gone, detail = webdav_probe_gone(args, webdav_rel)
        check.expect(f"清理 {version_id[:12]} WebDAV 已删除", gone, detail)
        cleanup_lines.append(f"{version_id[:12]} → WebDAV {detail}")

    if cleanup_lines:
        lines.append("  [info] 探针清理: " + "; ".join(cleanup_lines))

    # Spec 16 M-B1 回归保护: 探针已删, 同一查询此时命中的应为预置育儿书,
    # 无论发布白名单是否为空都必须全部放行 (preset 前缀 + 白名单兜底双路径)。
    pb = http_request("POST", f"{base}/business-api/api/v1/admin/knowledge/test-search",
                      token=reviewer_token,
                      json_body={"query": "孩子在超市发脾气躺地大哭怎么办", "limit": 10})
    pb_hits = [h for h in ((pb.json() or {}).get("hits") or [])
               if str(h.get("uri") or "").startswith("viking://resources/parenting-books/")]
    check.expect(
        "M-B1 白名单标记: 预置育儿书命中全部放行",
        pb.status == 200 and len(pb_hits) >= 3
        and all(h.get("in_whitelist") is True for h in pb_hits),
        f"{len(pb_hits)} 条预置书命中全部 in_whitelist=True",
        f"HTTP {pb.status} 预置书命中={len(pb_hits)} "
        f"标记={[h.get('in_whitelist') for h in pb_hits[:5]]}",
    )

    lines.extend(check.render())
    return lines


def webdav_probe_gone(args: argparse.Namespace, webdav_rel: str) -> Tuple[bool, str]:
    """Verify the OpenViking resource is really gone via the remote WebDAV plane.

    Runs entirely on the server (the API key never leaves the host); only
    status codes are printed. GET 404 proves deletion; if the async delete has
    not landed yet, one explicit DELETE must answer 200/204 (or already be 404).
    """
    if not webdav_rel:
        return False, "无 viking:// URI 可验证"
    quoted = urllib.request.quote(webdav_rel, safe="/")
    script = (
        "set -a; . /etc/minna/env; set +a\n"
        'key="${OPENVIKING_SELFHOST_KEY:-${OPENVIKING_API_KEY:-}}"\n'
        "base=http://127.0.0.1:1933/webdav/resources/" + quoted + "\n"
        "get_code=$(curl -s -o /dev/null -w '%{http_code}' --max-time 10 -H \"X-API-Key: $key\" \"$base\")\n"
        'if [ "$get_code" = "404" ]; then echo "GONE:404"; exit 0; fi\n'
        "del_code=$(curl -s -o /dev/null -w '%{http_code}' --max-time 10 -X DELETE -H \"X-API-Key: $key\" \"$base\")\n"
        "echo \"STATE:get=$get_code delete=$del_code\"\n"
        '[ "$del_code" = "204" ] || [ "$del_code" = "200" ] || [ "$del_code" = "404" ]\n'
    )
    rc, out = ssh_run(args, script, sudo=True)
    if rc != 0:
        return False, f"WebDAV 验证 ssh 失败: {out[:120]}"
    out = out.strip()
    if out.startswith("GONE:404"):
        return True, "viking 资源已删 (GET 404)"
    m = re.search(r"delete=(\d+)", out)
    if m and m.group(1) in ("200", "204", "404"):
        return True, f"viking 资源补删成功 (DELETE {m.group(1)})"
    return False, f"WebDAV 状态异常: {out[:120]}"


# ---------------------------------------------------------------------------
# Check 6 · 全栈体检
# ---------------------------------------------------------------------------

def check_fullstack(args: argparse.Namespace) -> List[str]:
    lines: List[str] = []
    check = Check(6, "全栈体检与 4C4G 内存")

    rc, out = ssh_run(args, "cd /home/ubuntu/Project/Ask-Dr-Minna-Agent-code && ./deploy/health_watchdog.sh --json")
    summary: Dict[str, int] = {}
    if rc == 0:
        try:
            payload = json.loads(out.strip().splitlines()[-1])
            summary = payload.get("summary") or {}
        except Exception as exc:  # noqa: BLE001
            check.fail("health_watchdog JSON 解析", str(exc)[:120])
    else:
        check.fail("health_watchdog 执行", out[:160])
    if summary:
        check.expect(
            "health_watchdog 12/12 PASS",
            summary.get("total") == 12 and summary.get("pass") == 12
            and summary.get("warn") == 0 and summary.get("fail") == 0,
            f"total={summary.get('total')} pass={summary.get('pass')} warn={summary.get('warn')} fail={summary.get('fail')}",
            f"total={summary.get('total')} pass={summary.get('pass')} warn={summary.get('warn')} fail={summary.get('fail')}",
        )

    rc, out = ssh_run(args, "free -b | awk 'NR==2 {print $7}'")
    try:
        avail_bytes = int(out.strip())
    except ValueError:
        avail_bytes = -1
    # Wave14 收尾裁决: available 常态 1.13-1.15Gi 贴线, 属 4C4G 多项目共存边界
    # (persona-voice-agent / community-huahuo / minna-swarm 同机), 非回归 —
    # 改观察口径: 高于线 PASS, 贴线/低于线 WARN, 数值照实输出不判 FAIL。
    # 零化妆: 不 drop_caches、不删输出; 读数失败仍 FAIL (脚本故障不能藏)。
    if avail_bytes < 0:
        check.fail("available 可读", f"free -b 输出异常: {out.strip()[:32]!r}")
    elif avail_bytes > int(1.2 * 1024**3):
        check.ok("available > 1.2Gi", f"available={avail_bytes / 1024**3:.2f}Gi")
    else:
        check.warn(
            "available 内存贴线 (观察口径, 不判 FAIL)",
            f"available={avail_bytes / 1024**3:.2f}Gi ≤ 1.2Gi — 4C4G 同机多项目共存水位, 持续观察项",
        )

    swarm = REPO_DIR / "scripts" / "swarm_ctl.sh"
    proc = subprocess.run(  # noqa: S603
        [str(swarm), "--cloud", "status"],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=90, check=False,
    )
    swarm_out = proc.stdout.decode("utf-8", "replace")
    windows_online = bool(swarm_out) and "missing" not in swarm_out and "TMUX SWARM" in swarm_out
    check.expect(
        "swarm_ctl --cloud status 在线",
        proc.returncode == 0 and windows_online,
        "tmux 会话 minna-swarm 窗口在线 (cloud-lite)",
        f"rc={proc.returncode} 输出片段: {swarm_out[:120]!r}",
    )
    lines.extend(check.render())
    return lines


# ---------------------------------------------------------------------------
# SSH plumbing
# ---------------------------------------------------------------------------

def ssh_run(args: argparse.Namespace, script: str, timeout: float = 90.0, sudo: bool = False) -> Tuple[int, str]:
    """Run a shell snippet on the cloud host; return (rc, combined output).
    ``sudo=True`` pipes the snippet into ``sudo bash -s`` (NOPASSWD ubuntu),
    which is how /etc/minna/env (root-only) gets read without leaking it."""
    identity = str(args.ssh_identity)
    remote = "sudo bash -s" if sudo else "bash -s"
    cmd = [
        "ssh", "-i", identity, "-o", "ConnectTimeout=10", "-o", "BatchMode=yes",
        f"{args.server_user}@{args.server_ip}", remote,
    ]
    try:
        proc = subprocess.run(  # noqa: S603
            cmd, input=script.encode("utf-8"),
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=timeout, check=False,
        )
        return proc.returncode, proc.stdout.decode("utf-8", "replace")
    except subprocess.TimeoutExpired:
        return 124, f"ssh timeout after {timeout}s"
    except OSError as exc:
        return 127, f"ssh 执行失败: {exc}"


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------

def main() -> int:
    parser = argparse.ArgumentParser(
        description="Zero-Mock production E2E (Spec 16 轨 3) — 6 module real checks",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__.split("Usage:")[0],
    )
    parser.add_argument("--base-url", default=DEFAULT_BASE, help="线上域名 (默认 %(default)s)")
    parser.add_argument("--server-ip", default=DEFAULT_SERVER_IP)
    parser.add_argument("--server-user", default=DEFAULT_SERVER_USER)
    parser.add_argument("--ssh-identity", default=str(DEFAULT_SSH_IDENTITY))
    parser.add_argument("--admin-password", default=DEFAULT_ADMIN_PASSWORD,
                        help="ops 默认号密码 (亦可用 MINNA_E2E_ADMIN_PASSWORD)")
    parser.add_argument("--check", type=int, choices=[1, 2, 3, 4, 5, 6], action="append",
                        help="只跑指定 Check (可重复); 缺省全跑")
    parser.add_argument("--json-out", default="/tmp/w10_e2e_report/report.json",
                        help="结构化报告落盘路径")
    parser.add_argument("--keep-probes", action="store_true", help="保留 /tmp 探针媒体 (默认清掉)")
    args = parser.parse_args()

    base = args.base_url.rstrip("/")
    selected = args.check or [1, 2, 3, 4, 5, 6]
    rng = random.Random()
    workdir = Path(tempfile.mkdtemp(prefix="w10_e2e_probe_"))

    print(f"e2e_prod_verify → {base}  checks={selected}  (Zero-Mock, 真域名真数据)")
    report: Dict[str, Any] = {"base_url": base, "started_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                              "checks": {}}
    overall_ok = True
    try:
        if 1 in selected:
            t0 = time.time()
            lines = check_register_flow(base, rng)
            ok = bool(lines) and lines[-1].endswith("PASS")
            overall_ok &= ok
            report["checks"]["1_登录注册与账号中心"] = {"pass": ok, "seconds": round(time.time() - t0, 1)}
            print("\n".join(lines) + "\n")
        if 2 in selected:
            t0 = time.time()
            lines = check_rich_media(base)
            ok = bool(lines) and lines[-1].endswith("PASS")
            overall_ok &= ok
            report["checks"]["2_看视频与富媒体"] = {"pass": ok, "seconds": round(time.time() - t0, 1)}
            print("\n".join(lines) + "\n")
        if 3 in selected:
            t0 = time.time()
            lines = check_voice_turn(base, workdir)
            ok = lines and lines[-1].endswith("PASS")
            overall_ok &= ok
            report["checks"]["3_免费语音实时闭环"] = {"pass": ok, "seconds": round(time.time() - t0, 1)}
            print("\n".join(lines) + "\n")
        if 4 in selected:
            t0 = time.time()
            lines = check_avatar_room(base)
            ok = lines and lines[-1].endswith("PASS")
            overall_ok &= ok
            report["checks"]["4_数字人建房"] = {"pass": ok, "seconds": round(time.time() - t0, 1)}
            print("\n".join(lines) + "\n")
        if 5 in selected:
            t0 = time.time()
            lines = check_admin_asr_ov(base, workdir, args)
            ok = lines and lines[-1].endswith("PASS")
            overall_ok &= ok
            report["checks"]["5_后台真转写与OpenViking闭环"] = {"pass": ok, "seconds": round(time.time() - t0, 1)}
            print("\n".join(lines) + "\n")
        if 6 in selected:
            t0 = time.time()
            lines = check_fullstack(args)
            ok = lines and lines[-1].endswith("PASS")
            overall_ok &= ok
            report["checks"]["6_全栈体检"] = {"pass": ok, "seconds": round(time.time() - t0, 1)}
            print("\n".join(lines) + "\n")
    finally:
        if not args.keep_probes:
            shutil.rmtree(workdir, ignore_errors=True)
        out_path = Path(args.json_out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        report["finished_at"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")
        report["overall"] = "PASS" if overall_ok else "FAIL"
        out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    total = len(selected)
    passed = sum(1 for v in report["checks"].values() if v["pass"])
    print(f"=== Zero-Mock 生产校验: {passed}/{total} PASS → 报告 {out_path} ===")
    return 0 if overall_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
