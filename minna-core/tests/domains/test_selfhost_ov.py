"""M1 acceptance: self-hosted OpenViking (:1933) with 18 real parenting books.

Covers the Spec 10 M1 redlines:
(a) the self-hosted service answers /health on 127.0.0.1:1933;
(b) all 18 ingested books are visible in the listing;
(c) the two acceptance questions retrieve >0 hits that carry a book source URI;
(d) a cloud 402 automatically falls through to the self-hosted knowledge.

The live-service tests skip (not fail) when the server is not reachable so the
suite stays green on machines without the M1 deployment.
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

SELFHOST_BASE = os.environ.get('OPENVIKING_SELFHOST_API_BASE', 'http://127.0.0.1:1933').rstrip('/')
BOOKS_MANIFEST = os.environ.get(
    'OPENVIKING_BOOKS_MANIFEST', '/Users/haizhao/project/minna/OV/books_manifest.json')
BOOKS_ROOT = 'viking://resources/parenting-books'
ACCEPTANCE_QUESTIONS = ('Time-out 怎么做才有效', '孩子发脾气怎么先连心再教路')


def _manifest_books() -> list[dict]:
    if not os.path.exists(BOOKS_MANIFEST):
        pytest.skip(f'books manifest not found: {BOOKS_MANIFEST}')
    return json.load(open(BOOKS_MANIFEST, encoding='utf-8'))


def _selfhost_alive() -> bool:
    try:
        r = httpx.get(f'{SELFHOST_BASE}/health', timeout=3, trust_env=False)
        return r.status_code == 200
    except Exception:
        return False


def _ov_get_json(path: str) -> dict:
    r = httpx.get(f'{SELFHOST_BASE}{path}', timeout=10, trust_env=False)
    r.raise_for_status()
    return r.json()


def _ov_search(query: str, limit: int = 6) -> list[dict]:
    r = httpx.post(f'{SELFHOST_BASE}/api/v1/search/search',
                   json={'query': query[:200], 'limit': limit}, timeout=20, trust_env=False)
    r.raise_for_status()
    return (r.json().get('result', {}) or {}).get('resources', []) or []


def _book_hits(query: str) -> list[dict]:
    """Search hits that actually live inside the parenting-books tree."""
    return [h for h in _ov_search(query) if str(h.get('uri', '')).startswith(BOOKS_ROOT)]


def _book_title_for_uri(uri: str, books: list[dict]) -> str | None:
    for b in books:
        if str(uri).startswith(f"{BOOKS_ROOT}/{b['slug']}/"):
            return b['title']
    return None


# ---------------------------------------------------------------------------
# (a) health on :1933
# ---------------------------------------------------------------------------

def test_selfhost_health_on_1933():
    if not _selfhost_alive():
        pytest.skip(f'self-hosted OpenViking not reachable at {SELFHOST_BASE}')
    body = _ov_get_json('/health')
    assert body.get('status') == 'ok'
    assert body.get('healthy') is True
    assert body.get('version')


# ---------------------------------------------------------------------------
# (b) 18 ingested books visible in the listing
# ---------------------------------------------------------------------------

def test_selfhost_lists_all_18_books():
    if not _selfhost_alive():
        pytest.skip(f'self-hosted OpenViking not reachable at {SELFHOST_BASE}')
    books = _manifest_books()
    assert len(books) == 18
    body = _ov_get_json(f'/api/v1/fs/ls?uri={BOOKS_ROOT}')
    entries = body.get('result', []) or []
    listed = {str(e.get('uri', '')).rstrip('/') for e in entries if e.get('isDir')}
    expected = {f"{BOOKS_ROOT}/{b['slug']}" for b in books}
    missing = expected - listed
    assert not missing, f'books missing from listing: {sorted(missing)}'


# ---------------------------------------------------------------------------
# (c) both acceptance questions retrieve hits with a book source
# ---------------------------------------------------------------------------

@pytest.mark.parametrize('question', ACCEPTANCE_QUESTIONS)
def test_acceptance_question_hits_book_with_source(question, monkeypatch):
    if not _selfhost_alive():
        pytest.skip(f'self-hosted OpenViking not reachable at {SELFHOST_BASE}')
    books = _manifest_books()
    hits = _book_hits(question)
    assert len(hits) > 0, f'no parenting-book hit for: {question}'
    sourced = [(h, _book_title_for_uri(str(h.get('uri', '')), books)) for h in hits]
    sourced = [(h, title) for h, title in sourced if title]
    assert sourced, f'book hits carry no manifest source for: {question}'
    # The brain retrieval ladder must expose the source URI so answers can cite the book.
    monkeypatch.setattr(brain_mod, 'OV_SELFHOST_BASE', SELFHOST_BASE)
    monkeypatch.setattr(brain_mod, 'OV_BASE', '')
    monkeypatch.setattr(brain_mod, 'OV_KEY', '')
    monkeypatch.setattr(brain_mod, 'KB_FALLBACK_MODE', 'cloud')
    context, _ = asyncio.run(brain_mod.retrieve_context(question))
    assert '出处: viking://resources/parenting-books/' in context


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


def test_cloud_402_automatically_switches_to_selfhost(cloud_402_base, monkeypatch, tmp_path):
    if not _selfhost_alive():
        pytest.skip(f'self-hosted OpenViking not reachable at {SELFHOST_BASE}')
    monkeypatch.setattr(brain_mod, 'OV_SELFHOST_BASE', SELFHOST_BASE)
    monkeypatch.setattr(brain_mod, 'OV_BASE', cloud_402_base)  # paid quota exhausted (402)
    monkeypatch.setattr(brain_mod, 'OV_KEY', 'exhausted-key')
    monkeypatch.setattr(brain_mod, 'KB_FALLBACK_MODE', 'cloud')
    log_file = tmp_path / 'ov_latency.log'
    monkeypatch.setattr(brain_mod, 'OV_LATENCY_LOG', str(log_file))

    context, _ = asyncio.run(brain_mod.retrieve_context('Time-out 怎么做才有效'))
    # The knowledge must come from the self-hosted books, not the failed cloud.
    assert '出处: viking://resources/parenting-books/' in context
    record = json.loads(log_file.read_text(encoding='utf-8').strip().splitlines()[-1])
    assert record['mode'] == 'selfhosted'
    assert record['status'] == 'ok'
    # Privacy redline still holds on the fallback path.
    assert 'query' not in record or record.get('query') in (None, '')


def test_selfhost_down_falls_back_to_local_kb(monkeypatch, tmp_path):
    """Self-host absent + cloud absent -> minna-core local KB stays the final fallback."""
    monkeypatch.setattr(brain_mod, 'OV_SELFHOST_BASE', 'http://127.0.0.1:1')  # closed port
    monkeypatch.setattr(brain_mod, 'OV_BASE', '')
    monkeypatch.setattr(brain_mod, 'OV_KEY', '')
    monkeypatch.setattr(brain_mod, 'KB_FALLBACK_MODE', 'cloud')
    monkeypatch.setattr(brain_mod, 'CORE_BASE', 'http://127.0.0.1:1')  # no minna-core either
    log_file = tmp_path / 'ov_latency.log'
    monkeypatch.setattr(brain_mod, 'OV_LATENCY_LOG', str(log_file))

    context, _ = asyncio.run(brain_mod.retrieve_context('孩子发脾气怎么先连心再教路'))
    assert context == ''  # degraded but never crashes the answer path
    record = json.loads(log_file.read_text(encoding='utf-8').strip().splitlines()[-1])
    assert record['status'].startswith('selfhost_error:')


# ---------------------------------------------------------------------------
# M1 spoken book citations (slug -> real book title in the answer tail)
# ---------------------------------------------------------------------------

def test_source_titles_map_slug_to_manifest_book(monkeypatch):
    if not os.path.exists(BOOKS_MANIFEST):
        pytest.skip(f'books manifest not found: {BOOKS_MANIFEST}')
    monkeypatch.setenv('OPENVIKING_BOOKS_MANIFEST', BOOKS_MANIFEST)
    monkeypatch.setattr(brain_mod._book_title_map, '_cache', None)
    context = (
        '- Time out works best when ... (出处: viking://resources/parenting-books/iy-time-out-to-calm-down/Incredible_Years/x.md)\n'
        '- 先連心，再教路 ... (出处: viking://resources/parenting-books/dr-minna-library-xian-lian-xin-zai-jiao-lu/Dr-Minna-Library/y.md)'
    )
    titles = brain_mod._source_titles(context)
    # Wave11: the builtin friendly Chinese table is authoritative — the verbose
    # manifest titles never reach the spoken reference tail.
    assert titles == ['《冷静角：平静下来》', '《先连心，再教路》']


def test_source_titles_dedupes_and_caps_at_two(monkeypatch):
    context = '\n'.join(
        f'- chunk {i} (出处: viking://resources/parenting-books/iy-ignore/page{i}.md)' for i in range(5))
    assert brain_mod._source_titles(context) == ['《刻意忽视法》']


def test_source_titles_drop_unmapped_slug():
    """An English slug must never fall through to the spoken tail (Wave11)."""
    context = '- chunk (出处: viking://resources/parenting-books/totally-unknown-book/x.md)'
    assert brain_mod._source_titles(context) == []


# ---------------------------------------------------------------------------
# Spec 13 T1.1: ov_ingest selfhost-first ingest (fake :1933 + 402 cloud)
# ---------------------------------------------------------------------------

def test_selfhost_base_env_compat_and_default(monkeypatch):
    """Both env names resolve; selfhosted mode defaults to 127.0.0.1:1933."""
    from minna.worker import ov_ingest

    for key in ("OPENVIKING_SELFHOST_API_BASE", "OPENVIKING_SELFHOST_BASE", "KB_FALLBACK_MODE"):
        monkeypatch.delenv(key, raising=False)
    assert ov_ingest.selfhost_base() == ""  # local mode, nothing configured
    monkeypatch.setenv("KB_FALLBACK_MODE", "selfhosted")
    assert ov_ingest.selfhost_base() == "http://127.0.0.1:1933"  # Spec 13 default
    monkeypatch.setenv("OPENVIKING_SELFHOST_BASE", "http://127.0.0.1:19999 ")  # legacy name
    assert ov_ingest.selfhost_base() == "http://127.0.0.1:19999"
    monkeypatch.setenv("OPENVIKING_SELFHOST_API_BASE", "http://127.0.0.1:1933")
    assert ov_ingest.selfhost_base() == "http://127.0.0.1:1933"  # API_BASE wins


def test_ov_ingest_selfhost_priority_real_uri_and_keyless(monkeypatch):
    """selfhosted mode hits :1933 first (cloud 402 never contacted), key-less."""
    from minna.worker import ov_ingest
    from tests.conftest import _FakeSelfhostOVHandler

    _FakeSelfhostOVHandler.seen_auth = []
    server = HTTPServer(("127.0.0.1", 0), _FakeSelfhostOVHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    selfhost_base = f"http://127.0.0.1:{server.server_address[1]}"
    cloud = HTTPServer(("127.0.0.1", 0), _Always402Handler)
    cloud_thread = threading.Thread(target=cloud.serve_forever, daemon=True)
    cloud_thread.start()
    cloud_base = f"http://127.0.0.1:{cloud.server_address[1]}"
    _Always402Handler.hit_count = 0
    monkeypatch.setenv("KB_FALLBACK_MODE", "selfhosted")
    monkeypatch.setenv("OPENVIKING_SELFHOST_API_BASE", selfhost_base)
    monkeypatch.delenv("OPENVIKING_SELFHOST_BASE", raising=False)
    monkeypatch.delenv("OPENVIKING_SELFHOST_KEY", raising=False)
    monkeypatch.setenv("OPENVIKING_CLOUD_API_BASE", cloud_base)  # known-402 cloud
    monkeypatch.setenv("OPENVIKING_CLOUD_SPACE_API_KEY", "exhausted-key")
    monkeypatch.setattr(ov_ingest, "POLL_INTERVAL_SECONDS", 0.01)
    try:
        result = ov_ingest.upload_resource(filename="guide.md", content=b"hello wave8", version_id="ver_ov1")
    finally:
        server.shutdown()
        thread.join(timeout=5)
        cloud.shutdown()
        cloud_thread.join(timeout=5)

    assert result["mode"] == "selfhosted"
    assert result["degraded"] is False
    assert result["uri"] == _FakeSelfhostOVHandler.root_uri  # the real returned URI
    assert result["uri"].startswith("viking://")
    # The key-less self-host contract: no Authorization header may reach :1933.
    assert _FakeSelfhostOVHandler.seen_auth and all(h is None for h in _FakeSelfhostOVHandler.seen_auth)
    # Self-host priority: the known-402 cloud was never even contacted.
    assert _Always402Handler.hit_count == 0


def test_ov_ingest_selfhost_unreachable_degrades_with_marker(monkeypatch):
    """Self-host down + no cloud -> local:// with an explicit degraded marker."""
    from minna.worker import ov_ingest

    monkeypatch.setenv("KB_FALLBACK_MODE", "selfhosted")
    monkeypatch.setenv("OPENVIKING_SELFHOST_API_BASE", "http://127.0.0.1:1")  # closed port
    for key in ("OPENVIKING_SELFHOST_BASE", "OPENVIKING_SELFHOST_KEY",
                "OPENVIKING_CLOUD_API_BASE", "OPENVIKING_CLOUD_SPACE_API_KEY"):
        monkeypatch.delenv(key, raising=False)
    result = ov_ingest.upload_resource(filename="guide.md", content=b"x", version_id="ver_ov2")
    assert result["mode"] == "local"
    assert result["degraded"] is True
    assert result["uri"] == "local://kb/ver_ov2"
    assert result["attempts"] and result["attempts"][0].startswith("selfhosted:")  # explicit marker


def test_remove_resource_selfhost_uses_webdav_delete(monkeypatch):
    """Spec 15 fix: unpublish delete goes through the WebDAV plane (204).

    The online OpenViking instance has no DELETE on /api/v1/resources
    (405/404); its WebDAV resources namespace — the same storage plane
    temp_upload writes into — accepts DELETE and returns 204.
    """
    from minna.worker import ov_ingest
    from tests.conftest import _FakeSelfhostOVHandler

    _FakeSelfhostOVHandler.seen_auth = []
    _FakeSelfhostOVHandler.seen_webdav_deletes = []
    _FakeSelfhostOVHandler.seen_api_deletes = []
    server = HTTPServer(("127.0.0.1", 0), _FakeSelfhostOVHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    monkeypatch.setenv("KB_FALLBACK_MODE", "selfhosted")
    monkeypatch.setenv("OPENVIKING_SELFHOST_API_BASE", f"http://127.0.0.1:{server.server_address[1]}")
    monkeypatch.delenv("OPENVIKING_SELFHOST_KEY", raising=False)
    monkeypatch.delenv("OPENVIKING_CLOUD_API_BASE", raising=False)
    monkeypatch.delenv("OPENVIKING_CLOUD_SPACE_API_KEY", raising=False)
    try:
        result = ov_ingest.remove_resource(uri="viking://resources/uploads/gone.md", version_id="ver_ov3")
    finally:
        server.shutdown()
        thread.join(timeout=5)
    assert result["mode"] == "selfhosted"
    assert result["deleted"] is True
    assert result["audited"] is True
    # WebDAV 直删命中，且无需再降级到 API DELETE。
    assert _FakeSelfhostOVHandler.seen_webdav_deletes == ["/webdav/resources/uploads/gone.md"]
    assert _FakeSelfhostOVHandler.seen_api_deletes == []


def test_remove_resource_webdav_404_is_idempotent_success(monkeypatch):
    """A 404 from WebDAV means the orphan is already gone — still a success."""
    from minna.worker import ov_ingest
    from tests.conftest import _FakeSelfhostOVHandler

    _FakeSelfhostOVHandler.seen_webdav_deletes = []
    _FakeSelfhostOVHandler.seen_api_deletes = []

    class GoneHandler(_FakeSelfhostOVHandler):
        def do_DELETE(self):  # noqa: N802 - http.server API
            if self.path.startswith("/webdav/resources/"):
                self.seen_webdav_deletes.append(self.path)
                self._no_content(404)
                return
            self._json(404, {"error": "not found"})

    server = HTTPServer(("127.0.0.1", 0), GoneHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    monkeypatch.setenv("KB_FALLBACK_MODE", "selfhosted")
    monkeypatch.setenv("OPENVIKING_SELFHOST_API_BASE", f"http://127.0.0.1:{server.server_address[1]}")
    for key in ("OPENVIKING_SELFHOST_KEY", "OPENVIKING_CLOUD_API_BASE", "OPENVIKING_CLOUD_SPACE_API_KEY"):
        monkeypatch.delenv(key, raising=False)
    try:
        result = ov_ingest.remove_resource(uri="viking://resources/uploads/gone.md", version_id="ver_ov4")
    finally:
        server.shutdown()
        thread.join(timeout=5)
    assert result["deleted"] is True
    assert result["reason"] == "already gone"


def test_remove_resource_falls_back_to_api_delete_when_webdav_missing(monkeypatch):
    """Capability probe: a WebDAV 405 instance falls through to the API DELETE."""
    from minna.worker import ov_ingest
    from tests.conftest import _FakeSelfhostOVHandler

    _FakeSelfhostOVHandler.seen_webdav_deletes = []
    _FakeSelfhostOVHandler.seen_api_deletes = []

    class LegacyOnlyHandler(_FakeSelfhostOVHandler):
        """Mimics the pre-WebDAV shape: WebDAV 405, query-param API DELETE 200."""

        def do_DELETE(self):  # noqa: N802 - http.server API
            if self.path.startswith("/webdav/resources/"):
                self.seen_webdav_deletes.append(self.path)
                self._json(405, {"error": "method not allowed"})
                return
            super().do_DELETE()

    server = HTTPServer(("127.0.0.1", 0), LegacyOnlyHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    monkeypatch.setenv("KB_FALLBACK_MODE", "selfhosted")
    monkeypatch.setenv("OPENVIKING_SELFHOST_API_BASE", f"http://127.0.0.1:{server.server_address[1]}")
    for key in ("OPENVIKING_SELFHOST_KEY", "OPENVIKING_CLOUD_API_BASE", "OPENVIKING_CLOUD_SPACE_API_KEY"):
        monkeypatch.delenv(key, raising=False)
    try:
        result = ov_ingest.remove_resource(uri="viking://resources/uploads/old.md", version_id="ver_ov5")
    finally:
        server.shutdown()
        thread.join(timeout=5)
    assert result["deleted"] is True
    assert result["mode"] == "selfhosted"
    assert _FakeSelfhostOVHandler.seen_webdav_deletes == ["/webdav/resources/uploads/old.md"]
    assert _FakeSelfhostOVHandler.seen_api_deletes == ["viking://resources/uploads/old.md"]


def test_webdav_path_mapping():
    from minna.worker import ov_ingest

    assert ov_ingest._webdav_resources_path("viking://resources/uploads/doc.md") == "/webdav/resources/uploads/doc.md"
    assert ov_ingest._webdav_resources_path("viking://kb/deadbeef") == ""  # non-resources namespace
    assert ov_ingest._webdav_resources_path("local://kb/ver") == ""
    assert ov_ingest._webdav_resources_path("viking://resources") == ""
