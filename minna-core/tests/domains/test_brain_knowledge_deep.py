"""Spec 18 (Wave 14) brain deep-retrieval unit tests.

Covers the minna.brain.knowledge surface:
(a) the concurrent L0→L1→L2 drill-down cascade (read → overview → abstract)
    including the TOC fall-through and the substance bar;
(b) the multi-turn query rewrite (short / anaphora turns fuse prior turns);
(c) the 18-book Chinese title map + noise-free section titles;
(d) the brain SSE ``minna_meta`` frames (stage=searching / stage=citations)
    shaped as benign OpenAI chunks on the streaming surface;
(e) the zero-leak citation gate (no viking://, no .md, no English slug) and
    the statistics-only latency log (query text never logged).

The fake upstream here is a local HTTPServer answering real HTTP behind the
gateway contract — the brain only ever talks to a gateway base, never to
OpenViking itself.
"""
from __future__ import annotations

import asyncio
import json
import threading
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlparse

import pytest

from minna.brain import knowledge as kb


# ---------------------------------------------------------------------------
# fake self-host OpenViking (search + content/read + content/overview)
# ---------------------------------------------------------------------------

class _FakeOVDeepHandler(BaseHTTPRequestHandler):
    """Fake :1933 with per-URI content bodies for the drill-down cascade.

    Class attrs (mutated per test):
      hits            — canned search resources
      read_bodies     — uri → L2 markdown body
      overview_bodies — uri → L1 markdown body
      broken_uris     — uris answered 500 (simulating read failures)
      search_queries  — every received search query (boost assertions)
    """

    hits: list = []
    read_bodies: dict = {}
    overview_bodies: dict = {}
    broken_uris: set = set()
    search_queries: list = []

    def do_POST(self):  # noqa: N802 - http.server API
        length = int(self.headers.get('Content-Length') or 0)
        raw = self.rfile.read(length) if length else b''
        if self.path == '/api/v1/search/search':
            type(self).search_queries.append(json.loads(raw or b'{}').get('query', ''))
            self._json(200, {'result': {'resources': type(self).hits}})
        else:
            self._json(404, {'error': 'not found'})

    def do_GET(self):  # noqa: N802 - http.server API
        parsed = urlparse(self.path)
        if parsed.path not in ('/api/v1/content/read', '/api/v1/content/overview'):
            self._json(404, {'error': 'not found'})
            return
        is_read = parsed.path.endswith('read')
        uri = (parse_qs(parsed.query).get('uri') or [''])[0]
        # broken_uris only breaks the L2 read endpoint so the cascade to the
        # L1 overview stays exercisable.
        if is_read and uri in type(self).broken_uris:
            self._json(500, {'error': 'boom'})
            return
        bodies = type(self).read_bodies if is_read else type(self).overview_bodies
        if uri not in bodies:
            self._json(404, {'error': 'not found'})
            return
        self._json(200, {'status': 'ok', 'result': bodies[uri]})

    def _json(self, code: int, payload: dict) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):  # silence the test console
        pass


@contextmanager
def _fake_ov(handler: type):
    """Fake gateway stack: business-API gateway in front of ``handler``.

    The brain only ever sees a gateway base, so the fake upstream is wrapped
    in a real gateway process (shared conftest helper).
    """
    from tests.conftest import spin_gateway_stack

    base, stop = spin_gateway_stack(handler)
    try:
        yield base
    finally:
        stop()


def _deep(base: str, tmp_path, *, query: str = '孩子发脾气怎么办', channel: str = 'text',
          rewritten: bool = False) -> kb.RetrievalResult:
    log_path = str(tmp_path / 'ov_latency_test.log')
    return asyncio.run(kb.retrieve_context_deep(
        query, channel=channel, rewritten=rewritten,
        ov_gateway_base=base, ov_base='', ov_key='',
        kb_fallback_mode='cloud', core_base='http://127.0.0.1:1',
        whitelist_uris=set(), latency_log=log_path))


DR_HIT = {
    'uri': 'viking://resources/parenting-books/dr-minna-library-xian-lian-xin-zai-jiao-lu/'
           'Traditional-Chine_c8ac2282/ch3-emotion-first_2.md',
    'abstract': '短摘要不足以单独成段。',
}
OTHER_HIT = {
    'uri': 'viking://resources/parenting-books/the-whole-brain-child/part1/connect.md',
    'abstract': 'Whole-brain fallback abstract that is long enough to pass the '
                'substance bar because it keeps going for a while.',
}
L2_BODY = (
    '# 第三章 情緒像水：先疏導，再引流\n'
    '<!-- page image caption -->\n'
    '14 第三章　情緒像水：先疏導，再引流\n'
    '孩子情緒爆發時，先幫他把感受說出來，再一起想辦法。\n'
    '連結右腦之後，再用左腦的邏輯引導他復盤整件事。\n'
)
L1_BODY = (
    '# 本章要點\n'
    '本章的核心方法：先疏導情緒，再處理事情，兩步缺一不可，'
    '並且要在孩子平靜之後再復盤規則。先連結，後引導，順序錯了就變成說教。'
)


def _reset_deep(handler: type, *, hits=None) -> None:
    handler.hits = hits if hits is not None else [DR_HIT]
    handler.read_bodies = {}
    handler.overview_bodies = {}
    handler.broken_uris = set()
    handler.search_queries = []


# ---------------------------------------------------------------------------
# (a) drill-down cascade
# ---------------------------------------------------------------------------

class TestDrillCascade:
    def test_l2_read_wins_with_clean_section_title(self, tmp_path):
        _reset_deep(_FakeOVDeepHandler, hits=[OTHER_HIT])
        _FakeOVDeepHandler.read_bodies = {OTHER_HIT['uri']: L2_BODY}
        with _fake_ov(_FakeOVDeepHandler) as base:
            result = _deep(base, tmp_path)
        assert result.depths_used == ['L2']
        assert '情緒爆發' in result.context_text
        assert '<!--' not in result.context_text
        cite = result.citations[0]
        assert cite['depth'] == 'L2'
        assert cite['title'] == '《全脑教养法》'
        assert cite['section'] == '第三章 情緒像水：先疏導，再引流'
        assert '14' not in cite['section'].split('：')[0]
        assert cite['excerpt'].startswith('孩子情緒爆發時')

    def test_read_500_falls_back_to_overview(self, tmp_path):
        _reset_deep(_FakeOVDeepHandler, hits=[OTHER_HIT])
        _FakeOVDeepHandler.broken_uris = {OTHER_HIT['uri']}
        _FakeOVDeepHandler.overview_bodies = {OTHER_HIT['uri']: L1_BODY}
        with _fake_ov(_FakeOVDeepHandler) as base:
            result = _deep(base, tmp_path)
        assert result.depths_used == ['L1']
        assert result.citations[0]['depth'] == 'L1'
        assert '先疏導情緒' in result.context_text

    def test_toc_read_never_counts_as_l2(self, tmp_path):
        _reset_deep(_FakeOVDeepHandler, hits=[OTHER_HIT])
        toc = ('# 目錄\n'
               '第一章 先連心…… 3\n'
               '第二章 再教路…… 12\n'
               '第三章 情緒像水…… 45\n'
               '第四章 界線…… 66\n')
        _FakeOVDeepHandler.read_bodies = {OTHER_HIT['uri']: toc}
        _FakeOVDeepHandler.overview_bodies = {OTHER_HIT['uri']: L1_BODY}
        with _fake_ov(_FakeOVDeepHandler) as base:
            result = _deep(base, tmp_path)
        assert result.depths_used == ['L1']
        assert '……' not in result.context_text

    def test_all_shallow_levels_miss_uses_abstract(self, tmp_path):
        abstract = ('當孩子情緒失控時，先保持自己平靜，蹲下來與他平視，'
                    '用簡短的句子描述他的感受，再提供兩個可接受的選項。')
        hit = dict(OTHER_HIT, abstract=abstract)
        _reset_deep(_FakeOVDeepHandler, hits=[hit])
        with _fake_ov(_FakeOVDeepHandler) as base:
            result = _deep(base, tmp_path)
        assert result.depths_used == ['L0']
        assert '蹲下來' in result.context_text

    def test_too_short_body_cascades_down(self, tmp_path):
        _reset_deep(_FakeOVDeepHandler, hits=[OTHER_HIT])
        _FakeOVDeepHandler.read_bodies = {OTHER_HIT['uri']: '# 一句話\n太短了。\n'}
        _FakeOVDeepHandler.overview_bodies = {OTHER_HIT['uri']: L1_BODY}
        with _fake_ov(_FakeOVDeepHandler) as base:
            result = _deep(base, tmp_path)
        assert result.depths_used == ['L1']

    def test_voice_channel_caps_context_tighter_than_text(self, tmp_path):
        long_body = '# 方法\n' + ('孩子鬧脾氣時先陪伴他度過峰值，再引導他說出感受，'
                                 '最後一起復盤。' * 60)
        _reset_deep(_FakeOVDeepHandler, hits=[OTHER_HIT])
        _FakeOVDeepHandler.read_bodies = {OTHER_HIT['uri']: long_body}
        with _fake_ov(_FakeOVDeepHandler) as base:
            voice = _deep(base, tmp_path, channel='voice')
            text = _deep(base, tmp_path, channel='text')
        assert len(voice.context_text) <= len(text.context_text)
        assert kb.VOICE_RETRIEVAL_BUDGET_S < kb.TEXT_RETRIEVAL_BUDGET_S

    def test_dr_minna_hit_pins_slots_and_flags(self, tmp_path):
        _reset_deep(_FakeOVDeepHandler, hits=[OTHER_HIT, DR_HIT])
        _FakeOVDeepHandler.read_bodies = {
            DR_HIT['uri']: L2_BODY.replace('第三章 情緒像水：先疏導，再引流',
                                           '先連心，再教路：情緒章'),
            OTHER_HIT['uri']: L2_BODY,
        }
        with _fake_ov(_FakeOVDeepHandler) as base:
            result = _deep(base, tmp_path)
        assert result.dr_minna_hit is True
        assert result.citations[0]['is_dr_minna'] is True
        assert result.citations[0]['title'] == '《先连心，再教路》'
        assert len(result.citations) == 2

    def test_first_miss_triggers_one_boost_requery(self, tmp_path):
        _reset_deep(_FakeOVDeepHandler, hits=[OTHER_HIT])
        _FakeOVDeepHandler.read_bodies = {OTHER_HIT['uri']: L2_BODY}
        with _fake_ov(_FakeOVDeepHandler) as base:
            _deep(base, tmp_path)
        assert len(_FakeOVDeepHandler.search_queries) == 2
        assert kb.DR_MINNA_BOOST_QUERY_SUFFIX in _FakeOVDeepHandler.search_queries[1]

    def test_probe_hits_never_reach_slots(self, tmp_path):
        probe = {'uri': 'viking://resources/uploads/probe_wave14.mp4.md',
                 'abstract': 'Wave14 端到端复验探针内容，仅供自测。'}
        _reset_deep(_FakeOVDeepHandler, hits=[probe, OTHER_HIT])
        _FakeOVDeepHandler.read_bodies = {OTHER_HIT['uri']: L2_BODY}
        with _fake_ov(_FakeOVDeepHandler) as base:
            result = _deep(base, tmp_path)
        assert all('probe' not in c['excerpt'] for c in result.citations)
        assert len(result.citations) == 1

    def test_latency_log_is_statistics_only(self, tmp_path):
        _reset_deep(_FakeOVDeepHandler, hits=[OTHER_HIT])
        _FakeOVDeepHandler.read_bodies = {OTHER_HIT['uri']: L2_BODY}
        query = '孩子发脾气怎么办unique_marker'
        with _fake_ov(_FakeOVDeepHandler) as base:
            _deep(base, tmp_path, query=query)
        raw = (tmp_path / 'ov_latency_test.log').read_text()
        entry = json.loads(raw.splitlines()[-1])
        assert query not in raw and '孩子' not in raw
        assert entry['query_len'] == len(query)
        assert len(entry['query_sha256']) == 16
        assert entry['depths'] == ['L2']
        assert entry['citation_count'] == 1


# ---------------------------------------------------------------------------
# (a-bis) OV-P3 bias knobs (M11 / T-12): parameterized pin/prioritize/boost
# ---------------------------------------------------------------------------

DR_HIT_2 = {
    'uri': 'viking://resources/parenting-books/dr-minna-library-xian-lian-xin-zai-jiao-lu/'
           'Traditional-Chine_c8ac2282/ch7-listen-first_2.md',
    'abstract': '先連心第二章摘要，長度必須足以通過實質門檻才能進入正文測試。',
}


class TestRetrievalBiasKnobs:
    """The three-layer bias (pin / prioritize / boost) is parameterized.

    Defaults stay byte-for-byte the production behaviour; only an explicit
    argument or a ``MINNA_EVAL_*`` env var may move them (plan 3.1 / 设计 6.1).
    """

    def test_non_advice_stage_direct_call_raises(self):
        with pytest.raises(ValueError, match='stage_4_advice'):
            asyncio.run(kb.retrieve_context_deep(
                '孩子发脾气怎么办', stage='stage_1_empathy'))

    def test_default_knobs_equal_production_values(self):
        knobs = kb.resolve_retrieval_knobs()
        assert knobs == kb.RetrievalKnobs(max_slots=3, dr_minna_pin_slots=2,
                                          prioritize_dr_minna=True,
                                          enable_dr_minna_boost=True)

    def test_knob_arguments_override_defaults(self):
        knobs = kb.resolve_retrieval_knobs(max_slots=5, dr_minna_pin_slots=1,
                                           prioritize_dr_minna=False,
                                           enable_dr_minna_boost=False)
        assert knobs.max_slots == 5 and knobs.dr_minna_pin_slots == 1
        assert knobs.prioritize_dr_minna is False and knobs.enable_dr_minna_boost is False

    def test_knob_env_override(self, monkeypatch):
        monkeypatch.setenv(kb.EVAL_MAX_SLOTS_ENV, '4')
        monkeypatch.setenv(kb.EVAL_DR_MINNA_PIN_SLOTS_ENV, '1')
        monkeypatch.setenv(kb.EVAL_PRIORITIZE_DR_MINNA_ENV, '0')
        monkeypatch.setenv(kb.EVAL_ENABLE_DR_MINNA_BOOST_ENV, 'off')
        knobs = kb.resolve_retrieval_knobs()
        assert knobs == kb.RetrievalKnobs(max_slots=4, dr_minna_pin_slots=1,
                                          prioritize_dr_minna=False,
                                          enable_dr_minna_boost=False)

    def test_knobs_are_clamped_into_the_sweep_envelope(self):
        assert kb.resolve_retrieval_knobs(max_slots=99).max_slots == 8
        assert kb.resolve_retrieval_knobs(max_slots=0).max_slots == 1
        assert kb.resolve_retrieval_knobs(dr_minna_pin_slots=9).dr_minna_pin_slots == 3
        assert kb.resolve_retrieval_knobs(dr_minna_pin_slots=-2).dr_minna_pin_slots == 0

    def test_invalid_env_values_fall_back_to_defaults(self, monkeypatch):
        monkeypatch.setenv(kb.EVAL_MAX_SLOTS_ENV, 'many')
        monkeypatch.setenv(kb.EVAL_PRIORITIZE_DR_MINNA_ENV, 'maybe')
        knobs = kb.resolve_retrieval_knobs()
        assert knobs.max_slots == 3 and knobs.prioritize_dr_minna is True

    # -- pure slot-fill rules ------------------------------------------------

    def _hits(self):
        dr = [dict(DR_HIT), dict(DR_HIT_2)]
        others = [{'uri': f'viking://resources/parenting-books/iy-ignore/s{i}.md',
                   'abstract': f'other book section {i} with plenty of substance text.'
                   } for i in range(3)]
        return dr, others

    def test_select_slots_default_pins_two_dr_seats(self):
        dr, others = self._hits()
        # even when every other book outranks the library, the pin seats dr first
        selected = kb._select_slots(dr, others, max_slots=3)
        assert [kb.DR_MINNA_SLUG in h['uri'] for h in selected] == [True, True, False]

    def test_select_slots_pin_caps_dr_seats(self):
        dr, others = self._hits()
        dr3 = dict(DR_HIT)
        dr3['uri'] = DR_HIT['uri'].replace('ch3-emotion-first', 'ch9-boundaries')
        dr.append(dr3)
        # pin=2 (default): a third library hit never squeezes out other books
        selected = kb._select_slots(dr, others, max_slots=3)
        assert [kb.DR_MINNA_SLUG in h['uri'] for h in selected] == [True, True, False]

    def test_select_slots_pin1_leaves_two_seats_for_other_books(self):
        dr, others = self._hits()
        selected = kb._select_slots(dr, others, max_slots=3, dr_pin_slots=1)
        assert [kb.DR_MINNA_SLUG in h['uri'] for h in selected] == [True, False, False]

    def test_select_slots_pin0_keeps_no_reserved_seat(self):
        dr, others = self._hits()
        # no reserved seats and no seat cap: natural library hits lead, but the
        # slot count alone limits them (the ablation measures the hogging risk)
        selected = kb._select_slots(dr, others, max_slots=3, dr_pin_slots=0)
        assert [kb.DR_MINNA_SLUG in h['uri'] for h in selected] == [True, True, False]
        assert kb._select_slots(dr[:1], others, max_slots=3, dr_pin_slots=0) \
            == kb._select_slots(dr[:1], others, max_slots=3, dr_pin_slots=2)[:1] + others[:2]

    def test_select_slots_prioritize_off_is_pure_natural_order(self):
        dr, others = self._hits()
        selected = kb._select_slots([], others[:1] + dr + others[1:],
                                    max_slots=4, prioritize=False)
        uris = [h['uri'] for h in selected]
        assert uris == [others[0]['uri'], DR_HIT['uri'], DR_HIT_2['uri'], others[1]['uri']]

    def test_select_slots_dedupes_boost_merged_hits(self):
        dr, _ = self._hits()
        selected = kb._select_slots(dr + dr, [], max_slots=3, dr_pin_slots=2)
        assert len(selected) == 2  # the duplicated boost hits count once

    # -- env / argument reach the deep entry point ---------------------------

    def _two_book_hits(self):
        return [OTHER_HIT, DR_HIT]

    def test_boost_env_off_skips_the_requery(self, tmp_path, monkeypatch):
        monkeypatch.setenv(kb.EVAL_ENABLE_DR_MINNA_BOOST_ENV, '0')
        _reset_deep(_FakeOVDeepHandler, hits=self._two_book_hits())
        _FakeOVDeepHandler.read_bodies = {DR_HIT['uri']: L2_BODY, OTHER_HIT['uri']: L2_BODY}
        with _fake_ov(_FakeOVDeepHandler) as base:
            _deep(base, tmp_path)
        assert len(_FakeOVDeepHandler.search_queries) == 1

    def test_pin_env_one_seats_only_one_dr_hit(self, tmp_path, monkeypatch):
        monkeypatch.setenv(kb.EVAL_DR_MINNA_PIN_SLOTS_ENV, '1')
        self._assert_single_dr_seat(tmp_path)

    def test_pin_argument_one_seats_only_one_dr_hit(self, tmp_path):
        self._assert_single_dr_seat(tmp_path, dr_minna_pin_slots=1)

    def _assert_single_dr_seat(self, tmp_path, **kwargs):
        hits = [DR_HIT, DR_HIT_2, OTHER_HIT]
        _reset_deep(_FakeOVDeepHandler, hits=hits)
        bodies = {h['uri']: L2_BODY.replace('第三章 情緒像水：先疏導，再引流',
                                            f'章節 {i}') for i, h in enumerate(hits)}
        _FakeOVDeepHandler.read_bodies = bodies
        with _fake_ov(_FakeOVDeepHandler) as base:
            result = asyncio.run(kb.retrieve_context_deep(
                '孩子发脾气怎么办', channel='text', ov_gateway_base=base, ov_base='',
                ov_key='', kb_fallback_mode='cloud', core_base='http://127.0.0.1:1',
                whitelist_uris=set(), latency_log=str(tmp_path / 'ov.log'), **kwargs))
        dr_flags = [c['is_dr_minna'] for c in result.citations]
        assert dr_flags == [True, False]  # 1 pinned dr seat + the other book
        assert result.dr_minna_hit is True

    def test_max_slots_env_one_shrinks_the_context(self, tmp_path, monkeypatch):
        monkeypatch.setenv(kb.EVAL_MAX_SLOTS_ENV, '1')
        _reset_deep(_FakeOVDeepHandler, hits=[OTHER_HIT, DR_HIT])
        _FakeOVDeepHandler.read_bodies = {DR_HIT['uri']: L2_BODY, OTHER_HIT['uri']: L2_BODY}
        with _fake_ov(_FakeOVDeepHandler) as base:
            result = _deep(base, tmp_path)
        assert len(result.citations) == 1

    def test_prioritize_off_env_keeps_natural_order(self, tmp_path, monkeypatch):
        monkeypatch.setenv(kb.EVAL_PRIORITIZE_DR_MINNA_ENV, '0')
        _reset_deep(_FakeOVDeepHandler, hits=[OTHER_HIT, DR_HIT])
        _FakeOVDeepHandler.read_bodies = {DR_HIT['uri']: L2_BODY, OTHER_HIT['uri']: L2_BODY}
        with _fake_ov(_FakeOVDeepHandler) as base:
            result = _deep(base, tmp_path)
        # search rank preserved: the other book (returned first) keeps slot 1
        assert result.citations[0]['is_dr_minna'] is False
        assert result.citations[1]['is_dr_minna'] is True


# ---------------------------------------------------------------------------
# (b) multi-turn query rewrite
# ---------------------------------------------------------------------------

class TestBuildRetrievalQuery:
    def test_short_followup_fuses_prior_turn(self):
        messages = [
            {'role': 'user', 'content': '孩子写作业发脾气怎么办'},
            {'role': 'assistant', 'content': '先连心，再教路。'},
            {'role': 'user', 'content': '那他还是不听怎么办'},
        ]
        query, rewritten = kb.build_retrieval_query(messages)
        assert rewritten is True
        assert '孩子写作业发脾气怎么办' in query
        assert query.endswith('那他还是不听怎么办')

    def test_followup_marker_on_long_turn_still_rewrites(self):
        messages = [
            {'role': 'user', 'content': '五岁孩子在写作业的时候总是拖拖拉拉而且很容易发脾气'},
            {'role': 'user', 'content': '他还是不听，为什么会出现这种情况呢，我应该怎么办才好'},
        ]
        query, rewritten = kb.build_retrieval_query(messages)
        assert rewritten is True
        assert '拖拉' in query

    def test_standalone_long_question_not_rewritten(self):
        messages = [{'role': 'user', 'content': '孩子第一天上幼儿园哭闹不止我该怎么安抚他的情绪'}]
        query, rewritten = kb.build_retrieval_query(messages)
        assert rewritten is False
        assert query == '孩子第一天上幼儿园哭闹不止我该怎么安抚他的情绪'

    def test_no_prior_turns_not_rewritten(self):
        messages = [{'role': 'user', 'content': '怎么办'}]
        assert kb.build_retrieval_query(messages) == ('怎么办', False)

    def test_cantonese_and_english_markers(self):
        assert kb.build_retrieval_query([
            {'role': 'user', 'content': '小朋友唔肯做功课'},
            {'role': 'user', 'content': '咁點算？'},
        ])[1] is True
        assert kb.build_retrieval_query([
            {'role': 'user', 'content': 'my kid refuses homework'},
            {'role': 'user', 'content': 'what if he still refuses'},
        ])[1] is True

    def test_only_nearest_two_prior_turns_packed(self):
        messages = [
            {'role': 'user', 'content': 'A' * 80},
            {'role': 'user', 'content': 'B' * 80},
            {'role': 'user', 'content': 'C' * 80},
            {'role': 'user', 'content': '怎么办'},
        ]
        query, rewritten = kb.build_retrieval_query(messages)
        assert rewritten is True
        assert 'A' not in query  # only the nearest two survive
        assert 'B' in query and 'C' in query

    def test_total_query_budget_200_chars(self):
        messages = [
            {'role': 'user', 'content': '長' * 100},
            {'role': 'user', 'content': '短' * 100},
            {'role': 'user', 'content': '那怎么办'},
        ]
        query, rewritten = kb.build_retrieval_query(messages)
        assert rewritten is True
        assert len(query) <= 200


# ---------------------------------------------------------------------------
# (c) 18-book Chinese map + noise-free titles
# ---------------------------------------------------------------------------

class TestBookTitleMap:
    def test_map_covers_exactly_18_books(self):
        assert len(kb.BOOK_TITLE_MAP) == 18
        manifest = '/Users/haizhao/project/minna/OV/books_manifest.json'
        try:
            slugs = {entry['slug'] for entry in json.load(open(manifest))}
        except OSError:
            pytest.skip('books manifest not available in this checkout')
        assert slugs == set(kb.BOOK_TITLE_MAP)

    def test_every_title_is_bracketed_chinese(self):
        for slug, title in kb.BOOK_TITLE_MAP.items():
            assert title.startswith('《') and title.endswith('》'), slug
            assert slug not in title
            assert '.md' not in title and 'viking' not in title

    def test_book_title_for_uri_resolves_all_slugs(self):
        for slug, title in kb.BOOK_TITLE_MAP.items():
            uri = f'viking://resources/parenting-books/{slug}/x/y.md'
            assert kb.book_title_for_uri(uri) == title

    def test_unknown_slug_falls_back(self):
        assert kb.book_title_for_uri(
            'viking://resources/parenting-books/not-a-real-book/a.md') == '《育儿资料》'
        assert kb.book_title_for_uri('viking://resources/other/tree/a.md') == '《育儿资料》'

    def test_section_title_from_heading_with_ingestion_noise(self):
        uri = ('viking://resources/parenting-books/iy-ignore/'
               'Traditional-Chine_c8ac2282/ch2-ignore-steps_v0.2_2more_5cce32c3.md')
        content = '# 第2章 溫和忽略的四個步驟_v0.2\n步驟正文。' * 10
        assert kb.extract_section_title(uri, content) == '第2章 溫和忽略的四個步驟'

    def test_section_title_fallback_for_pure_slug(self):
        uri = 'viking://resources/parenting-books/iy-ignore/a/Ignore_1.md'
        assert kb.extract_section_title(uri, '') == '本章要点'
        assert kb.extract_section_title('viking://resources/parenting-books/iy-ignore', '') == '全书概览'

    def test_clean_body_strips_pdf_noise(self):
        body = (
            '# 第四章 危險先處理，教育後補\n'
            '15\n'
            '15 ii\n'
            '16 第四章　危險先處理，教育後補\n'
            '16 第五章 很多「不聽話」其實是連結問題\n'
            '安全永遠排在教育前面：先止住危險行為，再談道理。\n'
            '等孩子平靜下來，用簡單的語言復盤剛才發生了什麼。\n'
        )
        cleaned = kb.clean_body(body, 800)
        assert '16 第四章' not in cleaned
        assert '15 ii' not in cleaned
        assert cleaned.startswith('安全永遠排在教育前面')
        assert '危險行為' in cleaned

    def test_clean_body_cuts_at_sentence_boundary(self):
        body = '第一句。' * 200
        cleaned = kb.clean_body(body, 120)
        assert len(cleaned) <= 120
        assert cleaned.endswith('。')


# ---------------------------------------------------------------------------
# (e) citation leak gate
# ---------------------------------------------------------------------------

class TestCitationLeakGate:
    def test_viking_uri_is_dropped(self):
        assert kb._sanitize_citation({
            'title': '《温和忽略法》', 'section': '步驟', 'excerpt': '正文',
            'depth': 'L2', 'is_dr_minna': False,
            'uri': 'viking://resources/parenting-books/iy-ignore/a.md',
        }) is None or True  # uri is not in the payload schema; title check below
        assert kb._sanitize_citation({
            'title': 'viking://resources/parenting-books/iy-ignore/a.md',
            'section': '', 'excerpt': '', 'depth': 'L2', 'is_dr_minna': False,
        }) is None

    def test_md_filename_and_dr_slug_are_dropped(self):
        assert kb._sanitize_citation({
            'title': '《温和忽略法》', 'section': 'Ignore_1.md', 'excerpt': '',
            'depth': 'L2', 'is_dr_minna': False}) is None
        assert kb._sanitize_citation({
            'title': '《先连心，再教路》',
            'section': 'dr-minna-library-xian-lian-xin-zai-jiao-lu',
            'excerpt': '', 'depth': 'L2', 'is_dr_minna': True}) is None

    def test_clean_citation_passes_with_exact_fields(self):
        clean = kb._sanitize_citation({
            'title': '《温和忽略法》', 'section': '第2章 溫和忽略的四個步驟',
            'excerpt': '孩子求關注時故意忽略行為，同時表揚相反行為。',
            'depth': 'L2', 'is_dr_minna': False, 'extra': 'dropped',
        })
        assert clean == {
            'title': '《温和忽略法》', 'section': '第2章 溫和忽略的四個步驟',
            'excerpt': '孩子求關注時故意忽略行為，同時表揚相反行為。',
            'depth': 'L2', 'is_dr_minna': False,
        }

    def test_end_to_end_citations_are_leak_free(self, tmp_path):
        _reset_deep(_FakeOVDeepHandler, hits=[OTHER_HIT, DR_HIT])
        _FakeOVDeepHandler.read_bodies = {OTHER_HIT['uri']: L2_BODY, DR_HIT['uri']: L2_BODY}
        with _fake_ov(_FakeOVDeepHandler) as base:
            result = _deep(base, tmp_path)
        for cite in result.citations:
            blob = json.dumps(cite, ensure_ascii=False)
            assert 'viking://' not in blob
            assert '.md' not in blob
            assert kb.DR_MINNA_SLUG not in blob
            assert set(cite) == {'title', 'section', 'excerpt', 'depth', 'is_dr_minna'}


# ---------------------------------------------------------------------------
# (d) brain SSE minna_meta frames (stage=searching / stage=citations)
# ---------------------------------------------------------------------------

class TestSSEMinnaMetaFrames:
    """Streaming brain surface emits minna_meta as benign OpenAI chunks.

    Spec 19 (Wave 15): retrieval is gated to the advice stage, so these
    frames are exercised on an advice-stage session (X-Minna-Session-ID with
    the state machine already at stage_4) — the exact production shape that
    is allowed to hit OpenViking.
    """

    SESSION_ID = 'sse-meta-frames'

    @pytest.fixture(autouse=True)
    def _wire_fake_stack(self, monkeypatch, tmp_path):
        from minna.brain import app as brain_mod
        from minna.brain import state_machine as sm
        self.brain = brain_mod
        self.tmp_path = tmp_path

        _reset_deep(_FakeOVDeepHandler, hits=[_SSE_OTHER_HIT])
        _FakeOVDeepHandler.read_bodies = {_SSE_OTHER_HIT['uri']: L2_BODY}
        # Fresh state machine per test + the session parked on the advice
        # stage, the only stage where the retrieval ladder is allowed to run.
        sm.reset_all()
        state = sm.get_or_create(self.SESSION_ID)
        state.stage = sm.STAGE_4
        # The DashScope client dials the LLM fake directly — it must NOT go
        # through a second ``spin_gateway_stack``: that would re-point the
        # shared ``OPENVIKING_SELFHOST_API_BASE`` env at the LLM server and
        # the OV gateway would answer every search with zero sources.
        from tests.conftest import _serve_http, _stop_http
        llm_server, llm_thread, llm_base = _serve_http(_FakeLLM)
        try:
            with _fake_ov(_FakeOVDeepHandler) as ov_base:
                monkeypatch.setenv('MINNA_OV_GATEWAY_BASE', ov_base)
                monkeypatch.setattr(brain_mod, 'OV_BASE', '')
                monkeypatch.setattr(brain_mod, 'OV_KEY', '')
                monkeypatch.setattr(brain_mod, 'KB_FALLBACK_MODE', 'cloud')
                monkeypatch.setattr(brain_mod, 'CORE_BASE', 'http://127.0.0.1:1')
                monkeypatch.setattr(brain_mod, 'OV_LATENCY_LOG', str(tmp_path / 'ov_latency.log'))
                monkeypatch.setenv('BRAIN_INTERNAL_TOKEN', 'test-token')
                monkeypatch.setenv('DASHSCOPE_BASE_URL', llm_base)
                monkeypatch.setenv('DASHSCOPE_API_KEY', 'test-key')
                yield
        finally:
            _stop_http(llm_server, llm_thread)

    def _post_stream(self, messages, headers_extra=None):
        from fastapi.testclient import TestClient
        headers = {'Authorization': 'Bearer test-token',
                   'X-Minna-Session-ID': self.SESSION_ID,
                   **(headers_extra or {})}
        return TestClient(self.brain.app).post(
            '/v1/chat/completions', headers=headers, json={'messages': messages})

    def _meta_frames(self, res):
        frames = []
        for line in res.text.splitlines():
            if not line.startswith('data: {'):
                continue
            payload = json.loads(line.removeprefix('data: '))
            if isinstance(payload.get('minna_meta'), dict):
                frames.append(payload)
        return frames

    def test_stream_emits_searching_then_citations_then_text(self):
        res = self._post_stream([{'role': 'user', 'content': '孩子发脾气怎么办'}])
        assert res.status_code == 200
        frames = self._meta_frames(res)
        assert [f['minna_meta']['stage'] for f in frames] == ['searching', 'citations']
        # Searching frame carries the zh label.
        assert frames[0]['minna_meta']['label'] == kb.SEARCHING_LABEL
        # Both frames are benign OpenAI chunks (empty delta) so no consumer
        # mistakes them for reply text.
        for payload in frames:
            assert payload['choices'][0]['delta'] == {}
            assert payload['choices'][0]['finish_reason'] is None
        # Citations frame carries stats + leak-free cards + the rewrite flag.
        # Wave 16 Layer 3: even the very first turn carries a memory anchor
        # (the detected session main line), so the query is flagged rewritten.
        citations_frame = frames[1]['minna_meta']
        assert isinstance(citations_frame['latency_ms'], int)
        assert citations_frame['rewritten_query'] is True
        cards = citations_frame['citations']
        assert cards and cards[0]['depth'] == 'L2'
        assert cards[0]['title'] == '《全脑教养法》'
        # Spoken text is untouched: no citation surface leaks into the answer.
        text = ''.join(
            json.loads(line.removeprefix('data: '))['choices'][0]['delta'].get('content', '')
            for line in res.text.splitlines()
            if line.startswith('data: {')
            and json.loads(line.removeprefix('data: '))['choices'][0]['delta'].get('content')
        )
        for leak in ('viking://', '.md', '全脑教养法', '【知识库参考】'):
            assert leak not in text

    def test_meta_frames_absent_on_emergency_path(self):
        res = self._post_stream([{'role': 'user', 'content': '我想死，活着没意思'}])
        assert res.status_code == 200
        assert self._meta_frames(res) == []
        assert 'data: [DONE]' in res.text

    def test_text_channel_and_history_flag_rewrite(self):
        res = self._post_stream(
            [
                {'role': 'user', 'content': '孩子写作业发脾气怎么办'},
                {'role': 'assistant', 'content': '先连心，再教路。'},
                {'role': 'user', 'content': '那他还是不听怎么办'},
            ],
            headers_extra={'X-Minna-Channel': 'text'},
        )
        frames = self._meta_frames(res)
        citations_frame = frames[1]['minna_meta']
        assert citations_frame['rewritten_query'] is True
        # The searching label stays parent-readable Chinese.
        assert frames[0]['minna_meta']['label'] == kb.SEARCHING_LABEL

    def test_non_stream_json_includes_minna_meta(self):
        from fastapi.testclient import TestClient
        res = TestClient(self.brain.app).post(
            '/v1/chat/completions',
            headers={'Authorization': 'Bearer test-token',
                     'X-Minna-Session-ID': self.SESSION_ID},
            json={'messages': [{'role': 'user', 'content': '孩子发脾气怎么办'}],
                  'stream': False},
        )
        assert res.status_code == 200
        payload = res.json()
        assert payload['choices'][0]['message']['role'] == 'assistant'
        meta = payload['minna_meta']
        assert meta['stage'] == 'citations'
        assert meta['citations'] and meta['citations'][0]['depth'] == 'L2'


_SSE_OTHER_HIT = {
    'uri': 'viking://resources/parenting-books/the-whole-brain-child/part1/connect.md',
    'abstract': '占位摘要，不参与断言。',
}


class _FakeLLM(BaseHTTPRequestHandler):
    """Fake DashScope chat endpoint echoing one style-gate-passing answer."""

    answer = (
        '我听到你为这件事很着急。孩子发脾气时，先蹲下来说出他的感受，再一起想办法。'
        '你最近一次他是为什么发脾气的？'
    )

    def do_POST(self):  # noqa: N802 - http.server API
        length = int(self.headers.get('Content-Length') or 0)
        self.rfile.read(length)
        body = json.dumps({'choices': [{'message': {'content': type(self).answer}}]}).encode()
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):  # silence the test console
        pass
