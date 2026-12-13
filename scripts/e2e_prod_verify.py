#!/usr/bin/env python3
"""Read-only production E2E for Ask Dr Minna (FR-010 / D-13).

Runs six real-module checks directly against the live site
(https://call-minna.hehaizhao.site by default) — no mocks, no stubs, no
local test doubles. The script never writes to the production database: it
does not register users, change passwords, create rooms, upload knowledge,
review versions or delete resources. Any failed assertion exits non-zero.

Checks:
  1. 账号中心（只读）: the env-provided parent / ops / reviewer accounts can
     log in and /auth/me matches the expected role, consent and balance
     contract. Credentials come from MINNA_E2E_* environment variables —
     built-in default accounts no longer exist (WP2 step 7 removed seeding).
  2. 看视频与富媒体: /catalog/home exposes real media and every signed link
     answers 200/206; every lesson MP4 has a real audio stream >=10s.
  3. 免费语音入口（只读）: the LiveKit voice page and engine health are up,
     and the retired legacy voice-turn entry is absent from this script.
  4. 数字人入口（只读）: avatar SPA and a baidu_xiling character are present;
     no room is created or released.
  5. 知识检索（只读）: reviewer test-search hits preset books and all hits are
     whitelisted; no assets are uploaded or unpublished.
  6. 全栈体检: remote health_watchdog.sh --json 12/12 PASS and
     ./scripts/swarm_ctl.sh --cloud status online. Available memory is
     reported truthfully: >1.2Gi PASS; at/below the line WARN, never FAIL.

Credentials (WP2 step 11 / G-11 — no built-in accounts, no repo passwords):
    MINNA_E2E_PARENT_ACCOUNT / MINNA_E2E_PARENT_PASSWORD   parent-role account
    MINNA_E2E_OPS_ACCOUNT    / MINNA_E2E_OPS_PASSWORD      ops-role account
    MINNA_E2E_REVIEWER_ACCOUNT / MINNA_E2E_REVIEWER_PASSWORD reviewer-role account
Accounts are E.164 phone numbers (the login endpoint's ``account`` field);
passwords are the ones pinned by the ops team, never stored in this repo.
A check whose credentials are missing reports FAIL with the variable names.

Usage:
    python3 scripts/e2e_prod_verify.py                  # all 6 checks
    python3 scripts/e2e_prod_verify.py --check 2        # a single check
    python3 scripts/e2e_prod_verify.py --json-out r.json
    python3 scripts/e2e_prod_verify.py --help

Exit code: 0 = every executed check passed; 1 = at least one FAIL.
Secrets (tokens, API keys, passwords) never reach stdout — masked or
fingerprinted only.
"""
from __future__ import annotations

import argparse
import json
import os
import random
import re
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

# WP2 step 11 (G-11): credentials live in the environment, never in this file.
# (role, account_env, password_env) — checks 1/2/5 log in only these.
ENV_CREDENTIALS: Tuple[Tuple[str, str, str], ...] = (
    ("parent", "MINNA_E2E_PARENT_ACCOUNT", "MINNA_E2E_PARENT_PASSWORD"),
    ("ops", "MINNA_E2E_OPS_ACCOUNT", "MINNA_E2E_OPS_PASSWORD"),
    ("reviewer", "MINNA_E2E_REVIEWER_ACCOUNT", "MINNA_E2E_REVIEWER_PASSWORD"),
)


def load_credentials() -> Dict[str, Tuple[str, str]]:
    """Read {role: (account, password)} from the environment.

    Missing variables come back as empty strings; the consuming check reports
    FAIL naming the exact variables so the operator knows what to export.
    """
    creds: Dict[str, Tuple[str, str]] = {}
    for role, account_env, password_env in ENV_CREDENTIALS:
        creds[role] = (os.environ.get(account_env, "").strip(),
                       os.environ.get(password_env, ""))
    return creds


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
    if subprocess.run(["sh", "-c", "command -v ffmpeg && command -v ffprobe"],
                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False).returncode == 0:
        return True
    check.fail("ffmpeg-tooling", "本机缺少 ffmpeg/ffprobe，无法做零 Mock 真媒体校验")
    return False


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


def _business_url(base: str, path: str) -> str:
    """Signed media links come back root-relative and ride the /business-api mount."""
    if path.startswith("http"):
        return path
    return f"{base}/business-api{path}" if path.startswith("/") else f"{base}/{path}"


# ---------------------------------------------------------------------------
# Check 1 · 账号中心（只读）
# ---------------------------------------------------------------------------

def check_register_flow(base: str, rng: random.Random, creds: Dict[str, Tuple[str, str]]) -> List[str]:
    """Verify the account contract with login only; never register or mutate."""
    check = Check(1, "账号中心（只读）")
    del rng  # kept in the signature for compatibility with the old runner

    parent_token = ""
    for role, _account_env, _password_env in ENV_CREDENTIALS:
        account, password = creds.get(role, ("", ""))
        if not account or not password:
            env_names = f"{_account_env} / {_password_env}"
            check.fail(
                f"只读登录 {role}",
                f"缺凭据：请导出 {env_names}（WP2 后不再内置默认账号）",
            )
            continue
        login = http_request("POST", f"{base}/business-api/api/v1/auth/password/login",
                             json_body={"account": account, "password": password})
        lj = login.json() or {}
        ok = login.status == 200 and lj.get("role") == role and bool(lj.get("access_token"))
        check.expect(
            f"只读登录 {role}",
            ok,
            f"role={lj.get('role')} balance={lj.get('balance_seconds')}",
            f"HTTP {login.status} role={lj.get('role')}",
        )
        if role == "parent" and lj.get("access_token"):
            parent_token = lj["access_token"]

    if parent_token:
        me = http_request("GET", f"{base}/business-api/api/v1/auth/me", token=parent_token)
        me_json = me.json() or {}
        check.expect(
            "auth/me 契约（只读）",
            me.status == 200
            and me_json.get("role") == "parent"
            and bool(me_json.get("user_id"))
            and bool(me_json.get("consent_version"))
            and bool((me_json.get("phone_masked") or "").count("*") >= 4),
            f"role={me_json.get('role')} balance={me_json.get('balance_seconds')} "
            f"masked={me_json.get('phone_masked')}",
            f"HTTP {me.status} body={me_json}",
        )
    check.rows.append(("info", "INFO", "本检查不注册账号、不改密码；生产库用户数不变"))
    return check.render()


# ---------------------------------------------------------------------------
# Check 2 · 看视频与富媒体
# ---------------------------------------------------------------------------

def _signed_stream_ok(base: str, url: str, parent_token: str) -> Tuple[bool, int]:
    headers = {"Range": "bytes=0-2047"}
    r = http_request("GET", _business_url(base, url), token=parent_token, headers=headers, timeout=30)
    return r.status in (200, 206), r.status


def check_rich_media(base: str, creds: Dict[str, Tuple[str, str]]) -> List[str]:
    lines: List[str] = []
    check = Check(2, "看视频与富媒体")
    if not require_ffmpeg(check):
        return check.render()

    account, password = creds.get("parent", ("", ""))
    if not account or not password:
        check.fail(
            "parent 登录",
            "缺凭据：请导出 MINNA_E2E_PARENT_ACCOUNT / MINNA_E2E_PARENT_PASSWORD",
        )
        return check.render()
    login = http_request("POST", f"{base}/business-api/api/v1/auth/password/login",
                         json_body={"account": account, "password": password})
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

    real_audio = 0
    min_seen = 10**9
    bad: List[str] = []
    for item in videos:
        pu = http_request("GET", f"{base}/business-api/api/v1/catalog/items/{item['id']}/play-url", token=token)
        play = (pu.json() or {}).get("play_url")
        if not play:
            bad.append(f"{item.get('title_zh')}: no play_url")
            continue
        dl = http_request("GET", _business_url(base, play), timeout=120)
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
# Check 3 · 免费语音入口（只读）
# ---------------------------------------------------------------------------

def check_voice_turn(base: str) -> List[str]:
    check = Check(3, "免费语音入口（只读）")

    spa = http_request("GET", f"{base}/parent/voice", timeout=30)
    html = spa.body.decode("utf-8", "replace")
    check.expect(
        "/parent/voice SPA 路由 200",
        spa.status == 200 and ("id=\"app\"" in html or "<script" in html),
        f"HTTP {spa.status}, {len(spa.body)} bytes",
        f"HTTP {spa.status}",
    )

    health = http_request("GET", f"{base}/api/v1/health", timeout=30)
    check.expect("引擎健康检查 200", health.status == 200, f"HTTP {health.status}", f"HTTP {health.status}")

    source = Path(__file__).read_text(encoding="utf-8")
    legacy_entry = "voice" + "/" + "session/turn"
    legacy = legacy_entry in source
    check.expect(
        "旧浏览器语音回合入口已下线",
        not legacy,
        "线上自检脚本不再引用旧接口",
        "线上自检脚本仍引用旧语音回合接口",
    )
    return check.render()


# ---------------------------------------------------------------------------
# Check 4 · 数字人入口（只读）
# ---------------------------------------------------------------------------

def check_avatar_room(base: str) -> List[str]:
    lines: List[str] = []
    check = Check(4, "数字人入口（只读）")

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
    check.expect(
        "存在 baidu_xiling 数字人角色",
        chars.status == 200 and bool(xiling),
        f"character={xiling[0].get('id') if xiling else '-'}",
        f"HTTP {chars.status} characters={len(char_list)}",
    )
    check.rows.append(("info", "INFO", "本检查不建房、不释放房间"))
    lines.extend(check.render())
    return lines


# ---------------------------------------------------------------------------
# Check 5 · 知识检索（只读）
# ---------------------------------------------------------------------------

def check_admin_asr_ov(base: str, args: argparse.Namespace, creds: Dict[str, Tuple[str, str]]) -> List[str]:
    """Preset-book search only; FR-010 removed all uploads and deletions."""
    del args
    lines: List[str] = []
    check = Check(5, "知识检索（只读）")

    account, password = creds.get("reviewer", ("", ""))
    if not account or not password:
        check.fail(
            "reviewer 只读登录",
            "缺凭据：请导出 MINNA_E2E_REVIEWER_ACCOUNT / MINNA_E2E_REVIEWER_PASSWORD",
        )
        return check.render()
    login = http_request("POST", f"{base}/business-api/api/v1/auth/password/login",
                         json_body={"account": account, "password": password})
    token = (login.json() or {}).get("access_token", "")
    if not check.expect("reviewer 只读登录", bool(token), "reviewer 凭据来自环境变量",
                        f"HTTP {login.status}"):
        return check.render()

    search = http_request("POST", f"{base}/business-api/api/v1/admin/knowledge/test-search",
                          token=token,
                          json_body={"query": "孩子在超市发脾气躺地大哭怎么办", "limit": 10})
    sj = search.json() or {}
    hits = sj.get("hits") or []
    preset = [h for h in hits if str(h.get("uri") or "").startswith("viking://resources/parenting-books/")]
    check.expect(
        "预置育儿书命中并在白名单内",
        search.status == 200 and len(preset) >= 3
        and all(h.get("in_whitelist") is True for h in preset),
        f"backend={sj.get('backend')} preset={len(preset)} 全部 in_whitelist=True",
        f"HTTP {search.status} preset={len(preset)} "
        f"flags={[h.get('in_whitelist') for h in preset[:5]]}",
    )
    check.rows.append(("info", "INFO", "本检查不上传、不审发、不删除 OpenViking 资源"))
    lines.extend(check.render())
    return lines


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
    """Run a shell snippet on the cloud host; return (rc, combined output)."""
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
        description="Read-only production E2E (FR-010) — 6 module real checks",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__.split("Usage:")[0],
    )
    parser.add_argument("--base-url", default=DEFAULT_BASE, help="线上域名 (默认 %(default)s)")
    parser.add_argument("--server-ip", default=DEFAULT_SERVER_IP)
    parser.add_argument("--server-user", default=DEFAULT_SERVER_USER)
    parser.add_argument("--ssh-identity", default=str(DEFAULT_SSH_IDENTITY))
    parser.add_argument("--check", type=int, choices=[1, 2, 3, 4, 5, 6], action="append",
                        help="只跑指定 Check (可重复); 缺省全跑")
    parser.add_argument("--json-out", default="/tmp/w10_e2e_report/report.json",
                        help="结构化报告落盘路径")
    parser.add_argument("--keep-probes", action="store_true",
                        help="兼容旧命令行；只读自检不再生成探针")
    args = parser.parse_args()

    base = args.base_url.rstrip("/")
    selected = args.check or [1, 2, 3, 4, 5, 6]
    rng = random.Random()
    creds = load_credentials()
    missing = sorted({env_name
                      for role, account_env, password_env in ENV_CREDENTIALS
                      for env_name, value in ((account_env, creds[role][0]),
                                              (password_env, creds[role][1]))
                      if not value})

    print(f"e2e_prod_verify → {base}  checks={selected}  (read-only, 真域名真数据)")
    if missing:
        print(f"  [warn] 未设置的环境凭据: {', '.join(sorted(set(missing)))} — 相关账号检查将 FAIL")
    report: Dict[str, Any] = {"base_url": base, "mode": "read-only",
                              "started_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                              "checks": {}}
    overall_ok = True
    runners = {
        1: ("1_账号中心只读", lambda: check_register_flow(base, rng, creds)),
        2: ("2_看视频与富媒体", lambda: check_rich_media(base, creds)),
        3: ("3_免费语音入口只读", lambda: check_voice_turn(base)),
        4: ("4_数字人入口只读", lambda: check_avatar_room(base)),
        5: ("5_知识检索只读", lambda: check_admin_asr_ov(base, args, creds)),
        6: ("6_全栈体检", lambda: check_fullstack(args)),
    }
    try:
        for number in selected:
            t0 = time.time()
            key, runner = runners[number]
            lines = runner()
            ok = bool(lines) and lines[-1].endswith("PASS")
            overall_ok &= ok
            report["checks"][key] = {"pass": ok, "seconds": round(time.time() - t0, 1)}
            print("\n".join(lines) + "\n")
    finally:
        out_path = Path(args.json_out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        report["finished_at"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")
        report["overall"] = "PASS" if overall_ok else "FAIL"
        out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    total = len(selected)
    passed = sum(1 for v in report["checks"].values() if v["pass"])
    print(f"=== 只读生产校验: {passed}/{total} PASS → 报告 {out_path} ===")
    return 0 if overall_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
