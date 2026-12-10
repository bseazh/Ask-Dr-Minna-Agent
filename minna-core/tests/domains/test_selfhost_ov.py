"""M1 acceptance: self-hosted OpenViking knowledge through the trusted gateway.

Covers the Spec 10 M1 redlines, rewired for Phase 1 (plan 1.4/1.5):
(a) the live self-hosted service answers /health (read-only, skips offline);
(b) all 18 ingested books are visible in the listing (read-only, skips);
(c) the acceptance questions retrieve hits that carry a book source URI and
    the brain absorbs them without any citation surface (gateway-leg);
(d) a cloud 402 automatically falls through to the self-hosted knowledge;
(e) the worker ingest/delete legs go through the gateway HTTP routes
    (WebDAV-first delete with the legacy API fallback inside the gateway).

The live-service checks skip (not fail) when the instance is not reachable so
the suite stays green on machines without the M1 deployment. Unit-level tests
run against the fake gateway + fake upstream from ``tests.conftest``.

Acceptance runs (and only them) set ``OV_ACCEPTANCE_STRICT=1``: then a live
precondition that is not met fails the case outright instead of skipping, so
an offline instance can no longer pass unnoticed.
"""
from __future__ import annotations

import asyncio
import json
import os
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import httpx
import pytest

from minna.brain import app as brain_mod
from minna.brain.knowledge import retrieve_context_deep

STRICT_ACCEPTANCE = os.environ.get('OV_ACCEPTANCE_STRICT', '').strip() == '1'
BOOKS_MANIFEST = os.environ.get(
    'OPENVIKING_BOOKS_MANIFEST', '/Users/haizhao/project/minna/OV/books_manifest.json')
BOOKS_ROOT = 'viking://resources/parenting-books'
ACCEPTANCE_QUESTIONS = ('Time-out 怎么做才有效', '孩子发脾气怎么先连心再教路')


def _manifest_books() -> list[dict]:
    if not os.path.exists(BOOKS_MANIFEST):
        pytest.skip(f'books manifest not found: {BOOKS_MANIFEST}')
    return json.load(open(BOOKS_MANIFEST, encoding='utf-8'))


def _live_base() -> str:
    """Live instance base from the single source of truth (gateway config)."""
    from minna.ov_gateway import config

    return config.ov_api_base()


def _selfhost_alive() -> bool:
    try:
        r = httpx.get(f'{_live_base()}/health', timeout=3, trust_env=False)
        return r.status_code == 200
    except Exception:
        return False


def _gateway_identity_sees_books() -> bool:
    """True when the gateway's tenant account can list the preset tree.

    The 0.5.6 instance scopes ``viking://resources/`` per account, so until
    the 18 books are re-imported under ``MINNA_OV_ACCOUNT`` (plan step 1.8,
    ``scripts/ov_reimport_books.py``) the gateway identity sees an empty
    library and the live acceptance checks must skip, not fail.
    """
    from minna.ov_gateway import knowledge as ov_knowledge

    try:
        return bool(ov_knowledge.shelf(f"{BOOKS_ROOT}/"))
    except Exception:
        return False


def _skip_or_fail(message: str) -> None:
    """SKIP offline machines by default; FAIL when acceptance demands the live stack."""
    if STRICT_ACCEPTANCE:
        pytest.fail(f'OV_ACCEPTANCE_STRICT=1: {message}')
    pytest.skip(message)


def _require_live_books() -> None:
    if not _selfhost_alive():
        _skip_or_fail(f'self-hosted OpenViking not reachable at {_live_base()}')
    if not _gateway_identity_sees_books():
        _skip_or_fail(
            'preset books not visible under the gateway account on this instance '
            '(still owned by default; run scripts/ov_reimport_books.py after switching)')


def _ov_get_json(path: str) -> dict:
    r = httpx.get(f'{_live_base()}{path}', timeout=10, trust_env=False)
    r.raise_for_status()
    return r.json()


def _ov_search(query: str, limit: int = 6) -> list[dict]:
    from minna.ov_gateway import knowledge as ov_knowledge

    return ov_knowledge.search(query[:200], limit=limit)["sources"]


def _book_hits(query: str) -> list[dict]:
    """Search hits that actually live inside the parenting-books tree."""
    return [h for h in _ov_search(query) if str(h.get('uri', '')).startswith(BOOKS_ROOT)]


def _book_title_for_uri(uri: str, books: list[dict]) -> str | None:
    for b in books:
        if str(uri).startswith(f"{BOOKS_ROOT}/{b['slug']}/"):
            return b['title']
    return None


# ---------------------------------------------------------------------------
# (a) live health
# ---------------------------------------------------------------------------

def test_selfhost_health_live():
    if not _selfhost_alive():
        _skip_or_fail(f'self-hosted OpenViking not reachable at {_live_base()}')
    body = _ov_get_json('/health')
    assert body.get('status') == 'ok'
    assert body.get('healthy') is True
    assert body.get('version')


# ---------------------------------------------------------------------------
# (b) 18 ingested books visible in the listing
# ---------------------------------------------------------------------------

def test_selfhost_lists_all_18_books_live():
    _require_live_books()
    books = _manifest_books()
    assert len(books) == 18
    body = _ov_get_json(f'/api/v1/fs/ls?uri={BOOKS_ROOT}')
    entries = body.get('result', []) or []
    listed = {str(e.get('uri', '')).rstrip('/') for e in entries if e.get('isDir')}
    expected = {f"{BOOKS_ROOT}/{b['slug']}" for b in books}
    missing = expected - listed
    assert not missing, f'books missing from listing: {sorted(missing)}'


# ---------------------------------------------------------------------------
# (c) acceptance questions retrieve book-sourced hits (live) and the brain
#     absorbs them with zero citation surface (fake gateway)
# ---------------------------------------------------------------------------

@pytest.mark.parametrize('question', ACCEPTANCE_QUESTIONS)
def test_acceptance_question_hits_book_with_source(question):
    _require_live_books()
    books = _manifest_books()
    hits = _book_hits(question)
    assert len(hits) > 0, f'no parenting-book hit for: {question}'
    sourced = [(h, _book_title_for_uri(str(h.get('uri', '')), books)) for h in hits]
    sourced = [(h, title) for h, title in sourced if title]
    assert sourced, f'book hits carry no manifest source for: {question}'


def test_acceptance_question_brain_context_has_no_citation(fake_ov_gateway, monkeypatch, tmp_path):
    """Spec 17: retrieval through the gateway feeds the brain, never the parent."""
    monkeypatch.setattr(brain_mod, 'OV_BASE', '')
    monkeypatch.setattr(brain_mod, 'OV_KEY', '')
    monkeypatch.setattr(brain_mod, 'KB_FALLBACK_MODE', 'selfhosted')
    monkeypatch.setattr(brain_mod, 'CORE_BASE', 'http://127.0.0.1:1')
    log_file = tmp_path / 'ov_latency.log'
    monkeypatch.setattr(brain_mod, 'OV_LATENCY_LOG', str(log_file))

    result = asyncio.run(retrieve_context_deep(
        '孩子发脾气怎么先连心再教路', channel='text', stage='stage_4_advice',
        ov_gateway_base=fake_ov_gateway, ov_base='', ov_key='',
        kb_fallback_mode='selfhosted', core_base='http://127.0.0.1:1',
        whitelist_uris=set(), latency_log=str(log_file)))
    assert '【知识库参考】' in result.context_text
    assert 'viking://' not in result.context_text
    assert result.citations and all('viking://' not in json.dumps(c) for c in result.citations)


# ---------------------------------------------------------------------------
# (d) cloud 402 -> automatic switch to self-hosted knowledge
# ---------------------------------------------------------------------------

class _Always402Handler(BaseHTTPRequestHandler):
    hit_count = 0  # class-level request counter (Spec 13: proves priority order)

    def do_POST(self):  # noqa: N802 - http.server API
        type(self).hit_count += 1
        length = int(self.headers.get('Content-Length') or 0)
        if length:
            self.rfile.read(length)
        payload = json.dumps({'error': {'code': 'QUOTA_EXCEEDED'}}).encode()
        self.send_response(402)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, *args):  # silence the test console
        pass


@pytest.fixture()
def cloud_402_base():
    server = HTTPServer(('127.0.0.1', 0), _Always402Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f'http://127.0.0.1:{server.server_address[1]}'
    server.shutdown()
    thread.join(timeout=5)


def test_cloud_402_automatically_switches_to_selfhost(cloud_402_base, fake_ov_gateway,
                                                      monkeypatch, tmp_path):
    monkeypatch.setattr(brain_mod, 'OV_BASE', cloud_402_base)  # paid quota exhausted (402)
    monkeypatch.setattr(brain_mod, 'OV_KEY', 'exhausted-key')
    monkeypatch.setattr(brain_mod, 'KB_FALLBACK_MODE', 'cloud')
    log_file = tmp_path / 'ov_latency.log'
    monkeypatch.setattr(brain_mod, 'OV_LATENCY_LOG', str(log_file))

    result = asyncio.run(retrieve_context_deep(
        'Time-out 怎么做才有效', channel='text', stage='stage_4_advice',
        ov_gateway_base=fake_ov_gateway, ov_base=cloud_402_base, ov_key='exhausted-key',
        kb_fallback_mode='cloud', core_base='http://127.0.0.1:1',
        whitelist_uris=set(), latency_log=str(log_file)))
    # The knowledge must come from the self-hosted books, not the failed cloud.
    assert '【知识库参考】' in result.context_text
    assert 'viking://' not in result.context_text
    record = json.loads(log_file.read_text(encoding='utf-8').strip().splitlines()[-1])
    assert record['mode'] == 'selfhosted'
    assert record['status'] == 'ok'
    # Privacy redline still holds on the fallback path.
    assert 'query' not in record or record.get('query') in (None, '')


def test_unpublish_delisting_stops_the_hit(fake_ov_gateway, fake_ov_seen, monkeypatch, tmp_path):
    """FC-16 撤回发布后不再命中: once a published URI is delisted, the gateway
    allowlist drops its hits the same turn; preset books stay retrievable.

    Exercises the brain's whitelist fetch (CORE_BASE) + the 15s TTL cache
    reset + the retrieval allowlist, all through the real gateway HTTP shape.
    """
    from urllib.parse import urlparse

    from tests.conftest import _serve_http, _stop_http

    uploaded_hit = {
        'uri': 'viking://resources/uploads/revoked-doc.md',
        'abstract': '这份文档曾通过审核进入发布白名单，撤回后不应再被检索命中。',
        'score': 0.9,
    }
    preset_hit = {
        'uri': 'viking://resources/parenting-books/iy-ignore/p1.md',
        'abstract': '先连接情绪，再处理行为。',
        'score': 0.8,
    }
    fake_ov_seen['handler'].search_sources = [uploaded_hit, preset_hit]
    preset_uri = preset_hit['uri']
    uploaded_uri = uploaded_hit['uri']

    class _WhitelistHandler(BaseHTTPRequestHandler):
        uris: list = []

        def do_GET(self):  # noqa: N802 - http.server API
            if urlparse(self.path).path != '/api/v1/internal/knowledge/whitelist':
                self._json(404, {'error': 'not found'})
                return
            self._json(200, {'published_uris': list(type(self).uris)})

        def _json(self, code: int, payload: dict) -> None:
            body = json.dumps(payload).encode()
            self.send_response(code)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):  # silence the test console
            pass

    wl_server, wl_thread, wl_base = _serve_http(_WhitelistHandler)
    log_file = tmp_path / 'ov_latency.log'
    try:
        monkeypatch.setattr(brain_mod, 'CORE_BASE', wl_base)
        _WhitelistHandler.uris = [uploaded_uri]
        brain_mod._whitelist_cache.update({'uris': None, 'ts': 0.0})
        whitelist = asyncio.run(brain_mod._published_whitelist())
        assert whitelist == {uploaded_uri}

        def _retrieve(whitelist_uris):
            return asyncio.run(retrieve_context_deep(
                '孩子发脾气怎么办', channel='text', stage='stage_4_advice',
                ov_gateway_base=fake_ov_gateway, ov_base='', ov_key='',
                kb_fallback_mode='selfhosted', core_base=wl_base,
                whitelist_uris=whitelist_uris,
                latency_log=str(log_file)))

        published = _retrieve(whitelist)
        assert uploaded_uri not in published.context_text  # context never leaks URIs
        assert published.context_text.count('- ') == 2  # both hits drilled

        # Delist: the published whitelist drops the URI, TTL expires, and the
        # very next turn must not retrieve it any more.
        _WhitelistHandler.uris = []
        brain_mod._whitelist_cache.update({'uris': None, 'ts': 0.0})
        revoked_allowlist = asyncio.run(brain_mod._published_whitelist())
        assert revoked_allowlist == set()  # the failed fetch never cached a stale set
        revoked = _retrieve(revoked_allowlist)
        assert revoked.context_text.count('- ') == 1  # only the preset book survives
        assert revoked.citations and revoked.citations[0]['title'] != ''
        record = json.loads(log_file.read_text(encoding='utf-8').strip().splitlines()[-1])
        assert record['mode'] == 'selfhosted' and record['status'] == 'ok'
    finally:
        brain_mod._whitelist_cache.update({'uris': None, 'ts': 0.0})
        _stop_http(wl_server, wl_thread)


def test_gateway_down_falls_back_to_local_kb(fake_ov_gateway, monkeypatch, tmp_path):
    """Gateway absent + cloud absent -> minna-core local KB stays the final fallback."""
    log_file = tmp_path / 'ov_latency.log'
    monkeypatch.setattr(brain_mod, 'OV_LATENCY_LOG', str(log_file))

    result = asyncio.run(retrieve_context_deep(
        '孩子发脾气怎么先连心再教路', channel='text', stage='stage_4_advice',
        ov_gateway_base='http://127.0.0.1:1',  # closed port: gateway down
        ov_base='', ov_key='',
        kb_fallback_mode='cloud', core_base='http://127.0.0.1:1',  # no minna-core either
        whitelist_uris=set(), latency_log=str(log_file)))
    assert result.context_text == ''  # degraded but never crashes the answer path
    record = json.loads(log_file.read_text(encoding='utf-8').strip().splitlines()[-1])
    assert record['status'].startswith('selfhost_error:')


# ---------------------------------------------------------------------------
# Spec 17: spoken book citations are gone (slug -> title tail machinery removed)
# ---------------------------------------------------------------------------

def test_brain_has_no_citation_machinery():
    """Spec 17 redline: no slug/title map survives on the brain module."""
    assert not hasattr(brain_mod, '_book_title_map')
    assert not hasattr(brain_mod, '_source_titles')
    assert not hasattr(brain_mod, 'BOOK_TITLES_ZH')
    # Phase 1: the brain holds no direct OpenViking base any more.
    assert not hasattr(brain_mod, 'OV_SELFHOST_BASE')


# ---------------------------------------------------------------------------
# Spec 13 T1.1 rewired: worker ingest/delete legs through the gateway routes
# ---------------------------------------------------------------------------

def test_worker_gateway_config_resolution(monkeypatch):
    """MINNA_OV_GATEWAY_BASE -> MINNA_CORE_API_BASE -> default; token via env."""
    from minna.ov_gateway import config

    for key in ("MINNA_OV_GATEWAY_BASE", "MINNA_CORE_API_BASE"):
        monkeypatch.delenv(key, raising=False)
    assert config.gateway_base() == "http://127.0.0.1:18110"
    monkeypatch.setenv("MINNA_CORE_API_BASE", "http://127.0.0.1:19998/")
    assert config.gateway_base() == "http://127.0.0.1:19998"
    monkeypatch.setenv("MINNA_OV_GATEWAY_BASE", "http://127.0.0.1:19997 ")
    assert config.gateway_base() == "http://127.0.0.1:19997"  # explicit wins
    # An explicit empty string keeps the gateway leg off (tests / circuit break).
    monkeypatch.setenv("MINNA_OV_GATEWAY_BASE", "")
    assert config.gateway_base() == ""


def _spin_gateway_with(upstream_handler_cls, monkeypatch):
    """Gateway (real HTTP) in front of a custom fake upstream; returns (base, stop)."""
    from tests.conftest import _FakeOVUpstreamHandler, _serve_fastapi
    from minna.api.app import create_app

    _FakeOVUpstreamHandler.seen = []
    _FakeOVUpstreamHandler.seen_auth = []
    _FakeOVUpstreamHandler.seen_webdav_deletes = []
    _FakeOVUpstreamHandler.seen_api_deletes = []
    server = HTTPServer(("127.0.0.1", 0), upstream_handler_cls)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    monkeypatch.setenv("OPENVIKING_SELFHOST_API_BASE", f"http://127.0.0.1:{server.server_address[1]}")
    monkeypatch.setenv("OPENVIKING_ROOT_API_KEY", "test-root-key")
    monkeypatch.setenv("MINNA_CORE_INTERNAL_TOKEN", "test-internal-token")
    monkeypatch.setenv("KB_FALLBACK_MODE", "selfhosted")
    monkeypatch.setenv("MINNA_OV_GATEWAY_BASE", "")
    monkeypatch.setenv("MINNA_CORE_API_BASE", "")
    for key in ("OPENVIKING_CLOUD_API_BASE", "OPENVIKING_CLOUD_SPACE_API_KEY"):
        monkeypatch.delenv(key, raising=False)
    gw_server, gw_thread, gw_base = _serve_fastapi(create_app())
    monkeypatch.setenv("MINNA_OV_GATEWAY_BASE", gw_base)

    def stop():
        gw_server.should_exit = True
        gw_thread.join(timeout=10)
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)

    return gw_base, stop


def test_ov_ingest_selfhost_priority_real_uri(monkeypatch):
    """selfhosted mode ingests via the gateway first (cloud 402 never contacted)."""
    from tests.conftest import _FakeOVUpstreamHandler
    from minna.worker import ov_ingest

    cloud = HTTPServer(("127.0.0.1", 0), _Always402Handler)
    cloud_thread = threading.Thread(target=cloud.serve_forever, daemon=True)
    cloud_thread.start()
    _Always402Handler.hit_count = 0
    monkeypatch.setenv("OPENVIKING_CLOUD_API_BASE", f"http://127.0.0.1:{cloud.server_address[1]}")
    monkeypatch.setenv("OPENVIKING_CLOUD_SPACE_API_KEY", "exhausted-key")
    monkeypatch.setattr(ov_ingest, "POLL_INTERVAL_SECONDS", 0.01)
    _, stop = _spin_gateway_with(_FakeOVUpstreamHandler, monkeypatch)
    try:
        result = ov_ingest.upload_resource(filename="guide.md", content=b"hello wave8", version_id="ver_ov1")
    finally:
        stop()
        cloud.shutdown()
        cloud_thread.join(timeout=5)

    assert result["mode"] == "selfhosted"
    assert result["degraded"] is False
    assert result["uri"] == _FakeOVUpstreamHandler.root_uri  # the real returned URI
    assert result["uri"].startswith("viking://")
    # Self-host priority: the known-402 cloud was never even contacted.
    assert _Always402Handler.hit_count == 0


def test_ov_ingest_gateway_unreachable_degrades_with_marker(monkeypatch):
    """Gateway down + no cloud -> local:// with an explicit degraded marker."""
    from minna.worker import ov_ingest

    monkeypatch.setenv("KB_FALLBACK_MODE", "selfhosted")
    monkeypatch.setenv("MINNA_OV_GATEWAY_BASE", "http://127.0.0.1:1")  # closed port
    monkeypatch.setenv("MINNA_CORE_INTERNAL_TOKEN", "test-internal-token")
    for key in ("OPENVIKING_CLOUD_API_BASE", "OPENVIKING_CLOUD_SPACE_API_KEY"):
        monkeypatch.delenv(key, raising=False)
    result = ov_ingest.upload_resource(filename="guide.md", content=b"x", version_id="ver_ov2")
    assert result["mode"] == "local"
    assert result["degraded"] is True
    assert result["uri"] == "local://kb/ver_ov2"
    assert result["attempts"] and result["attempts"][0].startswith("selfhosted:")  # explicit marker


def test_remove_resource_selfhost_uses_webdav_delete(monkeypatch):
    """Spec 15 fix rewired: unpublish delete goes through the gateway, WebDAV first."""
    from tests.conftest import _FakeOVUpstreamHandler
    from minna.worker import ov_ingest

    _, stop = _spin_gateway_with(_FakeOVUpstreamHandler, monkeypatch)
    try:
        result = ov_ingest.remove_resource(uri="viking://resources/uploads/gone.md", version_id="ver_ov3")
    finally:
        stop()
    assert result["mode"] == "selfhosted"
    assert result["deleted"] is True
    assert result["audited"] is True
    assert result["reason"] == ""  # a real WebDAV delete, not an already-gone 404
    # WebDAV 直删命中，且无需再降级到 API DELETE。
    assert _FakeOVUpstreamHandler.seen_webdav_deletes == ["/webdav/resources/uploads/gone.md"]
    assert _FakeOVUpstreamHandler.seen_api_deletes == []


def test_remove_resource_webdav_404_is_idempotent_success(monkeypatch):
    """A 404 from WebDAV means the orphan is already gone — still a success."""
    from tests.conftest import _FakeOVUpstreamHandler
    from minna.worker import ov_ingest

    _FakeOVUpstreamHandler.seen_webdav_deletes = []
    _FakeOVUpstreamHandler.seen_api_deletes = []

    class GoneHandler(_FakeOVUpstreamHandler):
        def do_DELETE(self):  # noqa: N802 - http.server API
            self._record("DELETE", self.path, b"")
            if self.path.startswith("/webdav/resources/"):
                self.seen_webdav_deletes.append(self.path)
                self._no_content(404)
                return
            self._json(404, {"error": "not found"})

    _, stop = _spin_gateway_with(GoneHandler, monkeypatch)
    try:
        result = ov_ingest.remove_resource(uri="viking://resources/uploads/gone.md", version_id="ver_ov4")
    finally:
        stop()
    assert result["deleted"] is True
    # The gateway's already_gone marker must reach the audit line: a bare
    # empty reason would make "idempotent success" indistinguishable from a
    # real delete in the worker audit trail.
    assert result["reason"] == "already gone"


def test_remove_resource_falls_back_to_api_delete_when_webdav_missing(monkeypatch):
    """Capability probe: a WebDAV 405 instance falls through to the API DELETE."""
    from tests.conftest import _FakeOVUpstreamHandler
    from minna.worker import ov_ingest

    _FakeOVUpstreamHandler.seen_webdav_deletes = []
    _FakeOVUpstreamHandler.seen_api_deletes = []

    class LegacyOnlyHandler(_FakeOVUpstreamHandler):
        """Mimics the pre-WebDAV shape: WebDAV 405, query-param API DELETE 200."""

        def do_DELETE(self):  # noqa: N802 - http.server API
            self._record("DELETE", self.path, b"")
            if self.path.startswith("/webdav/resources/"):
                self.seen_webdav_deletes.append(self.path)
                self._json(405, {"error": "method not allowed"})
                return
            super().do_DELETE()

    _, stop = _spin_gateway_with(LegacyOnlyHandler, monkeypatch)
    try:
        result = ov_ingest.remove_resource(uri="viking://resources/uploads/old.md", version_id="ver_ov5")
    finally:
        stop()
    assert result["deleted"] is True
    assert result["mode"] == "selfhosted"
    assert _FakeOVUpstreamHandler.seen_webdav_deletes == ["/webdav/resources/uploads/old.md"]
    assert _FakeOVUpstreamHandler.seen_api_deletes == ["viking://resources/uploads/old.md"]
