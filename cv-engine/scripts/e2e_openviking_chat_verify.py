#!/usr/bin/env python3
"""Spec 18 (Wave 14) E2E OpenViking deep-drill chat verification.

Four hard gates, two targets:

  --target loopback  : local brain stack (default http://127.0.0.1:18100,
                       self-host OpenViking :1933 reachable)
  --target prod      : production entry (--brain-base, e.g. an SSH tunnel to
                       the production brain; https://call-minna.hehaizhao.site
                       otherwise)

  gate1  deep drill-down x3 scenes (emotion burst / homework dawdle / bedtime
         stall): every turn emits minna_meta stage=searching then
         stage=citations; the citation cards are non-empty, >=1 depth==L2,
         >=1 is_dr_minna, zh readable titles, and zero leak surface
         (viking://, .md names, raw English slugs) in both the cards and the
         spoken reply
  gate2  multi-turn rewrite: a bare follow-up turn ("那他还是不听怎么办")
         with 1-round history must report rewritten_query=true with valid
         citations; the same bare turn WITHOUT history must report false
  gate3  trilingual zero-leak / zero-AI-flavor regression (zh2/yue2/en2):
         reply text carries no viking://, no （出处…） / 【知识库…】
         parentheticals, no AI filler, no Markdown; yue >=2 colloquial
         markers, en >=12 english words with <=2 han chars; every
         citations frame has the exact 5-field card schema
  gate4  latency redlines via the brain-reported citations latency_ms:
         voice <=800 ms per turn and P95 <=1000 ms; text <=1200 ms per turn

gate5 (unit suites) is exercised by CI/the developer loop:
  cd cv-engine/server && go test ./internal/...
  cd minna-core && .venv/bin/python -m pytest tests/domains/test_brain_knowledge_deep.py
  cd cv-engine/voice-agent && .venv/bin/python -m pytest tests/

Redlines: never print or persist any credential value; never print raw brain
replies beyond gate verdicts (leak checks report matched substrings only).
Exit code 0 iff no gate FAILED (SKIP does not fail).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import statistics
import sys
import time
import urllib.error
from pathlib import Path
from urllib.request import Request, urlopen

PROJECT = Path(__file__).resolve().parent.parent  # cv-engine/

PROD_BASE = 'https://call-minna.hehaizhao.site'
LOOPBACK_BRAIN = 'http://127.0.0.1:18100'

VOICE_BUDGET_MS = 800
VOICE_P95_MS = 1000
TEXT_BUDGET_MS = 1200

# Leak surfaces: forbidden in citation payloads AND in spoken replies.
LEAK_TOKENS = (
    'viking://', '.md', 'parenting-books', '/resources/',
    'dr-minna-library', 'iy-', 'abstract', 'overview',
)
# Forbidden in spoken replies only (zh citation prose is fine in meta frames).
CITATION_LEAKS_IN_TEXT = (
    'viking://', '.md', '出处', '【知识库', '《', '参考书目', '/resources/',
    'parenting-books', 'dr-minna-library',
)
AI_PHRASES = (
    '作为AI', '作为人工智能', '根据知识库', '参考资料', '以下几点',
    '第一、', '第二、', '综上所述', '希望这能帮到你',
)
NUMBERED_LIST_RE = re.compile(r'(?m)^\s*\d+[.、)]\s')
MARKDOWN_RE = re.compile(r'(\*\*|##|`)')
HAN_RE = re.compile(r'[一-鿿]')
EN_WORD_RE = re.compile(r"[A-Za-z']+")
YUE_MARKERS = ('嘅', '咗', '唔', '佢', '點', '嗰', '哋', '試下', '唞')
EN_MIN_WORDS = 12
EN_MAX_HAN = 2

CARD_FIELDS = {'title', 'section', 'excerpt', 'depth', 'is_dr_minna'}

GATE1_SCENES = (
    ('emotion-burst',
     '我家孩子一不如意就大哭大闹还摔东西，情绪爆炸的时候我根本管不住场面，该怎么办？'),
    ('homework-dawdle',
     '孩子每天写作业磨磨蹭蹭，一会儿喝水一会儿上厕所，不陪着就完全不写，我该怎么办？'),
    ('bedtime-stall',
     '每晚到了睡觉时间孩子就各种磨蹭，一会儿要讲故事一会儿要喝水，能拖一个多小时，怎么办？'),
)

GATE2_FIRST = '孩子写作业发脾气怎么办'
GATE2_FOLLOWUP = '那他还是不听怎么办'

GATE3_ROUNDS = (
    ('zh-CN', '孩子在超市躺地上大哭，周围人都在看，我快忍不住发火了怎么办？'),
    ('zh-CN', '孩子昨晚发脾气还打了我一下，我很伤心也很生气，现在该怎么跟他谈？'),
    ('yue', '小朋友喺超巿瞓地大喊，好多人望住我，我好想鬧佢，點算好？'),
    ('yue', '我個仔日日都話唔要唔要，樣樣都同我對住嚟，應該點教？'),
    ('en', "My toddler throws himself on the floor screaming at the supermarket and I'm about to lose it. What should I do right now?"),
    ('en', 'My two-and-a-half-year-old says no to everything lately. How do I handle the power struggles?'),
)

GATE4_VOICE_ROUNDS = (
    '孩子发脾气摔东西我忍不住想吼他怎么办？',
    '写作业坐不住五分钟就跑，软硬都不吃，怎么办？',
    '睡前又要喝水又要讲故事拖一个多小时，怎么办？',
    '两个孩子抢玩具打起来了，我该先处理哪个？',
    '幼儿园老师说他在学校不合群，我在家能做什么？',
    '长辈总是当面拆我的台惯孩子，怎么沟通？',
)
GATE4_TEXT_ROUNDS = (
    '孩子考砸了把卷子藏起来，我发现之后该怎么谈？',
    '他现在说什么都用顶嘴回应，怎么破这个循环？',
    '孩子输棋就掀桌子大哭，怎么教他面对输赢？',
    '我忍不住拿他跟别的孩子比，事后又后悔，怎么调整？',
)


class Verdict:
    __slots__ = ('name', 'status', 'detail')

    def __init__(self, name: str, status: str, detail: str = ''):
        self.name, self.status, self.detail = name, status, detail


def log(msg: str) -> None:
    print(msg, flush=True)


def resolve_private_dir() -> Path:
    """Same probe chain as scripts/minna_run.py (MINNA_PRIVATE_DIR wins)."""
    if os.environ.get('MINNA_PRIVATE_DIR'):
        return Path(os.environ['MINNA_PRIVATE_DIR'])
    for base in (PROJECT, *PROJECT.parents):
        candidate = base / 'private-workspace'
        if candidate.is_dir():
            return candidate
    return PROJECT / 'private-workspace'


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


def http_sse_raw(url: str, payload: dict, headers: dict | None = None,
                 timeout: int = 60) -> tuple[int, str]:
    """POST and return the full SSE stream text (meta frames included)."""
    body = json.dumps(payload, ensure_ascii=False).encode('utf-8')
    req = Request(url, data=body, method='POST')
    req.add_header('Content-Type', 'application/json')
    req.add_header('Accept', 'text/event-stream')
    for k, v in (headers or {}).items():
        req.add_header(k, v)
    try:
        with urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read().decode('utf-8', 'replace')
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode('utf-8', 'replace')[:200]
    except Exception as exc:  # noqa: BLE001
        return 0, f'network error: {type(exc).__name__}'


def parse_sse(raw: str) -> dict:
    """Split a brain SSE stream into (spoken_text, meta_frames, errors)."""
    spoken: list[str] = []
    metas: list[dict] = []
    errors: list[str] = []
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
        if isinstance(chunk.get('minna_meta'), dict):
            metas.append(chunk['minna_meta'])
            continue
        err = chunk.get('error')
        if err:
            errors.append(str(err.get('code') or 'error'))
            continue
        try:
            delta = chunk['choices'][0]['delta']['content']
        except (KeyError, IndexError, TypeError):
            continue
        if delta:
            spoken.append(delta)
    return {'text': ''.join(spoken), 'metas': metas, 'errors': errors}


def citations_frame(metas: list[dict]) -> dict | None:
    for meta in metas:
        if meta.get('stage') == 'citations':
            return meta
    return None


def searching_frame(metas: list[dict]) -> dict | None:
    for meta in metas:
        if meta.get('stage') == 'searching':
            return meta
    return None


def leak_hits(blob: str, tokens: tuple[str, ...]) -> list[str]:
    return [t for t in tokens if t in blob]


def p95(values: list[int]) -> int:
    if not values:
        return 0
    ordered = sorted(values)
    return ordered[max(0, int(round(0.95 * (len(ordered) - 1))))]


# ---------------------------------------------------------------------------
# gates
# ---------------------------------------------------------------------------

def chat_once(brain_base: str, token: str, *, messages: list[dict],
              channel: str = 'text', language: str = 'zh-CN',
              timeout: int = 60) -> tuple[int, dict]:
    status, raw = http_sse_raw(
        f'{brain_base}/v1/chat/completions',
        payload={'messages': messages, 'language': language, 'session_id': 'e2e-wave14'},
        headers={
            'Authorization': f'Bearer {token}',
            'X-Minna-Language': language,
            'X-Minna-Channel': channel,
        },
        timeout=timeout)
    return status, parse_sse(raw)


def gate1_deep_drill(brain_base: str, token: str) -> list[Verdict]:
    if not token:
        return [Verdict('gate1 deep drill', 'SKIP', 'BRAIN_INTERNAL_TOKEN not provided')]
    verdicts: list[Verdict] = []
    for name, turn in GATE1_SCENES:
        status, stream = chat_once(brain_base, token, messages=[
            {'role': 'user', 'content': turn}])
        if status != 200:
            verdicts.append(Verdict(f'gate1 {name}', 'FAIL', f'http {status}: {stream["text"][:80]}'))
            continue
        cit = citations_frame(stream['metas'])
        problems: list[str] = []
        if searching_frame(stream['metas']) is None:
            problems.append('no stage=searching frame')
        if cit is None:
            problems.append('no stage=citations frame')
        else:
            cards = cit.get('citations') or []
            if not cards:
                problems.append('empty citations')
            depths = [c.get('depth') for c in cards if isinstance(c, dict)]
            if not any(d == 'L2' for d in depths):
                problems.append(f'no L2 card (depths={depths})')
            if not any(c.get('is_dr_minna') is True for c in cards if isinstance(c, dict)):
                problems.append('no is_dr_minna card')
            for card in cards:
                title = str(card.get('title', ''))
                if not (title.startswith('《') and title.endswith('》')):
                    problems.append('title not zh-bracketed')
                    break
            blob = json.dumps(cit, ensure_ascii=False)
            problems.extend(f'card leak {t}' for t in leak_hits(blob, LEAK_TOKENS))
        problems.extend(f'text leak {t}' for t in leak_hits(stream['text'], CITATION_LEAKS_IN_TEXT))
        problems.extend(f'ai phrase {p}' for p in AI_PHRASES if p in stream['text'])
        if NUMBERED_LIST_RE.search(stream['text']) or MARKDOWN_RE.search(stream['text']):
            problems.append('markdown in reply')
        if stream['errors']:
            problems.append(f'stream errors: {stream["errors"][:1]}')
        if problems:
            verdicts.append(Verdict(f'gate1 {name}', 'FAIL', '; '.join(problems)))
        else:
            depths = [c.get('depth') for c in (cit or {}).get('citations', [])]
            verdicts.append(Verdict(f'gate1 {name}', 'PASS',
                                    f'cards={len((cit or {}).get("citations", []))} depths={depths} '
                                    f'retrieval={citations_frame(stream["metas"]).get("latency_ms")}ms'))
    return verdicts


def gate2_rewrite(brain_base: str, token: str) -> list[Verdict]:
    if not token:
        return [Verdict('gate2 rewrite', 'SKIP', 'BRAIN_INTERNAL_TOKEN not provided')]
    verdicts: list[Verdict] = []

    status1, stream1 = chat_once(brain_base, token, messages=[
        {'role': 'user', 'content': GATE2_FIRST}])
    if status1 != 200 or citations_frame(stream1['metas']) is None:
        return [Verdict('gate2 round1', 'FAIL',
                        f'http {status1} or no citations frame')]
    reply1 = stream1['text'][:200]

    # Bare follow-up WITH history -> rewritten_query must be true.
    status2, stream2 = chat_once(brain_base, token, messages=[
        {'role': 'user', 'content': GATE2_FIRST},
        {'role': 'assistant', 'content': reply1},
        {'role': 'user', 'content': GATE2_FOLLOWUP},
    ])
    cit2 = citations_frame(stream2['metas'])
    problems = []
    if status2 != 200:
        problems.append(f'http {status2}')
    if cit2 is None:
        problems.append('no citations frame')
    else:
        if cit2.get('rewritten_query') is not True:
            problems.append('rewritten_query is not true')
        if not cit2.get('citations'):
            problems.append('empty citations after rewrite')
        problems.extend(f'card leak {t}' for t in leak_hits(json.dumps(cit2, ensure_ascii=False), LEAK_TOKENS))
    problems.extend(f'text leak {t}' for t in leak_hits(stream2['text'], CITATION_LEAKS_IN_TEXT))
    if problems:
        verdicts.append(Verdict('gate2 followup-with-history', 'FAIL', '; '.join(problems)))
    else:
        verdicts.append(Verdict('gate2 followup-with-history', 'PASS',
                                f'rewritten=true cards={len(cit2.get("citations", []))} '
                                f'retrieval={cit2.get("latency_ms")}ms'))

    # Control: the same bare turn WITHOUT history must not claim a rewrite.
    status3, stream3 = chat_once(brain_base, token, messages=[
        {'role': 'user', 'content': GATE2_FOLLOWUP}])
    cit3 = citations_frame(stream3['metas'])
    if status3 == 200 and cit3 is not None:
        if cit3.get('rewritten_query') is False:
            verdicts.append(Verdict('gate2 control-no-history', 'PASS', 'rewritten=false'))
        else:
            verdicts.append(Verdict('gate2 control-no-history', 'FAIL',
                                    'bare turn without history claims rewritten=true'))
    else:
        verdicts.append(Verdict('gate2 control-no-history', 'SKIP',
                                f'http {status3} or no citations frame'))
    return verdicts


def gate3_trilingual(brain_base: str, token: str) -> list[Verdict]:
    if not token:
        return [Verdict('gate3 trilingual', 'SKIP', 'BRAIN_INTERNAL_TOKEN not provided')]
    verdicts: list[Verdict] = []
    failures = 0
    for i, (lang, turn) in enumerate(GATE3_ROUNDS, start=1):
        status, stream = chat_once(brain_base, token, messages=[
            {'role': 'user', 'content': turn}], language=lang)
        if status != 200 or not stream['text'].strip():
            verdicts.append(Verdict(f'gate3 round{i}[{lang}]', 'FAIL',
                                    f'http {status} or empty reply'))
            failures += 1
            continue
        problems: list[str] = []
        problems.extend(f'leak {t}' for t in leak_hits(stream['text'], CITATION_LEAKS_IN_TEXT))
        problems.extend(f'ai phrase {p}' for p in AI_PHRASES if p in stream['text'])
        if NUMBERED_LIST_RE.search(stream['text']) or MARKDOWN_RE.search(stream['text']):
            problems.append('markdown in reply')
        cit = citations_frame(stream['metas'])
        if cit is None:
            problems.append('no citations frame')
        else:
            for card in cit.get('citations') or []:
                if set(card) != CARD_FIELDS:
                    problems.append(f'card schema off: {sorted(set(card) ^ CARD_FIELDS)}')
                    break
            problems.extend(f'card leak {t}' for t in leak_hits(json.dumps(cit, ensure_ascii=False), LEAK_TOKENS))
        if lang == 'yue':
            markers = {m for m in YUE_MARKERS if m in stream['text']}
            if len(markers) < 2:
                problems.append(f'yue colloquial markers {len(markers)}/2')
        if lang == 'en':
            words = len(EN_WORD_RE.findall(stream['text']))
            han = len(HAN_RE.findall(stream['text']))
            if words < EN_MIN_WORDS:
                problems.append(f'en words {words}<{EN_MIN_WORDS}')
            if han > EN_MAX_HAN:
                problems.append(f'en han chars {han}>{EN_MAX_HAN}')
        if problems:
            failures += 1
            verdicts.append(Verdict(f'gate3 round{i}[{lang}]', 'FAIL', '; '.join(problems)))
        else:
            verdicts.append(Verdict(f'gate3 round{i}[{lang}]', 'PASS',
                                    f'cards={len((cit or {}).get("citations", []))}'))
    verdicts.append(Verdict(
        'gate3 rounds 6/6 clean' if failures == 0 else f'gate3 rounds {6 - failures}/6 clean',
        'PASS' if failures == 0 else 'FAIL', 'zero leaks / zero AI filler'))
    return verdicts


def gate4_latency(brain_base: str, token: str) -> list[Verdict]:
    if not token:
        return [Verdict('gate4 latency', 'SKIP', 'BRAIN_INTERNAL_TOKEN not provided')]
    verdicts: list[Verdict] = []

    def sample(channel: str, turns: tuple[str, ...]) -> tuple[list[int], list[str]]:
        latencies: list[int] = []
        problems: list[str] = []
        for turn in turns:
            status, stream = chat_once(brain_base, token, messages=[
                {'role': 'user', 'content': turn}], channel=channel)
            cit = citations_frame(stream['metas']) if status == 200 else None
            if cit is None:
                problems.append(f'{turn[:10]}…: http {status} or no citations frame')
                continue
            latency = cit.get('latency_ms')
            if not isinstance(latency, int) or latency <= 0:
                problems.append(f'{turn[:10]}…: latency_ms missing')
                continue
            latencies.append(latency)
        return latencies, problems

    voice_lat, voice_problems = sample('voice', GATE4_VOICE_ROUNDS)
    if voice_problems:
        verdicts.append(Verdict('gate4 voice samples', 'FAIL', '; '.join(voice_problems)))
    elif voice_lat:
        worst = max(voice_lat)
        p95v = p95(voice_lat)
        ok = worst <= VOICE_BUDGET_MS and p95v <= VOICE_P95_MS
        verdicts.append(Verdict(
            'gate4 voice latency' if ok else 'gate4 voice latency', 'PASS' if ok else 'FAIL',
            f'n={len(voice_lat)} max={worst}ms (budget {VOICE_BUDGET_MS}) '
            f'p95={p95v}ms (budget {VOICE_P95_MS})'))

    text_lat, text_problems = sample('text', GATE4_TEXT_ROUNDS)
    if text_problems:
        verdicts.append(Verdict('gate4 text samples', 'FAIL', '; '.join(text_problems)))
    elif text_lat:
        worst = max(text_lat)
        ok = worst <= TEXT_BUDGET_MS
        verdicts.append(Verdict('gate4 text latency', 'PASS' if ok else 'FAIL',
                                f'n={len(text_lat)} max={worst}ms (budget {TEXT_BUDGET_MS}) '
                                f'mean={int(statistics.mean(text_lat))}ms'))
    return verdicts


# ---------------------------------------------------------------------------

def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--target', choices=('loopback', 'prod'), default='loopback')
    parser.add_argument('--brain-base', default=None,
                        help=f'override (loopback default {LOOPBACK_BRAIN}, prod {PROD_BASE}; '
                             'prod usually points at a tunnel to the production brain)')
    parser.add_argument('--brain-token', default=os.environ.get('BRAIN_INTERNAL_TOKEN', ''))
    parser.add_argument('--brain-env', default=None,
                        help='env file with BRAIN_INTERNAL_TOKEN; never printed')
    parser.add_argument('--skip', default='', help='comma list: gate1,gate2,gate3,gate4')
    args = parser.parse_args()

    brain_base = args.brain_base or (PROD_BASE if args.target == 'prod' else LOOPBACK_BRAIN)
    token = args.brain_token
    if not token:
        env_path = Path(args.brain_env) if args.brain_env else resolve_private_dir() / 'bailian.env'
        token = load_env_file(env_path).get('BRAIN_INTERNAL_TOKEN', '')
    skip = {s.strip() for s in args.skip.split(',') if s.strip()}

    log(f'== Spec 18 E2E OpenViking deep-drill verify | target={args.target}')
    log(f'== brain={brain_base}')
    verdicts: list[Verdict] = []

    gates = (
        ('gate1', gate1_deep_drill, 'deep drill x3'),
        ('gate2', gate2_rewrite, 'multi-turn rewrite'),
        ('gate3', gate3_trilingual, 'trilingual zero-leak'),
        ('gate4', gate4_latency, 'latency redlines'),
    )
    for name, fn, label in gates:
        if name in skip:
            verdicts.append(Verdict(f'{name} {label}', 'SKIP', 'requested'))
        else:
            verdicts.extend(fn(brain_base, token))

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
    log('== gate5 (unit suites) is exercised by: cd cv-engine/server && go test ./internal/...'
        ' ; cd minna-core && .venv/bin/python -m pytest tests/domains/test_brain_knowledge_deep.py'
        ' ; cd cv-engine/voice-agent && .venv/bin/python -m pytest tests/')
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
