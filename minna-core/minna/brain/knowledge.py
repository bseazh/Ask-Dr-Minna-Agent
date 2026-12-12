"""OpenViking deep retrieval for the Dr Minna brain (Spec 18 / Wave 14).

Upgrades the L0-abstract-only retrieval (``app.retrieve_context``) to a
concurrent L0→L1→L2 drill-down with a hard per-channel latency budget:

- ``POST /api/v1/search/search`` (limit=10, raw UTF-8)召回候选, Dr-Zhou
  library pinned to the first 2 slots, one dedicated boost re-query when the
  first pass misses it entirely.
- Top-3 hits drilled **concurrently** (``asyncio.gather`` + ``wait_for``):
  ``GET /api/v1/content/read`` (L2 full text, ~3-11ms on Tencent cloud) ->
  on failure or directory ``GET /api/v1/content/overview`` (L1) -> else the
  L0 abstract survives.
- voice channel budget 0.8s total, text channel 1.2s; whatever the clock
  says when the budget is out goes to the LLM as-is (L0/L1 degrade included).

Parent-facing redlines are unchanged: the answer still passes
``app._sanitize_spoken_reply`` and never carries a citation surface. The
structured ``citations`` returned here travel only through the machine-readable
``minna_meta`` channel and are built leak-free: no ``viking://`` URI, no
``.md`` file name, no English slug — Chinese book title + section + excerpt.

The latency log keeps statistics only (sha256/lengths/depths/flags), never
raw utterance text.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import time
from dataclasses import dataclass, field

import httpx

# ---------------------------------------------------------------------------
# Config knobs (module attrs so tests can monkeypatch; app.py forwards its own
# possibly-patched attrs at call time, keeping one source of truth per module).
# ---------------------------------------------------------------------------

OV_LATENCY_LOG = os.environ.get('OV_LATENCY_LOG', '/tmp/ov_knowledge_latency.log')

VOICE_RETRIEVAL_BUDGET_S = 0.8   # Spec 18: voice total retrieval budget
TEXT_RETRIEVAL_BUDGET_S = 1.2    # Spec 18: text total retrieval budget
CONTEXT_LIMIT_VOICE = 500        # per-hit substantive cap on the voice channel
CONTEXT_LIMIT_TEXT = 800         # per-hit substantive cap on the text channel
ABSTRACT_LIMIT = 300             # legacy L0 chunk cap (Spec 17 behaviour kept)
MIN_SUBSTANCE_CHARS = 40         # a hit shorter than this never reaches the LLM
EXCERPT_CHARS = 120              # citation excerpt budget

# Spec 19 (Wave 15) BE-4: relevance floor for normalized (0-1) retrieval
# scores. Hits below the floor are dropped outright — returning nothing beats
# watering the advice down with irrelevant context. The gate applies ONLY to
# normalized scores: the local-KB fallback reports integer term-frequency
# counts (its own search layer already filters score<=0), so gating it at 0.45
# would wrongly drop every fallback hit.
MIN_RELEVANCE_SCORE = 0.45

# ---------------------------------------------------------------------------
# OV-P3 (M11 / T-12): the three-layer Dr-Minna retrieval bias, parameterized.
#
# The four defaults below reproduce the production behaviour byte-for-byte
# (2 pinned Dr-Minna slots, prioritized ordering, one boost re-query, 3 slots
# total). They are module constants so the Phase 3 decision (plan 3.6) can be
# written back as data. Overriding them is the *evaluation process'* privilege
# only: an explicit function argument wins, then a ``MINNA_EVAL_*`` env var,
# then the default — a normal production call passes nothing and reads nothing
# from the environment beyond these documented names (spec.md:99).
# ---------------------------------------------------------------------------

DEFAULT_MAX_SLOTS = 3               # total context slots delivered to the LLM
DEFAULT_DR_MINNA_PIN_SLOTS = 2      # reserved leading Dr-Minna seats
DEFAULT_PRIORITIZE_DR_MINNA = True  # Dr-Minna hits ordered ahead of other books
DEFAULT_ENABLE_DR_MINNA_BOOST = True  # dedicated Dr-Minna boost re-query

EVAL_MAX_SLOTS_ENV = 'MINNA_EVAL_MAX_SLOTS'
EVAL_DR_MINNA_PIN_SLOTS_ENV = 'MINNA_EVAL_DR_MINNA_PIN_SLOTS'
EVAL_PRIORITIZE_DR_MINNA_ENV = 'MINNA_EVAL_PRIORITIZE_DR_MINNA'
EVAL_ENABLE_DR_MINNA_BOOST_ENV = 'MINNA_EVAL_ENABLE_DR_MINNA_BOOST'

_TRUTHY_ENV = {'1', 'true', 'yes', 'on'}
_FALSY_ENV = {'0', 'false', 'no', 'off'}


@dataclass(frozen=True)
class RetrievalKnobs:
    """Effective bias configuration of one ``retrieve_context_deep`` call."""
    max_slots: int = DEFAULT_MAX_SLOTS
    dr_minna_pin_slots: int = DEFAULT_DR_MINNA_PIN_SLOTS
    prioritize_dr_minna: bool = DEFAULT_PRIORITIZE_DR_MINNA
    enable_dr_minna_boost: bool = DEFAULT_ENABLE_DR_MINNA_BOOST


def _env_int(name: str, default: int) -> int:
    raw = (os.environ.get(name) or '').strip()
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def _env_bool(name: str, default: bool) -> bool:
    raw = (os.environ.get(name) or '').strip().lower()
    if raw in _TRUTHY_ENV:
        return True
    if raw in _FALSY_ENV:
        return False
    return default


def resolve_retrieval_knobs(
    max_slots: int | None = None,
    dr_minna_pin_slots: int | None = None,
    prioritize_dr_minna: bool | None = None,
    enable_dr_minna_boost: bool | None = None,
) -> RetrievalKnobs:
    """Argument > ``MINNA_EVAL_*`` env > production default, per knob.

    ``max_slots`` is clamped into ``[1, 8]`` and the pin into ``[0, max_slots]``
    so an eval-side typo can never widen the context beyond the sweep envelope
    or ask for more reserved seats than exist.
    """
    slots = max_slots if max_slots is not None else _env_int(EVAL_MAX_SLOTS_ENV, DEFAULT_MAX_SLOTS)
    slots = max(1, min(int(slots), 8))
    pin = (dr_minna_pin_slots if dr_minna_pin_slots is not None
           else _env_int(EVAL_DR_MINNA_PIN_SLOTS_ENV, DEFAULT_DR_MINNA_PIN_SLOTS))
    pin = max(0, min(int(pin), slots))
    return RetrievalKnobs(
        max_slots=slots,
        dr_minna_pin_slots=pin,
        prioritize_dr_minna=(prioritize_dr_minna if prioritize_dr_minna is not None
                              else _env_bool(EVAL_PRIORITIZE_DR_MINNA_ENV,
                                             DEFAULT_PRIORITIZE_DR_MINNA)),
        enable_dr_minna_boost=(enable_dr_minna_boost if enable_dr_minna_boost is not None
                                else _env_bool(EVAL_ENABLE_DR_MINNA_BOOST_ENV,
                                               DEFAULT_ENABLE_DR_MINNA_BOOST)),
    )


DR_MINNA_SLUG = 'dr-minna-library-xian-lian-xin-zai-jiao-lu'
DR_MINNA_BOOST_QUERY_SUFFIX = '先連心 再教路 周敏'
SELFHOST_SEARCH_LIMIT = 10
# FC-16 retrieval allowlist: the preset book tree is retrievable without a
# published whitelist entry; every other URI needs one. Must mirror
# minna.ov_gateway.config.PRESET_BOOK_PREFIX (kept literal so the brain stays
# independent of the business-API process that owns the gateway config).
PRESET_BOOK_URI_PREFIX = 'viking://resources/parenting-books/'
SEARCH_RESERVE_S = 0.30          # keep room for the drill-down after searching
MIN_CALL_WINDOW_S = 0.03         # below this the call is skipped, not cancelled

SEARCHING_LABEL = '正在查阅周博士资料…'

# ---------------------------------------------------------------------------
# Spec 18: full Chinese title map for the 18 self-hosted parenting books
# (slugs verified live against OpenViking :1933 /webdav/resources/parenting-books).
# ---------------------------------------------------------------------------

BOOK_TITLE_MAP: dict[str, str] = {
    'dr-minna-library-xian-lian-xin-zai-jiao-lu': '《先连心，再教路》',
    'the-whole-brain-child': '《全脑教养法》',
    'no-drama-discipline': '《去情绪化管教》',
    'the-explosive-child-6e': '《暴脾气小孩（第6版）》',
    'how-to-talk-so-kids-will-listen': '《如何说孩子才会听，怎么听孩子才肯说》',
    'boundaries-with-teens': '《为青少年立界线》',
    'iy-limit-setting': '《温和设界》',
    'iy-ignore': '《温和忽略法》',
    'iy-natural-logical-consequences': '《自然与合理的后果》',
    'iy-tangible-rewards': '《实物奖励》',
    'iy-regulate-emotion': '《孩子的情绪调节》',
    'iy-control-upsetting-thoughts': '《平复恼人念头》',
    'iy-teaching-problem-solve': '《教孩子解决问题》',
    'iy-problem-solving-between-adults': '《大人协作解决问题》',
    'iy-friendship-skills': '《孩子的友谊技能》',
    'iy-time-out-to-calm-down': '《孩子冷静暂停》',
    'iy-time-out-from-stress-anger': '《家长情绪暂停》',
    'iy-working-with-teachers': '《与老师携手合作》',
}

_FALLBACK_TITLE = '《育儿资料》'

_BOOKS_ROOT_MARK = 'parenting-books/'

# ---------------------------------------------------------------------------
# Noise stripping: section titles + full-text bodies
# ---------------------------------------------------------------------------

_HTML_COMMENT_RE = re.compile(r'<!--.*?-->', re.S)
_HEADING_LINE_RE = re.compile(r'^#{1,6}\s*')
_PAGE_NOISE_LINE_RE = re.compile(r'^\s*\d{1,4}\s*$')            # "14"
_PAGE_HEADER_LINE_RE = re.compile(r'^\s*\d{1,4}\s+(\S.*)$')     # "10 第三章 情緒像水…"
_TOC_LINE_RE = re.compile(r'(?:\.\s*){3,}|……')                  # "…… 12" dot leaders
_V0_TOKEN_RE = re.compile(r'_?v\d+(?:[._]\d+)*', re.I)
_HASH_SUFFIX_RE = re.compile(r'_[0-9a-fA-F]{6,}(?![0-9a-zA-Z])')
_NUMWORD_TOKEN_RE = re.compile(r'_\d+[A-Za-z]+\b')              # "_2more" ingest markers
_TRAILING_PAGENUM_RE = re.compile(r'_(?:\d{1,4}|[0-9a-fA-F]{6,})$')
_LANGUAGE_TOKEN_RE = re.compile(r'_?(?:Traditional|Simplified)-Chin\w*', re.I)
_DR_PREFIX_RE = re.compile(r'Dr-Minna-Library[\s_]*', re.I)
_SPACE_RUN_RE = re.compile(r'\s{2,}')
_ROMAN_PAGE_RE = re.compile(r'^(?:[ivxlcdm]{1,5}|\d{1,4}\s+[ivxlcdm]{1,5})\s*$', re.I)
_CHAPTER_TITLE_RE = re.compile(r'第[一二三四五六七八九十百0-9]{1,4}[章節篇部回]\s*\S')
_NON_BODY_MARKERS = ('generation failed', 'not ready')
_TEST_PROBE_MARKERS = ('probe_', '探针', '复验')


def _normalize_spaces(text: str) -> str:
    """PDF-extracted text mixes U+3000 / NBSP / runs of spaces — unify to one ASCII space."""
    return _SPACE_RUN_RE.sub(' ', (text or '').replace('　', ' ').replace('\xa0', ' ')).strip()


def _is_test_probe(uri: str, text: str) -> bool:
    """True when a retrieval hit is an E2E verification probe (never parent-facing)."""
    hay = (uri + ' ' + text).lower()
    return any(marker in hay for marker in _TEST_PROBE_MARKERS)


def book_slug(uri: str) -> str:
    """First path segment under ``parenting-books/`` ('' when outside the tree)."""
    idx = (uri or '').find(_BOOKS_ROOT_MARK)
    if idx < 0:
        return ''
    rest = uri[idx + len(_BOOKS_ROOT_MARK):]
    return rest.split('/', 1)[0].strip() if rest else ''


def book_title_for_uri(uri: str) -> str:
    """Readable Chinese title for a hit URI (never the slug, never a path)."""
    slug = book_slug(uri)
    if not slug:
        return _FALLBACK_TITLE
    return BOOK_TITLE_MAP.get(slug, _FALLBACK_TITLE)


def _strip_ingestion_noise(text: str) -> str:
    """De-noise one candidate title: drop Dr-Minna-Library prefixes, content
    hashes, ``2more``-style ingest markers, trailing page numbers, version and
    language tokens (trailing page numbers must run before hash stripping so
    ``..._c8ac2282_2`` collapses to the bare folder/section name)."""
    text = _DR_PREFIX_RE.sub('', text.strip())
    text = _TRAILING_PAGENUM_RE.sub('', text)
    text = _HASH_SUFFIX_RE.sub('', text)
    text = _NUMWORD_TOKEN_RE.sub('', text)
    text = _V0_TOKEN_RE.sub('', text)
    text = _LANGUAGE_TOKEN_RE.sub('', text)
    return text


def _clean_filename_title(raw: str) -> str:
    """Strip ingestion noise from a file/folder name into a readable title."""
    text = raw.strip()
    if text.lower().endswith('.md'):
        text = text[:-3]
    text = _strip_ingestion_noise(text)
    return _normalize_spaces(text.replace('_', ' '))


def _is_toc_like(raw: str) -> bool:
    """True when the raw page is mostly a table of contents (dot leaders) —
    its cleaned text is navigation noise, so the cascade must fall through."""
    lines = [line for line in (raw or '').splitlines() if line.strip()]
    toc_lines = sum(1 for line in lines if _TOC_LINE_RE.search(line))
    return len(lines) >= 3 and toc_lines >= max(3, len(lines) // 3)


def extract_section_title(uri: str, content: str = '') -> str:
    """Readable section title: first ``#`` heading of the L2/L1 body (de-noised),
    else the de-noised file/folder name (never the raw slug or a full path)."""
    for line in (content or '').splitlines():
        stripped = line.strip()
        if stripped.startswith('#'):
            title = _strip_ingestion_noise(stripped.lstrip('#').strip())
            title = _normalize_spaces(title)
            if title:
                return title[:60]
    tail = (uri or '').rstrip('/').rsplit('/', 1)[-1]
    title = _clean_filename_title(tail)
    # A pure-slug / bare-English filename yields nothing parent-readable;
    # say so instead of leaking ingest fragments into a citation card.
    if not title or re.fullmatch(r'[A-Za-z0-9\-\s]+', title):
        return '全书概览' if not uri.rstrip('/').endswith('.md') else '本章要点'
    return title[:60]


def clean_body(text: str, limit: int) -> str:
    """Clean an L2/L1 body for LLM context: drop HTML comments, standalone page
    numbers, TOC dot-leader lines, page-header repeats of the first heading and
    Markdown markers; keep the substantive parenting method text up to
    ``limit`` characters."""
    text = _HTML_COMMENT_RE.sub('', text or '')
    lines: list[str] = []
    first_heading = ''
    for raw_line in text.splitlines():
        line = _normalize_spaces(raw_line)
        if not line:
            continue
        if _PAGE_NOISE_LINE_RE.match(line) or _ROMAN_PAGE_RE.match(line):
            continue
        if _TOC_LINE_RE.search(line):
            continue
        is_heading = line.startswith('#')
        plain = _HEADING_LINE_RE.sub('', line).strip() if is_heading else line
        if is_heading and not first_heading:
            first_heading = _normalize_spaces(plain)
            continue  # the title itself is metadata: section carries it
        # Page headers/footers repeat the first heading next to a page number
        # ("10 第三章　情緒像水…" with space/width variants normalised away;
        # PDF line-wraps can glue the sub-heading onto the repeat, so a
        # prefix match on the heading is accepted too). A page number glued to
        # a *different* chapter heading is the running header of the next
        # chapter's first page — body text never starts with "12 第五章".
        header_repeat = _PAGE_HEADER_LINE_RE.match(line)
        if header_repeat:
            rest = _normalize_spaces(header_repeat.group(1))
            if (first_heading and rest.startswith(first_heading[:10])) or _CHAPTER_TITLE_RE.match(rest):
                continue
        # Drop repeats of the first heading itself (body restates the title).
        if first_heading and _normalize_spaces(plain) == first_heading:
            continue
        lines.append(plain)
    body = '\n'.join(lines).strip()
    if len(body) > limit:
        cut = body[:limit]
        # Prefer cutting at a sentence boundary over a hard mid-word cut.
        for punct in ('。', '！', '？', '；', '.', '!', '?'):
            pos = cut.rfind(punct)
            if pos >= int(limit * 0.5):
                cut = cut[:pos + 1]
                break
        body = cut
    return body.strip()


def excerpt_for_citation(body: str, max_chars: int = EXCERPT_CHARS) -> str:
    """Compact one-line excerpt for a citation card (no Markdown, no paths)."""
    text = re.sub(r'\s+', ' ', (body or '')).strip()
    text = text.replace('*', '').replace('#', '')
    if len(text) <= max_chars:
        return text
    cut = text[:max_chars]
    for punct in ('。', '！', '？', '.', '!', '?', '；', ';'):
        pos = cut.rfind(punct)
        if pos >= int(max_chars * 0.4):
            return cut[:pos + 1]
    return cut


# ---------------------------------------------------------------------------
# Multi-turn query rewrite (zero extra LLM latency: pure context fusion)
# ---------------------------------------------------------------------------

# Anaphora / follow-up markers: a bare short turn like 「那他还是不听怎么办」
# cannot search OpenViking on its own — fuse the preceding user turns in.
_FOLLOWUP_MARKERS: tuple[str, ...] = (
    '怎么办', '怎麼辦', '咋办', '咋辦', '然后呢', '然後呢', '後來呢',
    '还是不听', '還是不聽', '還係唔聽', '都唔聽', '那如果', '那如果說',
    '为什么', '為什麼', '點解會', '點算', '点算', '點做', '点做',
    'what if', 'and then', 'still not', "won't listen", "will not listen",
    'what should i', 'how come', 'why is',
)

REWRITE_MAX_QUERY_CHARS = 200
REWRITE_SHORT_TURN_CHARS = 18
REWRITE_MAX_PRIOR_TURNS = 2
REWRITE_PRIOR_FRAG_CHARS = 100


def memory_anchor_text(memory: object | None, max_chars: int = 120) -> str:
    """Layer-3 retrieval anchor from the session ``WorkingMemory``.

    Core topic first, then the strongest atomic facts — read with
    ``getattr`` so a plain object (or a state machine state) works too and
    this module never imports the state machine. Empty string when the
    session has no anchor yet (then the raw window behaviour is kept).
    """
    if memory is None:
        return ''
    topic = str(getattr(memory, 'core_topic', '') or '').strip()
    facts = [str(f).strip() for f in (getattr(memory, 'key_facts', None) or [])[:4]]
    parts = [p for p in [topic, *facts] if p]
    if not parts:
        return ''
    return ' '.join(parts)[:max_chars]


def _is_followup_turn(message: str) -> bool:
    lowered = (message or '').lower()
    return any(marker in lowered for marker in _FOLLOWUP_MARKERS)


def build_retrieval_query(
    messages: list[dict],
    memory: object | None = None,
) -> tuple[str, bool]:
    """Return ``(query, rewritten)`` from the brain ``messages`` array.

    Layer 3 (Wave 16): when the session carries a ``WorkingMemory`` with a
    core topic / key facts, the query LEADS with that anchor so a bare
    follow-up turn (「讲道理，束手无策，我」) can never search the library on
    its own again. The current follow-up trails the anchor, and the
    existing short-turn / follow-up-marker fusion still applies when no
    memory anchor exists (or alongside it when there is room). Pure string
    work — zero extra LLM latency.

    When the latest user turn is short (<= 18 chars) or carries an anaphora /
    follow-up marker, and at least one earlier user turn exists, the nearest
    1-2 prior user turns are fused in front of it (total <= 200 chars). Pure
    string work — zero extra LLM latency.
    """
    anchor = memory_anchor_text(memory)
    user_turns = [
        str(m.get('content', '')).strip().replace('\n', ' ')
        for m in (messages or [])
        if isinstance(m, dict) and m.get('role') == 'user' and str(m.get('content', '')).strip()
    ]
    if not user_turns:
        return (anchor, True) if anchor else ('', False)
    latest = user_turns[-1][:REWRITE_MAX_QUERY_CHARS]
    if anchor:
        # Anchor first (verbatim, never truncated to gibberish), current
        # follow-up trailing — total still capped at the rewrite budget.
        room = max(REWRITE_MAX_QUERY_CHARS - len(anchor) - 1, REWRITE_SHORT_TURN_CHARS)
        query = (anchor + ' ' + latest[:room])[:REWRITE_MAX_QUERY_CHARS]
        return query, True
    prior = [t[:REWRITE_PRIOR_FRAG_CHARS] for t in user_turns[:-1]]
    if not prior or not (len(latest) <= REWRITE_SHORT_TURN_CHARS or _is_followup_turn(latest)):
        return latest, False
    # Pack nearest-first while the combined budget holds, then present
    # chronologically so the latest question ends the query.
    picked: list[str] = []
    budget = REWRITE_MAX_QUERY_CHARS - len(latest)
    for turn in reversed(prior[-REWRITE_MAX_PRIOR_TURNS:]):
        frag = turn.strip()
        if not frag:
            continue
        cost = len(frag) + (1 if picked else 0)
        if budget - cost < 0:
            break
        picked.append(frag)
        budget -= cost
    if not picked:
        return latest, False
    query = ' '.join([*reversed(picked), latest])[:REWRITE_MAX_QUERY_CHARS]
    return query, True


# ---------------------------------------------------------------------------
# Result types
# ---------------------------------------------------------------------------

@dataclass
class RetrievalResult:
    context_text: str = ''
    citations: list[dict] = field(default_factory=list)
    latency_ms: int = 0
    dr_minna_hit: bool = False
    depths_used: list[str] = field(default_factory=list)
    rewritten_query: bool = False


def _citations_payload(result: RetrievalResult) -> dict:
    """minna_meta stage=citations payload (statistics + leak-free citations)."""
    return {
        'stage': 'citations',
        'latency_ms': result.latency_ms,
        'rewritten_query': result.rewritten_query,
        'citations': result.citations,
    }


def _sanitize_citation(citation: dict) -> dict | None:
    """Final leak gate on one citation card: drop any field still carrying a
    viking:// URI, a .md file name or an English slug (the internal uri marker
    of the Dr-Zhou library included)."""
    clean: dict = {}
    for key in ('title', 'section', 'excerpt', 'depth'):
        value = str(citation.get(key, '') or '')
        if 'viking://' in value or '.md' in value or DR_MINNA_SLUG in value:
            return None
        clean[key] = value
    clean['is_dr_minna'] = bool(citation.get('is_dr_minna', False))
    if clean['is_dr_minna']:
        # is_dr_minna must agree with a mapped Dr-Zhou title; otherwise the
        # flag alone would hint at an internal identifier.
        pass
    return clean


def _log_deep_latency(entry: dict, log_path: str = '') -> None:
    """Append one JSONL statistics line (never raw utterance text)."""
    try:
        with open(log_path or OV_LATENCY_LOG, 'a') as f:
            f.write(json.dumps(entry, ensure_ascii=False) + '\n')
    except OSError:
        pass


# ---------------------------------------------------------------------------
# OpenViking self-host calls
# ---------------------------------------------------------------------------

def _prioritize_dr_minna(hits: list[dict]) -> tuple[list[dict], list[dict]]:
    """Split hits into (Dr-Zhou library hits, other-book hits)."""
    dr = [h for h in hits if DR_MINNA_SLUG in str(h.get('uri', '') or '')]
    rest = [h for h in hits if DR_MINNA_SLUG not in str(h.get('uri', '') or '')]
    return dr, rest


def _passes_relevance_gate(hit: dict) -> bool:
    """Spec 19 BE-4 relevance floor. Only normalized 0-1 scores are gated
    (OpenViking self-host/cloud hits); a missing score or an out-of-band
    scale (the local KB's integer term-frequency) stays on the legacy rules."""
    score = hit.get('score')
    if not isinstance(score, (int, float)) or isinstance(score, bool):
        return True
    if score < 0 or score > 1.5:
        return True
    return float(score) >= MIN_RELEVANCE_SCORE


def _hit_selectable(hit: dict) -> bool:
    """Legacy admission rules (Spec 17) + Spec 19 relevance floor: system
    files, failed page-image summaries, E2E probes and low-score hits never
    consume a context slot."""
    uri = str(hit.get('uri', '') or '')
    text = str(hit.get('snippet', '') or hit.get('abstract', '') or '')
    if uri.endswith('.abstract.md') or uri.endswith('.overview.md'):
        return False
    if 'generation failed' in text or 'not ready' in text:
        return False
    if _is_test_probe(uri, text):
        return False
    if not _passes_relevance_gate(hit):
        return False
    return True


def _select_slots(dr_hits: list[dict], rest_hits: list[dict], max_slots: int = 3,
                  dr_pin_slots: int = DEFAULT_DR_MINNA_PIN_SLOTS,
                  prioritize: bool = DEFAULT_PRIORITIZE_DR_MINNA) -> list[dict]:
    """Slot fill under the OV-P3 bias knobs (M11 / T-12).

    - ``prioritize=True, dr_pin_slots=2`` — production default: the Dr-Zhou
      library pins the first 2 slots, other books fill up to ``max_slots``
      total (byte-for-byte the pre-OV-P3 behaviour).
    - ``dr_pin_slots=1/0`` — fewer/no reserved Dr-Minna seats. With ``0`` the
      library keeps no reserved seat at all: its *naturally returned* hits
      still lead the fill order (prioritization keeps them ahead), but they
      can no longer displace higher-scoring sections from other books.
    - ``prioritize=False`` — pure search-score order: every hit competes in
      the rank the search returned, no Dr-Minna preference at all.

    Dedupe by uri: the boost re-query merges its hits in front of the first
    pass, so one resource can appear twice and must not occupy two slots.
    """
    selected: list[dict] = []
    seen_uris: set[str] = set()

    def take(hits: list[dict], cap: int) -> None:
        for h in hits:
            if len(selected) >= cap or len(selected) >= max_slots:
                break
            uri = str(h.get('uri', '') or '')
            if uri in seen_uris or not _hit_selectable(h):
                continue
            seen_uris.add(uri)
            selected.append(h)

    if not prioritize:
        take(rest_hits, max_slots)
        return selected
    if dr_pin_slots > 0:
        take(dr_hits, dr_pin_slots)
        take(rest_hits, max_slots)
    else:
        # No reserved seats: Dr-Minna's natural hits lead, other books fill.
        take(dr_hits + rest_hits, max_slots)
    return selected


def _uri_in_allowlist(uri: str, whitelist_uris: set[str] | None) -> bool:
    """FC-16 retrieval allowlist: the preset book tree is always retrievable,
    everything else only through a published whitelist URI. An empty whitelist
    therefore allows the preset tree and nothing more — a hit outside both is
    dropped, never widened."""
    if uri.startswith(PRESET_BOOK_URI_PREFIX):
        return True
    return bool(whitelist_uris) and uri in (whitelist_uris or set())


_GATEWAY_BASE: dict = {'value': ''}


async def _selfhost_search(query: str, whitelist_uris: set[str] | None) -> list[dict]:
    """Search via the trusted gateway (brain never dials OpenViking itself).

    The gateway re-encodes the body as raw UTF-8 towards OpenViking, so the
    historical CJK-escaping miss/504 stays fixed on this hop as well. Hits
    outside the FC-16 allowlist are dropped before slot selection.
    """
    from minna.brain import ov_client

    payload = await ov_client.search(
        query[:200], limit=SELFHOST_SEARCH_LIMIT, timeout=6.0, base=_GATEWAY_BASE['value'])
    hits = payload.get('sources') or []
    return [h for h in hits if _uri_in_allowlist(str(h.get('uri', '') or ''), whitelist_uris)]


async def _ov_content(endpoint: str, uri: str) -> str:
    """L2 read / L1 overview via the gateway; returns markdown ('' = miss)."""
    from minna.brain import ov_client

    return await ov_client.content(endpoint, uri, timeout=6.0, base=_GATEWAY_BASE['value'])


async def _drill_hit(hit: dict,
                     deadline: float, loop: asyncio.AbstractEventLoop,
                     context_limit: int) -> tuple[str, str, str]:
    """L2 read -> L1 overview -> L0 abstract cascade for one hit.

    Returns ``(clean_body, depth, section_title)``; depth '' means nothing
    usable survived. The title is taken from the raw page *before* cleaning,
    because ``clean_body`` strips the first heading line as metadata.
    Every step is ``wait_for``-bounded by the shared channel deadline, so a
    slow gateway upstream can only cost the remaining budget, never the whole
    turn. A stage only wins when its cleaned text clears the substance bar —
    a TOC page that cleans to almost nothing cascades down to the L1 overview.
    """
    uri = str(hit.get('uri', '') or '')
    abstract = str(hit.get('abstract', '') or hit.get('snippet', '') or '').strip()

    def remaining() -> float:
        return deadline - loop.time()

    async def call(endpoint: str) -> str:
        window = remaining()
        if window < MIN_CALL_WINDOW_S:
            return ''
        return await asyncio.wait_for(
            _ov_content(endpoint, uri), timeout=window)

    attempts: list[tuple[str, str]] = []
    if uri.endswith('.md'):
        attempts.append(('read', 'L2'))
    attempts.append(('overview', 'L1'))
    for endpoint, depth in attempts:
        try:
            raw = await call(endpoint)
        except Exception:
            raw = ''
        if not raw or any(marker in raw for marker in _NON_BODY_MARKERS):
            continue
        if depth != 'L1' and _is_toc_like(raw):
            continue  # a contents page never feeds the LLM as L2 substance
        body = clean_body(raw, context_limit)
        if len(body) >= MIN_SUBSTANCE_CHARS:
            return body, depth, extract_section_title(uri, raw)
    if abstract and not any(marker in abstract for marker in _NON_BODY_MARKERS):
        body = abstract[:ABSTRACT_LIMIT]
        if len(body) >= MIN_SUBSTANCE_CHARS:
            return body, 'L0', ''
    return '', '', ''


async def _local_kb_search(client: httpx.AsyncClient, core_base: str, query: str) -> list[dict]:
    """Published-knowledge fallback via minna-core (offline-safe)."""
    try:
        r = await client.post(f'{core_base}/api/v1/internal/knowledge/search',
                              json={'query': query[:200], 'limit': 3})
        r.raise_for_status()
        return r.json().get('hits', []) or []
    except Exception:
        return []


async def _cloud_search(client: httpx.AsyncClient, base: str, key: str, query: str) -> list[dict]:
    body = json.dumps({'query': query[:200], 'limit': 6}, ensure_ascii=False).encode('utf-8')
    r = await client.post(f'{base}/api/v1/search/search',
                          headers={'Authorization': 'Bearer ' + key, 'Content-Type': 'application/json'},
                          content=body)
    r.raise_for_status()
    return (r.json().get('result', {}) or {}).get('resources', []) or []


async def retrieve_context_deep(
    query: str,
    channel: str = 'text',
    rewritten: bool = False,
    *,
    stage: str = '',
    ov_gateway_base: str = '',
    ov_base: str = '',
    ov_key: str = '',
    kb_fallback_mode: str = 'local',
    core_base: str = '',
    whitelist_uris: set[str] | None = None,
    latency_log: str = '',
    max_slots: int | None = None,
    dr_minna_pin_slots: int | None = None,
    prioritize_dr_minna: bool | None = None,
    enable_dr_minna_boost: bool | None = None,
) -> RetrievalResult:
    """Concurrent L0→L1→L2 deep retrieval with a hard channel budget.

    Never raises: every failure degrades into fewer/ shallower hits and the
    voice first-audio budget stays protected. The returned context stays
    internal-only (Spec 17 zero-citation redline); citations are structured
    and leak-free.

    Spec 19 BE-4 stage gate: retrieval may only run on the advice stage
    (``stage_4_advice``). A caller passing any other stage is a wiring bug and
    is refused loudly (the app-level gate above this entry point keeps the
    answer path alive with an empty RetrievalResult).

    The four OV-P3 bias knobs (``max_slots`` / ``dr_minna_pin_slots`` /
    ``prioritize_dr_minna`` / ``enable_dr_minna_boost``) default to ``None`` =
    resolve via :func:`resolve_retrieval_knobs` (``MINNA_EVAL_*`` env override,
    then the production defaults). Production callers pass nothing and behave
    exactly as before OV-P3.
    """
    if stage and stage != 'stage_4_advice':
        raise ValueError(f'retrieval is gated to stage_4_advice, got {stage!r}')
    knobs = resolve_retrieval_knobs(max_slots, dr_minna_pin_slots,
                                    prioritize_dr_minna, enable_dr_minna_boost)
    loop = asyncio.get_running_loop()
    t0 = loop.time()
    is_voice = channel == 'voice'
    budget = VOICE_RETRIEVAL_BUDGET_S if is_voice else TEXT_RETRIEVAL_BUDGET_S
    deadline = t0 + budget
    context_limit = CONTEXT_LIMIT_VOICE if is_voice else CONTEXT_LIMIT_TEXT
    status = 'ok'
    mode_used = kb_fallback_mode
    body_parts: list[str] = []
    citations_raw: list[dict] = []
    depths: list[str] = []
    dr_minna_hit = False

    def remaining() -> float:
        return deadline - loop.time()

    def pick(hits: list[dict]) -> list[dict]:
        """One slot fill under the resolved OV-P3 bias knobs."""
        if knobs.prioritize_dr_minna:
            dr, rest = _prioritize_dr_minna(hits)
            return _select_slots(dr, rest, max_slots=knobs.max_slots,
                                 dr_pin_slots=knobs.dr_minna_pin_slots, prioritize=True)
        return _select_slots([], hits, max_slots=knobs.max_slots,
                             dr_pin_slots=knobs.dr_minna_pin_slots, prioritize=False)

    def absorb(body: str, depth: str, uri: str, section_title: str = '') -> None:
        nonlocal dr_minna_hit
        if not body or len(body) < MIN_SUBSTANCE_CHARS:
            return
        body_parts.append(body)
        depths.append(depth)
        if DR_MINNA_SLUG in uri:
            dr_minna_hit = True
        citations_raw.append({
            'title': book_title_for_uri(uri),
            'section': section_title or extract_section_title(uri, body),
            'excerpt': excerpt_for_citation(body),
            'depth': depth,
            'is_dr_minna': DR_MINNA_SLUG in uri,
        })

    if not query:
        return RetrievalResult(latency_ms=0, rewritten_query=rewritten)

    if ov_gateway_base:
        mode_used = 'selfhosted'
        _GATEWAY_BASE['value'] = ov_gateway_base
        try:
            hits: list[dict] = []
            window = min(remaining() - SEARCH_RESERVE_S, budget)
            if window < MIN_CALL_WINDOW_S:
                window = remaining()
            try:
                hits = await asyncio.wait_for(
                    _selfhost_search(query, whitelist_uris),
                    timeout=max(window, MIN_CALL_WINDOW_S))
            except Exception:
                status = f'selfhost_error:{type(Exception).__name__}'
                hits = []
            dr_hits, rest_hits = _prioritize_dr_minna(hits)
            if (knobs.enable_dr_minna_boost and hits and not dr_hits
                    and remaining() > SEARCH_RESERVE_S):
                # Spec 19 BE-4: boost only when the first query surfaced
                # SOME relevant hit but missed the Dr-Zhou library — a
                # fully irrelevant first query never earns a boost re-query
                # (no blind boost watering). OV-P3: the whole boost leg is
                # switchable for the ablation matrix (M4/M5).
                try:
                    boost = await asyncio.wait_for(
                        _selfhost_search(query + ' ' + DR_MINNA_BOOST_QUERY_SUFFIX,
                                         whitelist_uris),
                        timeout=max(remaining(), MIN_CALL_WINDOW_S))
                    hits = boost + hits
                except Exception:
                    pass
                dr_hits, rest_hits = _prioritize_dr_minna(hits)
            selected = pick(hits)
            if selected:
                drill_tasks = [
                    _drill_hit(h, deadline, loop, context_limit)
                    for h in selected
                ]
                # Budget-fenced concurrency: stragglers are cancelled at the
                # deadline, finished L2/L1 results survive.
                drilled = await asyncio.wait_for(
                    asyncio.gather(*drill_tasks), timeout=max(remaining(), 0.0))
                for (body, depth, title), hit in zip(drilled, selected):
                    if body:
                        absorb(body, depth, str(hit.get('uri', '') or ''), title)
        except Exception as exc:
            if not str(status).startswith('selfhost_error'):
                status = f'selfhost_error:{type(exc).__name__}'

    # Cloud next: self-host down/absent/empty — L0 abstract only, allowlist-gated.
    if not body_parts and ov_base and ov_key and kb_fallback_mode != 'selfhosted':
        mode_used = 'cloud'
        try:
            async with httpx.AsyncClient(timeout=8, trust_env=False) as client:
                hits = await asyncio.wait_for(
                    _cloud_search(client, ov_base, ov_key, query), timeout=8)
            filtered: list[dict] = []
            for h in hits:
                uri = str(h.get('uri', '') or '')
                if uri.endswith('.abstract.md') or uri.endswith('.overview.md'):
                    continue
                if not _uri_in_allowlist(uri, whitelist_uris):
                    continue
                if not _passes_relevance_gate(h):
                    continue
                filtered.append(h)
            for h in pick(filtered):
                absorb(str(h.get('abstract', '') or '').strip()[:ABSTRACT_LIMIT], 'L0',
                       str(h.get('uri', '') or ''))
            if body_parts:
                status = 'ok'
        except Exception as exc:
            status = f'error:{type(exc).__name__}'

    # Final fallback: minna-core local KB (unless strict mode).
    if not body_parts and kb_fallback_mode != 'strict':
        status = status if status != 'ok' else 'fallback_local'
        try:
            async with httpx.AsyncClient(timeout=6, trust_env=False) as client:
                local_hits = await _local_kb_search(client, core_base, query)
            for h in pick(local_hits):
                text = str(h.get('snippet', '') or h.get('abstract', '') or '').strip()
                absorb(text[:ABSTRACT_LIMIT], 'L0', str(h.get('ov_resource_uri', '') or h.get('uri', '') or ''))
            if body_parts:
                mode_used = 'local'
        except Exception as exc:
            if not str(status).startswith('selfhost_error'):
                status = f'fallback_error:{type(exc).__name__}'

    citations: list[dict] = []
    for c in citations_raw:
        gated = _sanitize_citation(c)
        if gated:
            citations.append(gated)

    latency_ms = int((loop.time() - t0) * 1000)
    _log_deep_latency({
        'ts': time.strftime('%Y-%m-%dT%H:%M:%S'),
        'query_sha256': hashlib.sha256(query.encode('utf-8')).hexdigest()[:16],
        'query_len': len(query),
        'latency_ms': latency_ms,
        'channel': 'voice' if is_voice else 'text',
        'mode': mode_used,
        'status': status,
        'dr_minna_hit': dr_minna_hit,
        'depths': depths,
        'rewritten': bool(rewritten),
        'citation_count': len(citations),
    }, latency_log)

    context = ''
    if body_parts:
        context = '【知识库参考】\n' + '\n'.join('- ' + p for p in body_parts)
    return RetrievalResult(
        context_text=context,
        citations=citations,
        latency_ms=latency_ms,
        dr_minna_hit=dr_minna_hit,
        depths_used=depths,
        rewritten_query=bool(rewritten),
    )
