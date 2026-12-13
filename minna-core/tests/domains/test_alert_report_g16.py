"""WP6.2b G-16: the brain → duty-desk alert report is observable.

The guardrail alert used to be fire-and-SILENT-forget: a failed report was
undetectable and ``school_id`` was hardcoded to the empty string. Now the
report carries the parent's school (riding ``X-School-Id`` from the
minna-core relays) and a failed POST is logged as an error (ids/hashes and
error type only — never utterance text).
"""
from __future__ import annotations

import asyncio
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

import minna.brain.app as brain_mod


class _RecordingAlertHandler(BaseHTTPRequestHandler):
    seen_bodies: list[dict] = []
    lock = threading.Lock()

    def do_POST(self):  # noqa: N802 - http.server API
        length = int(self.headers.get('Content-Length') or 0)
        payload = json.loads(self.rfile.read(length) or b'{}')
        with _RecordingAlertHandler.lock:
            _RecordingAlertHandler.seen_bodies.append(payload)
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.end_headers()
        self.wfile.write(b'{"ok": true}')

    def log_message(self, *_args):  # silence the test server
        return None


def test_report_carries_school_id_and_reason_code(monkeypatch):
    server = HTTPServer(('127.0.0.1', 0), _RecordingAlertHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        monkeypatch.setattr(brain_mod, 'CORE_BASE',
                            f'http://127.0.0.1:{server.server_address[1]}')
        monkeypatch.setenv('MINNA_CORE_INTERNAL_TOKEN', 'test-token')
        _RecordingAlertHandler.seen_bodies = []
        asyncio.run(brain_mod._report_internal_alert('usr-1', 'ses-1', 'sz_pilot'))
        assert len(_RecordingAlertHandler.seen_bodies) == 1
        body = _RecordingAlertHandler.seen_bodies[0]
        assert body['user_id'] == 'usr-1'
        assert body['school_id'] == 'sz_pilot'  # G-16: not the empty string
        assert body['reason_code'] == 'self_harm_or_abuse'
    finally:
        server.shutdown()
        thread.join(timeout=5)


def test_report_failure_is_logged_not_silent(monkeypatch, caplog):
    """CORE_BASE unreachable → the exception is swallowed (best-effort) but
    an ERROR line lands in the log with the session hash and error type."""
    monkeypatch.setattr(brain_mod, 'CORE_BASE', 'http://127.0.0.1:1')
    monkeypatch.setenv('MINNA_CORE_INTERNAL_TOKEN', 'test-token')
    with caplog.at_level('ERROR', logger='minna.brain.app'):
        asyncio.run(brain_mod._report_internal_alert('usr-2', 'ses-2', ''))
    errors = [r for r in caplog.records if 'safety alert report failed' in r.getMessage()]
    assert errors, 'a failed alert report must leave an error log line'
    line = errors[-1].getMessage()
    assert 'error_type=' in line
    # privacy redline: ids are hashed, no raw session key in the log
    assert 'ses-2' not in line
