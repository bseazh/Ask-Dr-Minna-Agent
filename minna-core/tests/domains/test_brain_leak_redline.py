"""Wave11 track-1 redlines: nothing internal ever reaches a parent answer.

Covers the three leak channels observed in production:
(a) E2E verification probes (Wave9 re-verify / Wave10 uploads) absorbed into
    the knowledge context;
(b) viking:// citations echoed back by the LLM into the spoken answer;
(c) English book slugs (missing manifest) in the reference tail or body.

The fake self-host OpenViking and fake DashScope endpoints here are local
HTTPServers so no real service is needed.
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


def _point_selfhost_at(monkeypatch, base: str, tmp_path) -> None:
    """Route the retrieval ladder at a fake self-host and nothing else."""
    monkeypatch.setattr(brain_mod, 'OV_SELFHOST_BASE', base)
    monkeypatch.setattr(brain_mod, 'OV_BASE', '')
    monkeypatch.setattr(brain_mod, 'OV_KEY', '')
    monkeypatch.setattr(brain_mod, 'KB_FALLBACK_MODE', 'cloud')
    monkeypatch.setattr(brain_mod, 'CORE_BASE', 'http://127.0.0.1:1')
    monkeypatch.setattr(brain_mod, 'OV_LATENCY_LOG', str(tmp_path / 'ov_latency.log'))


def _sse_text(res) -> str:
    return ''.join(
        json.loads(line.removeprefix('data: '))['choices'][0]['delta'].get('content', '')
        for line in res.text.splitlines()
        if line.startswith('data: {')
        and json.loads(line.removeprefix('data: '))['choices'][0]['delta'].get('content')
    )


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


def test_retrieve_context_drops_probe_hits(monkeypatch, tmp_path):
    _FakeOVSearchHandler.hits = [PROBE_HIT, BOOK_HIT]
    with _fake_server(_FakeOVSearchHandler) as base:
        _point_selfhost_at(monkeypatch, base, tmp_path)
        context, _ = asyncio.run(brain_mod.retrieve_context('孩子捣乱怎么办'))
    assert 'probe_wave10_check' not in context
    assert '探针' not in context
    assert 'iy-ignore' in context  # the real book hit survives


def test_retrieve_context_probe_in_uri_only_is_dropped(monkeypatch, tmp_path):
    _FakeOVSearchHandler.hits = [{
        'uri': 'viking://resources/uploads/w9-reverify/probe_audio_transcript.md',
        'abstract': 'This transcript contains plenty of real spoken parenting '
                    'content and would look perfectly book-like to a reader.',
    }]
    with _fake_server(_FakeOVSearchHandler) as base:
        _point_selfhost_at(monkeypatch, base, tmp_path)
        context, _ = asyncio.run(brain_mod.retrieve_context('孩子发脾气'))
    assert context == ''


# ---------------------------------------------------------------------------
# (b)+(c) the spoken answer carries no viking:// path and no English slug
# ---------------------------------------------------------------------------

def test_parent_answer_strips_viking_and_slugs(monkeypatch, tmp_path):
    _FakeOVSearchHandler.hits = [
        dict(BOOK_HIT, uri=BOOK_HIT['uri'].replace('iy-ignore', 'iy-time-out-to-calm-down'))]
    _FakeLLMHandler.answer = (
        '我理解你的着急。可以试试冷静角的做法 (出处: viking://resources/parenting-books/'
        'iy-time-out-to-calm-down/a/Ignore_1.md)，也可以借鉴 no-drama-discipline 的思路。'
        '你愿意今天试一次吗？'
    )
    with _fake_server(_FakeOVSearchHandler) as ov_base, _fake_server(_FakeLLMHandler) as llm_base:
        _point_selfhost_at(monkeypatch, ov_base, tmp_path)
        monkeypatch.setenv('BRAIN_INTERNAL_TOKEN', 'test-token')
        monkeypatch.setenv('DASHSCOPE_BASE_URL', llm_base)
        monkeypatch.setenv('DASHSCOPE_API_KEY', 'test-key')
        res = TestClient(brain_mod.app).post(
            '/v1/chat/completions',
            headers={'Authorization': 'Bearer test-token'},
            json={'messages': [{'role': 'user', 'content': '孩子发脾气怎么办'}]})
    assert res.status_code == 200
    text = _sse_text(res)
    assert 'viking://' not in text
    assert 'iy-time-out-to-calm-down' not in text
    assert 'no-drama-discipline' not in text
    assert '出处' not in text
    # The friendly Chinese title tail is appended from the context sources.
    assert '《冷静角：平静下来》' in text


def test_unknown_slug_is_dropped_from_reference_tail(monkeypatch, tmp_path):
    _FakeOVSearchHandler.hits = [{
        'uri': 'viking://resources/parenting-books/some-unmapped-slug/a/page1.md',
        'abstract': 'A real chunk of parenting advice long enough to pass the '
                    'minimum snippet length filter of the retrieval ladder.',
    }]
    _FakeLLMHandler.answer = '我理解你的担心。可以先蹲下来和孩子平视再说话。你愿意试试吗？'
    with _fake_server(_FakeOVSearchHandler) as ov_base, _fake_server(_FakeLLMHandler) as llm_base:
        _point_selfhost_at(monkeypatch, ov_base, tmp_path)
        monkeypatch.setenv('BRAIN_INTERNAL_TOKEN', 'test-token')
        monkeypatch.setenv('DASHSCOPE_BASE_URL', llm_base)
        monkeypatch.setenv('DASHSCOPE_API_KEY', 'test-key')
        res = TestClient(brain_mod.app).post(
            '/v1/chat/completions',
            headers={'Authorization': 'Bearer test-token'},
            json={'messages': [{'role': 'user', 'content': '孩子不理人怎么办'}]})
    text = _sse_text(res)
    assert 'some-unmapped-slug' not in text
    assert '参考书目' not in text  # nothing friendly to cite -> no tail at all


# ---------------------------------------------------------------------------
# unit shapes of the redline helpers
# ---------------------------------------------------------------------------

def test_strip_internal_leaks_shapes():
    strip = brain_mod._strip_internal_leaks
    assert strip('方法很好 (出处: viking://resources/parenting-books/iy-ignore/x.md)。') == '方法很好。'
    assert strip('试试 viking://resources/parenting-books/iy-ignore/x.md 这个方法。') == '试试 这个方法。'
    assert strip('参考 iy-ignore 的做法。') == '参考 的做法。'
    assert strip('试试 time-out 冷静法。') == '试试 time-out 冷静法。'  # real vocabulary, not a slug
    assert strip('我理解你的感受。你愿意试试吗？') == '我理解你的感受。你愿意试试吗？'


def test_all_18_core_books_have_friendly_chinese_titles():
    assert len(brain_mod.BOOK_TITLES_ZH) == 18
    for slug, title in brain_mod.BOOK_TITLES_ZH.items():
        assert re.fullmatch(r'《[^》]+》', title), slug
        assert not re.search(r'[A-Za-z]', title), slug
    # Full coverage against the real ingest manifest when it is available.
    manifest_path = os.environ.get(
        'OPENVIKING_BOOKS_MANIFEST', '/Users/haizhao/project/minna/OV/books_manifest.json')
    if os.path.exists(manifest_path):
        books = json.load(open(manifest_path, encoding='utf-8'))
        missing = {b['slug'] for b in books} - set(brain_mod.BOOK_TITLES_ZH)
        assert not missing, f'slugs missing a friendly title: {sorted(missing)}'
