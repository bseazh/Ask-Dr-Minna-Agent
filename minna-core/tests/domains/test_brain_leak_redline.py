"""Spec 17 (Wave 12) brain redlines + Wave11 probe-isolation carryover.

Covers the parent-facing surface contracts:
(a) E2E verification probes (Wave9 re-verify / Wave10 uploads) are never
    absorbed into the knowledge context;
(b) the spoken answer carries zero citation surface: no viking:// path, no
    （出处…） parenthetical, no 【…参考…】 block, no book tail, no English
    slug, no Markdown, no AI-phrase filler — sync answer and streamed
    sentences alike pass ``_sanitize_spoken_reply``;
(c) the Dr-Zhou library (dr-minna-library-xian-lian-xin-zai-jiao-lu) is
    boosted to the top of the retrieval context, with a dedicated boost
    re-query when the first pass misses it;
(d) trilingual pins (X-Minna-Language / body language) select the spoken
    standard, with colloquial Cantonese characters enforced.

The fake self-host OpenViking and fake DashScope endpoints here are local
HTTPServers so no real service is needed. Since Phase 1 (trusted gateway) the
brain never dials OpenViking itself: the fake upstream sits behind a real
business-API gateway process and the brain only ever sees the gateway base
from ``minna.ov_gateway.config`` (patched here via ``MINNA_OV_GATEWAY_BASE``).
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import threading
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, HTTPServer

from fastapi.testclient import TestClient

from minna.brain import app as brain_mod
from minna.brain import knowledge as kb
from minna.brain import state_machine as sm

# Spec 19: dialogue turns are gated per stage. These tests exercise the
# parent-facing scrub/redline surface, which production reaches on the advice
# stage (the only stage where retrieval runs), so every full-pipeline test
# parks its session on stage_4 before POSTing.
_ADVICE_SESSION = 'advice-stage-session'


def _park_advice_session(session_id: str = _ADVICE_SESSION) -> None:
    """Fresh state machine + the session already on the advice stage."""
    sm.reset_all()
    state = sm.get_or_create(session_id)
    state.stage = sm.STAGE_4


class _FakeOVSearchHandler(BaseHTTPRequestHandler):
    """Fake :1933 search endpoint returning a canned resource list."""

    hits: list = []

    def do_POST(self):  # noqa: N802 - http.server API
        length = int(self.headers.get('Content-Length') or 0)
        self.rfile.read(length)
        if self.path == '/api/v1/search/search':
            self._json(200, {'result': {'resources': type(self).hits}})
        else:
            self._json(404, {'error': 'not found'})

    def do_GET(self):  # noqa: N802 - http.server API
        self._json(404, {'error': 'not found'})

    def _json(self, code: int, payload: dict) -> None:
        body = json.dumps(payload).encode()
        self.send_response(code)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):  # silence the test console
        pass


class _FakeOVQueryRouter(_FakeOVSearchHandler):
    """Fake :1933 that answers differently per query — for the boost re-query.

    ``routes`` maps a substring to a hit list; the first matching route wins,
    ``default_hits`` covers the rest. Every received query is recorded.
    """

    routes: dict = {}
    default_hits: list = []
    received: list = []

    def do_POST(self):  # noqa: N802 - http.server API
        length = int(self.headers.get('Content-Length') or 0)
        raw = self.rfile.read(length) if length else b''
        if self.path == '/api/v1/search/search':
            query = json.loads(raw or b'{}').get('query', '')
            type(self).received.append(query)
            for marker, hits in type(self).routes.items():
                if marker in query:
                    self._json(200, {'result': {'resources': hits}})
                    return
            self._json(200, {'result': {'resources': type(self).default_hits}})
        else:
            self._json(404, {'error': 'not found'})


class _FakeLLMHandler(BaseHTTPRequestHandler):
    """Fake DashScope chat endpoint echoing one canned answer."""

    answer = ''

    def do_POST(self):  # noqa: N802 - http.server API
        length = int(self.headers.get('Content-Length') or 0)
        self.rfile.read(length)
        self._json(200, {'choices': [{'message': {'content': type(self).answer}}]})

    _json = _FakeOVSearchHandler._json
    log_message = _FakeOVSearchHandler.log_message


@contextmanager
def _fake_server(handler: type):
    server = HTTPServer(('127.0.0.1', 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f'http://127.0.0.1:{server.server_address[1]}'
    finally:
        server.shutdown()
        thread.join(timeout=5)


@contextmanager
def _fake_gateway(handler: type):
    """Business-API gateway (real HTTP) in front of a fake self-host."""
    from tests.conftest import spin_gateway_stack

    base, stop = spin_gateway_stack(handler)
    try:
        yield base
    finally:
        stop()


def _point_gateway_at(monkeypatch, base: str, tmp_path) -> None:
    """Route the retrieval ladder at a gateway base and nothing else."""
    # The brain reads the gateway base at call time from the shared config,
    # so pointing the ladder means patching the env (not a module attr).
    monkeypatch.setenv('MINNA_OV_GATEWAY_BASE', base)
    monkeypatch.setattr(brain_mod, 'OV_BASE', '')
    monkeypatch.setattr(brain_mod, 'OV_KEY', '')
    monkeypatch.setattr(brain_mod, 'KB_FALLBACK_MODE', 'cloud')
    monkeypatch.setattr(brain_mod, 'CORE_BASE', 'http://127.0.0.1:1')
    monkeypatch.setattr(brain_mod, 'OV_LATENCY_LOG', str(tmp_path / 'ov_latency.log'))


def _retrieve(query: str, base: str, tmp_path):
    """The deep ladder's legacy 3-tuple shape: (context, citations, dr_hit)."""
    result = asyncio.run(kb.retrieve_context_deep(
        query, channel='text', ov_gateway_base=base, ov_base='', ov_key='',
        kb_fallback_mode='cloud', core_base='http://127.0.0.1:1',
        whitelist_uris=set(), latency_log=str(tmp_path / 'ov_latency.log')))
    return result.context_text, result.citations, result.dr_minna_hit


def _sse_text(res) -> str:
    return ''.join(
        json.loads(line.removeprefix('data: '))['choices'][0]['delta'].get('content', '')
        for line in res.text.splitlines()
        if line.startswith('data: {')
        and json.loads(line.removeprefix('data: '))['choices'][0]['delta'].get('content')
    )


def _post_chat(auth: str = 'test-token', headers_extra: dict | None = None, **payload):
    headers = {'Authorization': f'Bearer {auth}',
               'X-Minna-Session-ID': _ADVICE_SESSION,
               **(headers_extra or {})}
    return TestClient(brain_mod.app).post(
        '/v1/chat/completions',
        headers=headers,
        json={'messages': [{'role': 'user', 'content': '孩子发脾气怎么办'}], **payload})


# ---------------------------------------------------------------------------
# (a) probe hits never reach the knowledge context
# ---------------------------------------------------------------------------

PROBE_HIT = {
    'uri': 'viking://resources/uploads/probe_wave10_check.mp4.md',
    'abstract': 'Wave10探针音频转写内容：这是一段用于端到端校验的探针口播，'
                '用来验证上传中心与OpenViking入库闭环是否正常工作。',
}
BOOK_HIT = {
    'uri': 'viking://resources/parenting-books/iy-ignore/a/Ignore_1.md',
    'abstract': 'Ignore method: when a child seeks attention with annoying but '
                'not dangerous behaviour, deliberately ignore the behaviour '
                'while staying calm and keep praising the opposite behaviour.',
}


def test_retrieval_drops_probe_hits(monkeypatch, tmp_path):
    _FakeOVSearchHandler.hits = [PROBE_HIT, BOOK_HIT]
    with _fake_gateway(_FakeOVSearchHandler) as base:
        _point_gateway_at(monkeypatch, base, tmp_path)
        context, _, _ = _retrieve('孩子捣乱怎么办', base, tmp_path)
    assert 'probe_wave10_check' not in context
    assert '探针' not in context
    assert 'deliberately ignore' in context  # the real book hit survives
    # Spec 17: the context block stays internal — zero citation surface.
    assert 'viking://' not in context
    assert 'iy-ignore' not in context


def test_retrieval_probe_in_uri_only_is_dropped(monkeypatch, tmp_path):
    _FakeOVSearchHandler.hits = [{
        'uri': 'viking://resources/uploads/w9-reverify/probe_audio_transcript.md',
        'abstract': 'This transcript contains plenty of real spoken parenting '
                    'content and would look perfectly book-like to a reader.',
    }]
    with _fake_gateway(_FakeOVSearchHandler) as base:
        _point_gateway_at(monkeypatch, base, tmp_path)
        context, _, _ = _retrieve('孩子发脾气', base, tmp_path)
    assert context == ''


def test_bare_book_title_without_trigger_word_is_scrubbed():
    """D-F09-1 (boundary checklist): the model names a book outright — no
    「根据/出处/参考」 trigger word — and BOTH old gates let it through: the
    scrubber never touched 《…》 and the style gate's citation_surface rule
    only fired on trigger wording. Now the scrubber strips any 《book title》
    from a CJK answer, and the style gate rejects a reply that still carries
    one. The advice itself must survive."""
    from minna.brain.app import _sanitize_spoken_reply
    from minna.brain.prompts import style_check

    raw = ('我理解你的着急。《正面管教》这本书建议先蹲下来和孩子平视，'
           '再小声说出你的要求。今晚你会先试哪一步？')

    # Gate 1 (scrubber): the 《…》 title is stripped, the advice survives.
    scrubbed = _sanitize_spoken_reply(raw, 'zh-CN')
    assert '《' not in scrubbed
    assert '正面管教' not in scrubbed
    assert '先蹲下来' in scrubbed
    assert scrubbed.rstrip().endswith('？')

    # Gate 2 (style): a reply that still carries a bare 《title》 is rejected
    # with a stable reason code, on any stage; the scrubbed reply passes.
    verdict_raw = style_check(raw, 'zh-CN', stage='stage_4_advice')
    assert not verdict_raw['passed']
    assert 'book_title_surface' in verdict_raw['reasons']
    # After the scrub the leftover phrase「这本书建议…」may still trip the
    # separate citation_surface keyword rule — that is BY DESIGN: the stage
    # fallback then replaces the whole reply with clean spoken copy. What the
    # two gates must guarantee is that NO book title surface remains.
    verdict_clean = style_check(scrubbed, 'zh-CN', stage='stage_4_advice')
    assert 'book_title_surface' not in verdict_clean['reasons']


# ---------------------------------------------------------------------------
# (b) the spoken answer carries zero citation surface
# ---------------------------------------------------------------------------

def test_parent_answer_strips_viking_slugs_and_book_tail(monkeypatch, tmp_path):
    _park_advice_session()
    _FakeOVSearchHandler.hits = [
        dict(BOOK_HIT, uri=BOOK_HIT['uri'].replace('iy-ignore', 'iy-time-out-to-calm-down'))]
    _FakeLLMHandler.answer = (
        '我理解你的着急。先蹲下来和孩子平视，再小声说出你的要求，孩子反而更容易听进去。'
        '今晚你会先试哪一步？ (出处: viking://resources/parenting-books/'
        'iy-time-out-to-calm-down/a/Ignore_1.md)'
    )
    with _fake_gateway(_FakeOVSearchHandler) as ov_base, _fake_server(_FakeLLMHandler) as llm_base:
        _point_gateway_at(monkeypatch, ov_base, tmp_path)
        monkeypatch.setenv('BRAIN_INTERNAL_TOKEN', 'test-token')
        monkeypatch.setenv('DASHSCOPE_BASE_URL', llm_base)
        monkeypatch.setenv('DASHSCOPE_API_KEY', 'test-key')
        res = _post_chat()
    assert res.status_code == 200
    text = _sse_text(res)
    # Zero citation surface, no matter what the model echoed back.
    assert 'viking://' not in text
    assert 'iy-time-out-to-calm-down' not in text
    assert '出处' not in text
    assert '参考书目' not in text
    # Spec 17: the reference tail is gone entirely — the answer ends on the
    # model's own follow-up question, never on a book title.
    assert '《冷静角：平静下来》' not in text
    assert text.rstrip().endswith('？')


def test_unknown_slug_is_dropped_from_body(monkeypatch, tmp_path):
    _park_advice_session()
    _FakeOVSearchHandler.hits = [{
        'uri': 'viking://resources/parenting-books/some-unmapped-slug/a/page1.md',
        'abstract': 'A real chunk of parenting advice long enough to pass the '
                    'minimum snippet length filter of the retrieval ladder.',
    }]
    _FakeLLMHandler.answer = '我理解你的担心。可以先蹲下来和孩子平视再说话。你愿意试试吗？'
    with _fake_gateway(_FakeOVSearchHandler) as ov_base, _fake_server(_FakeLLMHandler) as llm_base:
        _point_gateway_at(monkeypatch, ov_base, tmp_path)
        monkeypatch.setenv('BRAIN_INTERNAL_TOKEN', 'test-token')
        monkeypatch.setenv('DASHSCOPE_BASE_URL', llm_base)
        monkeypatch.setenv('DASHSCOPE_API_KEY', 'test-key')
        res = _post_chat()
    text = _sse_text(res)
    assert 'some-unmapped-slug' not in text
    assert '参考书目' not in text


def test_ai_phrase_and_markdown_are_scrubbed(monkeypatch, tmp_path):
    """Spec 17: machine-y filler and Markdown never reach the parent. An answer
    that is unfixable even after scrubbing lands on the natural spoken
    fallback of the stage the turn was answered in (Spec 19: no canned
    「现有资料还没有覆盖」 dead end on dialogue turns)."""
    _park_advice_session()
    _FakeOVSearchHandler.hits = [BOOK_HIT]
    _FakeLLMHandler.answer = (
        '**作为AI** 根据知识库，综上所述，这些建议希望这能帮到你。\n'
        '1. 参考资料：多陪孩子；\n'
        '2. 【知识库参考】就够了。'
    )
    with _fake_gateway(_FakeOVSearchHandler) as ov_base, _fake_server(_FakeLLMHandler) as llm_base:
        _point_gateway_at(monkeypatch, ov_base, tmp_path)
        monkeypatch.setenv('BRAIN_INTERNAL_TOKEN', 'test-token')
        monkeypatch.setenv('DASHSCOPE_BASE_URL', llm_base)
        monkeypatch.setenv('DASHSCOPE_API_KEY', 'test-key')
        res = _post_chat()
    text = _sse_text(res)
    for forbidden in ('作为AI', '根据知识库', '参考资料', '综上所述', '希望这能帮到你',
                      '**', '`', '1.', '#'):
        assert forbidden not in text, forbidden
    # The style gate rejected the unfixable answer -> the advice-stage spoken
    # fallback line keeps the turn alive.
    assert text == brain_mod.stage_fallback(sm.STAGE_4, 'zh-CN')


# ---------------------------------------------------------------------------
# (c) Dr-Zhou library weighting + dedicated boost re-query
# ---------------------------------------------------------------------------

DR_URI = 'viking://resources/parenting-books/dr-minna-library-xian-lian-xin-zai-jiao-lu/core.md'
DR_HIT = {
    'uri': DR_URI,
    'abstract': '先連心，再教路：孩子情緒爆發時，家長先接住情緒，再處理行為；'
                '蹲下來平視，用一句簡短溫和的話說出孩子的感受。',
}
OTHER_HIT = {
    'uri': 'viking://resources/parenting-books/iy-ignore/a/Ignore_1.md',
    'abstract': 'Ignore method: when a child seeks attention with annoying but '
                'not dangerous behaviour, deliberately ignore the behaviour '
                'while staying calm and keep praising the opposite behaviour.',
}


def test_dr_minna_hits_are_pinned_to_top(monkeypatch, tmp_path):
    """Dr-Zhou library hits win the first two context slots over other books.

    Two DISTINCT Dr-Zhou chunks (the ladder dedupes by uri — the boost merge
    must not let one resource occupy two slots)."""
    second_dr = dict(DR_HIT, uri=DR_URI.replace('core.md', 'core-2.md'))
    _FakeOVSearchHandler.hits = [OTHER_HIT, DR_HIT, second_dr]
    with _fake_gateway(_FakeOVSearchHandler) as base:
        _point_gateway_at(monkeypatch, base, tmp_path)
        context, _, dr_hit = _retrieve('孩子发脾气怎么先连心再教路', base, tmp_path)
    assert dr_hit is True
    # The two Dr-Zhou chunks come first; the other book fills the third slot.
    chunks = [line[2:] for line in context.splitlines() if line.startswith('- ')]
    assert len(chunks) == 3
    assert '先連心，再教路' in chunks[0]
    assert '先連心，再教路' in chunks[1]
    assert 'deliberately ignore' in chunks[2]
    # Latency log proves the boost for the E2E gate.
    record = json.loads((tmp_path / 'ov_latency.log').read_text(encoding='utf-8').splitlines()[-1])
    assert record['dr_minna_hit'] is True


def test_first_query_miss_triggers_one_boost_requery(monkeypatch, tmp_path):
    """A first pass without any Dr-Zhou hit fires the dedicated boost query once."""
    _FakeOVQueryRouter.routes = {brain_mod.DR_MINNA_BOOST_QUERY_SUFFIX[:3]: [DR_HIT]}
    _FakeOVQueryRouter.default_hits = [OTHER_HIT]
    _FakeOVQueryRouter.received = []
    with _fake_gateway(_FakeOVQueryRouter) as base:
        _point_gateway_at(monkeypatch, base, tmp_path)
        context, _, dr_hit = _retrieve('孩子发脾气怎么办', base, tmp_path)
    assert dr_hit is True
    assert '先連心' in context
    # First query + exactly one boost re-query, merged into the same pass.
    assert len(_FakeOVQueryRouter.received) == 2
    assert '先連心' in _FakeOVQueryRouter.received[1]


def test_gateway_search_limit_is_ten(monkeypatch, tmp_path):
    """Spec 17: the self-host search asks for limit=10 (wider recall). Spec 19:
    the boost re-query fires only when the first pass surfaced SOME hit (a
    fully irrelevant first query is never boosted again)."""
    seen_limits: list = []

    class LimitRecorder(_FakeOVSearchHandler):
        def do_POST(self):  # noqa: N802 - http.server API
            length = int(self.headers.get('Content-Length') or 0)
            raw = self.rfile.read(length) if length else b''
            seen_limits.append(json.loads(raw or b'{}').get('limit'))
            self._json(200, {'result': {'resources': [OTHER_HIT]}})

    with _fake_gateway(LimitRecorder) as base:
        _point_gateway_at(monkeypatch, base, tmp_path)
        context, _, _ = _retrieve('孩子发脾气', base, tmp_path)
    # Both the first pass and the boost re-query use the wide recall.
    assert len(seen_limits) == 2
    assert set(seen_limits) == {kb.SELFHOST_SEARCH_LIMIT}


def test_irrelevant_first_query_never_earns_a_boost(monkeypatch, tmp_path):
    """Spec 19 BE-4: zero hits on the first pass means nothing relevant was
    recalled — the blind boost re-query (old water-the-context behaviour) is
    gone, so only ONE search call is made."""
    seen_queries: list = []

    class EmptyRecorder(_FakeOVSearchHandler):
        def do_POST(self):  # noqa: N802 - http.server API
            length = int(self.headers.get('Content-Length') or 0)
            raw = self.rfile.read(length) if length else b''
            seen_queries.append(json.loads(raw or b'{}').get('query', ''))
            self._json(200, {'result': {'resources': []}})

    with _fake_gateway(EmptyRecorder) as base:
        _point_gateway_at(monkeypatch, base, tmp_path)
        context, _, _ = _retrieve('完全无关的输入', base, tmp_path)
    assert len(seen_queries) == 1
    assert context == ''


# ---------------------------------------------------------------------------
# (d) trilingual pins + sanitiser unit shapes
# ---------------------------------------------------------------------------

def test_parent_answer_respects_yue_pin(monkeypatch, tmp_path):
    _park_advice_session()
    _FakeOVSearchHandler.hits = [DR_HIT]
    _FakeLLMHandler.answer = (
        '唔使擔心，小朋友發脾氣嗰陣好正常。你先唞啖氣，再蹲低同佢平視，'
        '用簡短一句話講出佢嘅感受。今晚我哋想試下邊一步？'
    )
    with _fake_gateway(_FakeOVSearchHandler) as ov_base, _fake_server(_FakeLLMHandler) as llm_base:
        _point_gateway_at(monkeypatch, ov_base, tmp_path)
        monkeypatch.setenv('BRAIN_INTERNAL_TOKEN', 'test-token')
        monkeypatch.setenv('DASHSCOPE_BASE_URL', llm_base)
        monkeypatch.setenv('DASHSCOPE_API_KEY', 'test-key')
        res = _post_chat(headers_extra={'X-Minna-Language': 'yue'})
    text = _sse_text(res)
    for marker in ('唔使擔心', '嗰陣', '唞啖氣', '佢', '嘅', '試下', '我哋'):
        assert marker in text, marker


def test_parent_answer_respects_en_pin(monkeypatch, tmp_path):
    _park_advice_session()
    _FakeOVSearchHandler.hits = [DR_HIT]
    _FakeLLMHandler.answer = (
        "I hear how exhausting tonight feels. Try kneeling to your child's eye "
        'level and give one short, calm instruction. Which step will you try first?'
    )
    with _fake_gateway(_FakeOVSearchHandler) as ov_base, _fake_server(_FakeLLMHandler) as llm_base:
        _point_gateway_at(monkeypatch, ov_base, tmp_path)
        monkeypatch.setenv('BRAIN_INTERNAL_TOKEN', 'test-token')
        monkeypatch.setenv('DASHSCOPE_BASE_URL', llm_base)
        monkeypatch.setenv('DASHSCOPE_API_KEY', 'test-key')
        res = _post_chat(headers_extra={'X-Minna-Language': 'en'})
    text = _sse_text(res)
    assert text.startswith('I hear')
    assert text.rstrip().endswith('?')
    # English kebab vocabulary must survive the slug scrubber (CJK-only rule).
    assert 'eye level' in text


def test_en_pin_never_emits_chinese_prose(monkeypatch, tmp_path):
    """Wave 12 production regression: an en-pinned turn must never land a
    Chinese-prose answer. When the model (here: the fake endpoint) answers in
    Mandarin anyway, the style gate rejects it and the natural spoken English
    fallback of the stage keeps the turn alive — no 78-han-char Chinese reply
    can escape."""
    _park_advice_session()
    _FakeOVSearchHandler.hits = [DR_HIT]
    _FakeLLMHandler.answer = (
        '我理解你的着急。孩子发脾气时先蹲下来和他平视，用平静简短的句子说出他的感受，'
        '再给他一个可以做的选择，这样孩子会更容易冷静下来，你也不会被情绪带着走。'
        '今晚你想先试哪一步？'
    )
    with _fake_gateway(_FakeOVSearchHandler) as ov_base, _fake_server(_FakeLLMHandler) as llm_base:
        _point_gateway_at(monkeypatch, ov_base, tmp_path)
        monkeypatch.setenv('BRAIN_INTERNAL_TOKEN', 'test-token')
        monkeypatch.setenv('DASHSCOPE_BASE_URL', llm_base)
        monkeypatch.setenv('DASHSCOPE_API_KEY', 'test-key')
        res = _post_chat(headers_extra={'X-Minna-Language': 'en'})
    text = _sse_text(res)
    assert len(brain_mod._HAN_RE.findall(text)) == 0
    assert len(re.findall(r"[A-Za-z']+", text)) >= 10
    assert text == brain_mod.stage_fallback(sm.STAGE_4, 'en')


def test_en_pin_via_body_language_field(monkeypatch, tmp_path):
    """The body ``language`` field must pin the reply language the same way the
    X-Minna-Language header does (Spec 17 BE-3: header wins, body is fallback)."""
    _park_advice_session()
    _FakeOVSearchHandler.hits = [DR_HIT]
    _FakeLLMHandler.answer = (
        "I hear how hard the tantrums have been. Try naming his feeling in one "
        'short phrase, then offer two simple choices. Which one feels right to try?'
    )
    with _fake_gateway(_FakeOVSearchHandler) as ov_base, _fake_server(_FakeLLMHandler) as llm_base:
        _point_gateway_at(monkeypatch, ov_base, tmp_path)
        monkeypatch.setenv('BRAIN_INTERNAL_TOKEN', 'test-token')
        monkeypatch.setenv('DASHSCOPE_BASE_URL', llm_base)
        monkeypatch.setenv('DASHSCOPE_API_KEY', 'test-key')
        res = _post_chat(language='en')
    text = _sse_text(res)
    assert text.startswith('I hear')
    assert len(brain_mod._HAN_RE.findall(text)) == 0


def test_normalize_language_aliases():
    assert brain_mod.normalize_language('zh-CN') == 'zh-CN'
    assert brain_mod.normalize_language('') == 'zh-CN'
    assert brain_mod.normalize_language('unknown-xyz') == 'zh-CN'
    assert brain_mod.normalize_language('yue') == 'yue'
    assert brain_mod.normalize_language('Cantonese') == 'yue'
    assert brain_mod.normalize_language('en-US') == 'en'


def test_sanitize_spoken_reply_shapes():
    scrub = brain_mod._sanitize_spoken_reply
    assert scrub('方法很好 (出处: viking://resources/parenting-books/iy-ignore/x.md)。') == '方法很好。'
    assert scrub('试试 viking://resources/parenting-books/iy-ignore/x.md 这个方法。') == '试试 这个方法。'
    assert scrub('参考 iy-ignore 的做法。') == '参考 的做法。'
    assert scrub('试试 time-out 冷静法。') == '试试 time-out 冷静法。'  # real vocabulary, not a slug
    assert scrub('我理解你的感受。你愿意试试吗？') == '我理解你的感受。你愿意试试吗？'
    # Markdown / list / bracketed-reference scrubbing (Spec 17).
    assert scrub('**先共情**，再教路。') == '先共情，再教路。'
    assert scrub('# 标题\n- 列表项\n1. 编号项') == '标题\n列表项\n编号项'
    assert scrub('先接住情绪。【参考资料：《冷静角》】再蹲下来。') == '先接住情绪。再蹲下来。'
    assert scrub('（出处：某书第 3 章）先接住情绪。') == '先接住情绪。'
    # AI-phrase blacklist is deleted outright.
    assert scrub('作为AI，我理解你的感受。') == '，我理解你的感受。'
    # English replies keep their kebab vocabulary (CJK-only slug rule).
    assert scrub('Use problem-solving steps together.', 'en') == 'Use problem-solving steps together.'


def test_no_reference_tail_machinery_survives():
    """Spec 17: the Wave11 citation tables are gone from the brain module."""
    assert not hasattr(brain_mod, 'BOOK_TITLES_ZH')
    assert not hasattr(brain_mod, '_book_title_map')
    assert not hasattr(brain_mod, '_source_titles')
    source = open(brain_mod.__file__, encoding='utf-8').read()
    assert '参考书目' not in source
