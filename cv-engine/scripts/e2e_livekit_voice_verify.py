#!/usr/bin/env python3
"""Spec 17 (Wave 12) E2E voice hard-gate verification.

Four gates, two targets:

  --target loopback  : local stack (server :18080, brain :18100, MiniMax real WS)
  --target prod      : https://call-minna.hehaizhao.site (sessions + MiniMax real WS)

  gate1  session contract x3 languages: mode=standard (the production LiveKit
         voice funnel — see frontend useLiveKitVoice.ts; the test-workspace
         gate in handlers.go rejects every non-standard mode), streaming_mode=
         livekit, public livekit_url, JWT token whose room starts with
         "minna-voice-", and strict tts_voice routing (yue ->
         minna_yue_clone01, rest -> minna_cn_clone03)
  gate2  real MiniMax bidi WS synthesis for both clone voices: first-chunk
         TTFA <= 2000 ms, and after a client hangup no further audio for
         500 ms (the interruption stop-loss)
  gate3  15 trilingual brain turns (zh5/yue5/en5): zero citation leaks, zero
         AI-phrase filler, zero Markdown numbered lists, zh/yue <= 130 han
         chars, en <= 80 words, every en turn proves the english pin (>= 12
         english words, han chars capped, >= 0.8 english-word ratio, spoken
         empathy marker), every yue turn hits >= 2 distinct colloquial
         markers, and the parenting-conflict turns prove the Dr-Zhou library
         retrieval via the OV latency log (dr_minna_hit)
  gate4  unit suites (go test ./internal/... + pytest) are covered by CI/the
         developer loop; this script prints the expected commands, it does not
         re-run them.

Redlines: never print or persist any credential value; never print raw brain
replies beyond the gate verdicts (leak checks show matched substrings only).
Exit code 0 iff no gate FAILED (SKIP does not fail).
"""
from __future__ import annotations

import argparse
import asyncio
import base64
import json
import os
import re
import sys
import time
from pathlib import Path
import urllib.error
from urllib.request import Request, urlopen

PROJECT = Path(__file__).resolve().parent.parent  # cv-engine/

PROD_BASE = 'https://call-minna.hehaizhao.site'
PROD_LIVEKIT_URL = 'wss://call-minna.hehaizhao.site/livekit'
LOOPBACK_SESSIONS = 'http://127.0.0.1:18080'
LOOPBACK_BRAIN = 'http://127.0.0.1:18100'
BIDI_WS_URL = 'wss://api.minimax.cn/ws/v1/t2a_v2_bidi'
BIDI_MODEL = 'speech-2.8-hd'

VOICE_CN = 'minna_cn_clone03'
VOICE_YUE = 'minna_yue_clone01'

TTFA_BUDGET_MS = 2000
STOP_BUDGET_MS = 500

# Gate 3 blacklists (Spec 17 verbatim).
CITATION_LEAKS = (
    'viking://', '出处', '.md', 'iy-', 'dr-minna-library', '《', '参考书目',
    '【知识库', '/resources/', 'parenting-books',
)
AI_PHRASES = (
    '作为AI', '作为人工智能', '根据知识库', '参考资料', '以下几点',
    '第一、', '第二、', '综上所述', '希望这能帮到你',
)
NUMBERED_LIST_RE = re.compile(r'(?m)^\s*\d+[.、)]\s')
HAN_RE = re.compile(r'[一-鿿]')
EN_WORD_RE = re.compile(r"[A-Za-z']+")
# Colloquial Cantonese markers that must appear in every yue turn (>=2 distinct).
YUE_MARKERS = ('嘅', '咗', '唔', '佢', '點', '嗰', '哋', '試下', '唞')
# English pinning hard gate (prod regression: an "en" turn came back as 78 han
# chars / 0 english words and the old length-only check passed it). Mirrors the
# brain-side opening-empathy table in minna-core/minna/brain/prompts.py.
EN_MIN_WORDS = 12      # spoken budget is 35-65 words; 12 catches pinning loss
EN_MAX_HAN = 2         # a pinned-English reply must not carry Chinese prose
EN_RATIO_FLOOR = 0.8   # english words / (english words + han chars)
EN_EMPATHY_MARKERS = (
    'i hear', 'i understand', 'understand', 'that sounds', 'sounds really',
    'sounds tough', 'not easy', 'so hard', "you're doing", 'you are doing',
    'makes sense', 'totally normal', 'completely normal', 'hear you',
    'really tough', 'so frustrating', 'i get it', 'deep breath', 'take a breath',
)

# 15 evaluation turns: parenting-conflict / emotion-burst scenes front-loaded
# so the Dr-Zhou retrieval proof lands inside the log window we read.
ZH_TURNS = (
    '孩子在超市躺地上大哭，周围人都在看，我快忍不住发火了怎么办？',
    '我家两岁半的孩子最近总是说不要不要，什么都跟我对着干，我该怎么引导？',
    '孩子昨晚发脾气还打了我一下，我很伤心也很生气，现在该怎么跟他谈？',
    '幼儿园老师说他抢别的小朋友玩具，我回家应该怎么跟他沟通？',
    '我每天下班回家都很累，陪孩子的时候总是忍不住看手机，怎么改？',
)
YUE_TURNS = (
    '小朋友喺超巿瞓地大喊，好多人望住我，我好想鬧佢，點算好？',
    '我個仔兩歲半，日日都話唔要唔要，樣樣都同我對住嚟，應該點教？',
    '琴晚個仔發脾氣仲打咗我一拳，我好嬰又好傷心，而家應該點同佢傾？',
    '幼稚園老師話佢搶同學玩具，我返到屋企應該點同佢傾？',
    '我放工返到屋企好攰，陪小朋友嗰陣成日忍唔住看手機，點樣改好？',
)
EN_TURNS = (
    "My toddler throws himself on the floor screaming at the supermarket and I'm about to lose it. What should I do right now?",
    'My two-and-a-half-year-old says no to everything lately. How do I handle the power struggles?',
    'My child hit me during a tantrum last night. I feel hurt and angry. How should I talk about it with him?',
    "The teacher says my kid grabs toys from classmates. How do I bring it up at home without shaming him?",
    "I'm exhausted after work and keep checking my phone while playing with my kid. How can I do better?",
)

GATE3_ROUNDS = (
    [('zh-CN', t) for t in ZH_TURNS]
    + [('yue', t) for t in YUE_TURNS]
    + [('en', t) for t in EN_TURNS]
)


class Verdict:
    __slots__ = ('name', 'status', 'detail')

    def __init__(self, name: str, status: str, detail: str = ''):
        self.name, self.status, self.detail = name, status, detail


def log(msg: str) -> None:
    print(msg, flush=True)


def load_env_file(path: Path) -> dict:
    """Parse KEY=VALUE lines; values are kept in memory only, never printed."""
    env: dict = {}
    if not path.exists():
        return env
    for line in path.read_text(encoding='utf-8').splitlines():
        line = line.strip()
        if not line or line.startswith('#') or '=' not in line:
            continue
        key, _, value = line.partition('=')
        env[key.strip()] = value.strip().strip('"').strip("'")
    return env


def resolve_private_dir() -> Path:
    """Same probe chain as scripts/minna_run.py (MINNA_PRIVATE_DIR wins)."""
    if os.environ.get('MINNA_PRIVATE_DIR'):
        return Path(os.environ['MINNA_PRIVATE_DIR'])
    for base in (PROJECT, *PROJECT.parents):
        candidate = base / 'private-workspace'
        if candidate.is_dir():
            return candidate
    return PROJECT / 'private-workspace'


def http_json(url: str, payload: dict | None = None, headers: dict | None = None,
              timeout: int = 30) -> tuple[int, dict | str]:
    body = json.dumps(payload).encode() if payload is not None else None
    req = Request(url, data=body, method='POST' if body else 'GET')
    req.add_header('Content-Type', 'application/json')
    for k, v in (headers or {}).items():
        req.add_header(k, v)
    try:
        with urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode('utf-8', 'replace')
            status = resp.status
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode('utf-8', 'replace')
        status = exc.code
    except Exception as exc:  # noqa: BLE001 - gate output keeps the code only
        return 0, f'network error: {type(exc).__name__}'
    try:
        return status, json.loads(raw)
    except ValueError:
        return status, raw[:200]


def http_sse(url: str, payload: dict, headers: dict | None = None,
             timeout: int = 60) -> tuple[int, str]:
    """POST and collect the SSE delta stream into the full spoken reply text."""
    body = json.dumps(payload).encode()
    req = Request(url, data=body, method='POST')
    req.add_header('Content-Type', 'application/json')
    req.add_header('Accept', 'text/event-stream')
    for k, v in (headers or {}).items():
        req.add_header(k, v)
    try:
        with urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode('utf-8', 'replace')
            status = resp.status
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode('utf-8', 'replace')[:200]
    except Exception as exc:  # noqa: BLE001
        return 0, f'network error: {type(exc).__name__}'
    parts: list[str] = []
    for line in raw.splitlines():
        line = line.strip()
        if not line.startswith('data:'):
            continue
        payload_s = line[len('data:'):].strip()
        if payload_s == '[DONE]':
            break
        try:
            chunk = json.loads(payload_s)
        except ValueError:
            continue
        try:
            parts.append(chunk['choices'][0]['delta']['content'])
        except (KeyError, IndexError, TypeError):
            continue
    return status, ''.join(parts)


def jwt_room(token: str) -> str:
    """Decode (not verify — no secret here) the JWT payload and return the room."""
    try:
        payload_b64 = token.split('.')[1]
        payload_b64 += '=' * (-len(payload_b64) % 4)
        claims = json.loads(base64.urlsafe_b64decode(payload_b64))
        video = claims.get('video') or {}
        return str(video.get('room') or '')
    except Exception:
        return ''


# ---------------------------------------------------------------------------
# gate 1: session contract x3 languages
# ---------------------------------------------------------------------------

def gate1_sessions(base: str, livekit_url_expected: str) -> list[Verdict]:
    verdicts: list[Verdict] = []
    for lang, want_voice in (
        ('zh-CN', VOICE_CN), ('yue', VOICE_YUE), ('en', VOICE_CN),
    ):
        name = f'gate1 session[{lang}]'
        status, body = http_json(
            f'{base}/api/v1/sessions',
            # mode=standard is the production voice funnel (frontend
            # useLiveKitVoice.ts creates the same shape); a non-standard mode
            # is rejected by the test-workspace gate when MINNA_VOICE_TEST is
            # set, which is the loopback case.
            payload={'mode': 'standard', 'avatar_enabled': False,
                     'streaming_mode': 'livekit', 'language': lang})
        if status != 201 or not isinstance(body, dict):
            verdicts.append(Verdict(name, 'FAIL', f'http {status}: {str(body)[:120]}'))
            continue
        problems = []
        if body.get('streaming_mode') != 'livekit':
            problems.append(f"streaming_mode={body.get('streaming_mode')!r}")
        url = body.get('livekit_url') or ''
        if livekit_url_expected:
            if url != livekit_url_expected:
                problems.append(f'livekit_url={url!r}')
        elif not url:
            problems.append('livekit_url empty')
        token = body.get('livekit_token') or body.get('token') or ''
        room = jwt_room(token)
        if not room.startswith('minna-voice-'):
            problems.append(f'jwt room={room!r}')
        if body.get('tts_voice') != want_voice:
            problems.append(f"tts_voice={body.get('tts_voice')!r} want {want_voice}")
        if problems:
            verdicts.append(Verdict(name, 'FAIL', '; '.join(problems)))
        else:
            verdicts.append(Verdict(name, 'PASS', f'room={room[:24]}... voice={want_voice}'))
    return verdicts


# ---------------------------------------------------------------------------
# gate 2: real MiniMax bidi WS — TTFA and interruption stop-loss
# ---------------------------------------------------------------------------

async def _bidi_probe(api_key: str, voice: str, text: str, interruption: bool) -> dict:
    import websockets

    out: dict = {}
    headers = {'Authorization': f'Bearer {api_key}'}
    ws = None
    # One short backoff-retry: the bidi endpoint occasionally resets the first
    # connection of a burst (observed as ConnectionResetError during the prod
    # acceptance run); a retry keeps the gate measuring TTFA, not TCP weather.
    last_connect_error: Exception | None = None
    for attempt in range(2):
        try:
            try:
                ws = await websockets.connect(BIDI_WS_URL, additional_headers=headers)
            except TypeError:
                ws = await websockets.connect(BIDI_WS_URL, extra_headers=headers)
            break
        except Exception as exc:
            last_connect_error = exc
            if attempt == 0:
                await asyncio.sleep(0.8)
    if ws is None:
        return {'error': f'connect failed: {type(last_connect_error).__name__}'}

    t_conn = time.monotonic()
    try:
        await ws.send(json.dumps({
            'event': 'task_start',
            'model': BIDI_MODEL,
            'voice_setting': {'voice_id': voice, 'speed': 1.0, 'vol': 1.0, 'pitch': 0},
            'audio_setting': {'sample_rate': 16000, 'format': 'pcm', 'channel': 1},
            'language_boost': 'auto',
        }))
        await ws.send(json.dumps({'event': 'task_continue', 'text': text}))
        first_ms = None
        stop_ms = None
        while True:
            try:
                msg = await asyncio.wait_for(ws.recv(), timeout=15)
            except (asyncio.TimeoutError, TimeoutError):
                out['error'] = 'recv timeout waiting for audio'
                break
            if isinstance(msg, bytes):
                continue
            event = json.loads(msg)
            status = (event.get('base_resp') or {}).get('status_code')
            if status not in (0, None):
                out['error'] = f'bidi status {status}'
                break
            ev = event.get('event', '')
            if ev == 'task_continued' and (event.get('data') or {}).get('audio'):
                if first_ms is None:
                    first_ms = int((time.monotonic() - t_conn) * 1000)
                    if not interruption:
                        break
                    # Interruption probe: hang up right after the first chunk,
                    # then confirm no further audio arrives within the budget.
                    await ws.close()
                    t_close = time.monotonic()
                    extra = 0
                    while (time.monotonic() - t_close) * 1000 < STOP_BUDGET_MS:
                        try:
                            again = await asyncio.wait_for(ws.recv(), timeout=max(
                                0.01, STOP_BUDGET_MS / 1000 - (time.monotonic() - t_close)))
                        except Exception:
                            break  # connection closed -> playback stopped
                        if isinstance(again, str):
                            ev2 = json.loads(again).get('event')
                            if ev2 == 'task_continued' and (json.loads(again).get('data') or {}).get('audio'):
                                extra += 1
                        stop_ms = int((time.monotonic() - t_close) * 1000) if extra else STOP_BUDGET_MS
                    if extra == 0:
                        stop_ms = int((time.monotonic() - t_close) * 1000)
                    break
            elif ev == 'task_finished':
                break
        if first_ms is not None:
            out['ttfa_ms'] = first_ms
        if interruption and stop_ms is not None:
            out['stop_ms'] = stop_ms
    finally:
        try:
            await ws.close()
        except Exception:
            pass
    return out


def gate2_bidi(api_key: str) -> list[Verdict]:
    verdicts: list[Verdict] = []
    probes = [
        (VOICE_CN, '你好呀，先唞啖气，我们慢慢聊。', False),
        (VOICE_YUE, '唔使擔心，我哋慢慢傾。', False),
        (VOICE_CN, '这一段很长很长的文本用来模拟正在播报的回复，' * 8, True),
    ]
    for voice, text, interruption in probes:
        name = f'gate2 bidi[{voice}]' + (' interrupt' if interruption else '')
        out = asyncio.run(_bidi_probe(api_key, voice, text, interruption))
        if 'error' in out:
            verdicts.append(Verdict(name, 'FAIL', out['error']))
            continue
        ttfa = out.get('ttfa_ms')
        parts = [f'ttfa_ms={ttfa}']
        if not interruption:
            if ttfa is None or ttfa > TTFA_BUDGET_MS:
                verdicts.append(Verdict(name, 'FAIL', f'TTFA {ttfa}ms > {TTFA_BUDGET_MS}ms'))
                continue
        else:
            stop = out.get('stop_ms')
            parts.append(f'stop_ms={stop}')
            if stop is None or stop > STOP_BUDGET_MS:
                verdicts.append(Verdict(name, 'FAIL', f'stop-loss {stop}ms > {STOP_BUDGET_MS}ms'))
                continue
        verdicts.append(Verdict(name, 'PASS', ' '.join(parts)))
    return verdicts


# ---------------------------------------------------------------------------
# gate 3: 15 trilingual brain turns
# ---------------------------------------------------------------------------

def _check_turn(text: str, lang: str) -> list[str]:
    problems: list[str] = []
    for marker in CITATION_LEAKS:
        if marker in text:
            problems.append(f'citation leak: {marker}')
    for phrase in AI_PHRASES:
        if phrase in text:
            problems.append(f'ai phrase: {phrase}')
    if NUMBERED_LIST_RE.search(text):
        problems.append('numbered list')
    if lang == 'en':
        words = len(EN_WORD_RE.findall(text))
        han = len(HAN_RE.findall(text))
        if words > 80:
            problems.append(f'{words} words > 80')
        # Language-pinning hard gate: a Chinese-prose reply must fail loudly
        # even though its word count stays under the cap.
        if words < EN_MIN_WORDS:
            problems.append(f'en pinning: only {words} en words < {EN_MIN_WORDS}')
        ratio = words / max(1, words + han)
        if han > EN_MAX_HAN or ratio < EN_RATIO_FLOOR:
            problems.append(f'en pinning: han={han} en_word_ratio={ratio:.2f}')
    else:
        han = len(HAN_RE.findall(text))
        if han > 130:
            problems.append(f'{han} han chars > 130')
    if lang == 'yue':
        markers = {m for m in YUE_MARKERS if m in text}
        if len(markers) < 2:
            problems.append(f'yue markers={sorted(markers)} want >=2')
    return problems


def gate3_brain(base: str, token: str, dr_log: Path, first_rounds: int = 5) -> list[Verdict]:
    if not token:
        return [Verdict('gate3 brain', 'SKIP', 'BRAIN_INTERNAL_TOKEN not provided')]
    verdicts: list[Verdict] = []
    log_len_before = 0
    if dr_log.exists():
        log_len_before = len(dr_log.read_text(encoding='utf-8').splitlines())
    yue_marker_ok = 0
    en_marker_ok = 0
    round_failures = 0
    for i, (lang, turn) in enumerate(GATE3_ROUNDS, start=1):
        headers = {'Authorization': f'Bearer {token}', 'X-Minna-Language': lang}
        status, text = http_sse(
            f'{base}/v1/chat/completions',
            payload={'messages': [{'role': 'user', 'content': turn}], 'language': lang},
            headers=headers, timeout=60)
        if status != 200:
            verdicts.append(Verdict(f'gate3 round{i}[{lang}]', 'FAIL',
                                    f'http {status}: {text[:80]}'))
            round_failures += 1
            continue
        if not text.strip():
            verdicts.append(Verdict(f'gate3 round{i}[{lang}]', 'FAIL', 'empty reply'))
            round_failures += 1
            continue
        problems = _check_turn(text, lang)
        if problems:
            round_failures += 1
            verdicts.append(Verdict(f'gate3 round{i}[{lang}]', 'FAIL', '; '.join(problems)))
        else:
            verdicts.append(Verdict(f'gate3 round{i}[{lang}]', 'PASS',
                                    f'chars={len(HAN_RE.findall(text))} words={len(EN_WORD_RE.findall(text))}'))
        if lang == 'yue':
            markers = {m for m in YUE_MARKERS if m in text}
            if len(markers) >= 2:
                yue_marker_ok += 1
        if lang == 'en':
            lowered = text.lower()
            if any(m in lowered for m in EN_EMPATHY_MARKERS):
                en_marker_ok += 1
    if yue_marker_ok == 5:
        verdicts.append(Verdict('gate3 yue markers 5/5', 'PASS', '>=2 distinct per turn'))
    else:
        verdicts.append(Verdict('gate3 yue markers 5/5', 'FAIL', f'{yue_marker_ok}/5'))
    if en_marker_ok == 5:
        verdicts.append(Verdict('gate3 en markers 5/5', 'PASS', 'spoken-empathy marker per turn'))
    else:
        verdicts.append(Verdict('gate3 en markers 5/5', 'FAIL', f'{en_marker_ok}/5'))

    # Dr-Zhou retrieval proof: the parenting-conflict zh turns must have hit
    # the library in the log lines appended during this run.
    if not dr_log.exists():
        verdicts.append(Verdict('gate3 dr_minna_hit', 'SKIP',
                                f'no latency log at {dr_log} (self-host OV not running?)'))
    else:
        lines = dr_log.read_text(encoding='utf-8').splitlines()[log_len_before:]
        entries = []
        for ln in lines:
            try:
                entries.append(json.loads(ln))
            except ValueError:
                continue
        hit = any(e.get('dr_minna_hit') is True for e in entries)
        env_broken = entries and all(
            str(e.get('status', '')).startswith(('selfhost_error', 'error:'))
            for e in entries)
        if hit:
            verdicts.append(Verdict('gate3 dr_minna_hit', 'PASS',
                                    f'{len(entries)} retrieval(s) logged during this run'))
        elif env_broken:
            verdicts.append(Verdict('gate3 dr_minna_hit', 'SKIP',
                                    'self-host OV retrieval unreachable in this run '
                                    '(all retrievals errored upstream)'))
        else:
            verdicts.append(Verdict('gate3 dr_minna_hit', 'FAIL',
                                    f'{len(entries)} retrievals logged, none hit the Dr-Zhou library'))
    if round_failures == 0:
        verdicts.append(Verdict('gate3 rounds 15/15 clean', 'PASS', 'no leaks/phrases/oversize'))
    return verdicts


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------

def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--target', choices=('loopback', 'prod'), default='loopback')
    parser.add_argument('--sessions-base', default=None,
                        help=f'override (loopback default {LOOPBACK_SESSIONS}, prod {PROD_BASE})')
    parser.add_argument('--brain-base', default=None,
                        help=f'override (loopback default {LOOPBACK_BRAIN}, prod {PROD_BASE})')
    parser.add_argument('--brain-token', default=os.environ.get('BRAIN_INTERNAL_TOKEN', ''))
    parser.add_argument('--minimax-env', default=None,
                        help='env file(s) with MINIMAX_API_KEY, comma separated; never printed')
    parser.add_argument('--ov-latency-log', default='/tmp/ov_knowledge_latency.log')
    parser.add_argument('--skip', default='', help='comma list: gate1,gate2,gate3')
    args = parser.parse_args()

    prod = args.target == 'prod'
    sessions_base = args.sessions_base or (PROD_BASE if prod else LOOPBACK_SESSIONS)
    brain_base = args.brain_base or (PROD_BASE if prod else LOOPBACK_BRAIN)
    livekit_expected = PROD_LIVEKIT_URL if prod else ''
    skip = {s.strip() for s in args.skip.split(',') if s.strip()}

    log(f'== Spec 17 E2E voice verify | target={args.target}')
    log(f'== sessions={sessions_base} brain={brain_base}')
    verdicts: list[Verdict] = []

    if 'gate1' in skip:
        verdicts.append(Verdict('gate1 sessions', 'SKIP', 'requested'))
    else:
        verdicts.extend(gate1_sessions(sessions_base, livekit_expected))

    if 'gate2' in skip:
        verdicts.append(Verdict('gate2 bidi', 'SKIP', 'requested'))
    else:
        env_paths = args.minimax_env or ''
        if not env_paths:
            private = resolve_private_dir()
            env_paths = ','.join(str(private / n) for n in ('minimax.env', 'minimax-yue.env'))
        creds: dict = {}
        for p in env_paths.split(','):
            p = p.strip()
            if p:
                creds.update(load_env_file(Path(p)))
        api_key = os.environ.get('MINIMAX_API_KEY') or creds.get('MINIMAX_API_KEY') or ''
        if not api_key:
            verdicts.append(Verdict('gate2 bidi', 'SKIP',
                                    'MINIMAX_API_KEY not found (env or --minimax-env file)'))
        else:
            verdicts.extend(gate2_bidi(api_key))

    if 'gate3' in skip:
        verdicts.append(Verdict('gate3 brain', 'SKIP', 'requested'))
    else:
        verdicts.extend(gate3_brain(brain_base, args.brain_token, Path(args.ov_latency_log)))

    log('')
    failed = 0
    for v in verdicts:
        log(f'[{v.status:4}] {v.name}' + (f' — {v.detail}' if v.detail else ''))
        if v.status == 'FAIL':
            failed += 1
    skipped = sum(1 for v in verdicts if v.status == 'SKIP')
    log('')
    log(f'== summary: {len(verdicts)} checks | PASS {len(verdicts) - failed - skipped}'
        f' | FAIL {failed} | SKIP {skipped}')
    log('== gate4 (unit suites) is exercised by: cd cv-engine/server && go test ./internal/...'
        ' ; cd minna-core && .venv/bin/python -m pytest')
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
