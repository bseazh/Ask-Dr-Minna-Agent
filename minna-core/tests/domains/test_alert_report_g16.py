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
    # D-F18-5: the report is retried in-process (3 attempts, 2s/8s backoff);
    # this test pins the FINAL failure log, so collapse the backoff to zero
    # instead of sleeping 10s. Assertions untouched.
    monkeypatch.setattr(brain_mod, 'ALERT_REPORT_BACKOFF_S', (0.0, 0.0))
    monkeypatch.setenv('MINNA_CORE_INTERNAL_TOKEN', 'test-token')
    with caplog.at_level('ERROR', logger='minna.brain.app'):
        asyncio.run(brain_mod._report_internal_alert('usr-2', 'ses-2', ''))
    errors = [r for r in caplog.records if 'safety alert report failed' in r.getMessage()]
    assert errors, 'a failed alert report must leave an error log line'
    line = errors[-1].getMessage()
    assert 'error_type=' in line
    # privacy redline: ids are hashed, no raw session key in the log
    assert 'ses-2' not in line


class _FlakyCoreHandler(BaseHTTPRequestHandler):
    """Core stand-in that 500s the first ``fail_first`` reports.

    The first two POSTs get a bare 500 (a core that FAILED to record the
    alert — the brain must treat that as a failure, not swallow it); the
    third POST is accepted and the handler performs exactly what the real
    endpoint does with the payload — ``service.report_internal_alert`` —
    so the end state can be asserted in ``safety_alerts``.
    """

    fail_first = 2
    attempts = 0
    bodies: list[dict] = []

    def do_POST(self):  # noqa: N802 - http.server API
        _FlakyCoreHandler.attempts += 1
        length = int(self.headers.get('Content-Length') or 0)
        raw = self.rfile.read(length) or b'{}'
        if _FlakyCoreHandler.attempts <= _FlakyCoreHandler.fail_first:
            self.send_response(500)
            self.send_header('Content-Length', '0')
            self.end_headers()
            return
        payload = json.loads(raw)
        _FlakyCoreHandler.bodies.append(payload)
        from minna.domains.safety_admin import service as safety_service

        alert = safety_service.report_internal_alert(
            None,  # store is unused on this persistence-only path
            user_id=payload['user_id'],
            school_id=payload.get('school_id', ''),
            session_id=payload.get('session_id'),
            reason_code=payload['reason_code'],
        )
        body = json.dumps({'alert_id': alert['id'], 'status': alert['status']}).encode()
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_args):  # silence the test server
        return None


def _run_flaky_report(monkeypatch, fail_first: int):
    monkeypatch.setattr(_FlakyCoreHandler, 'fail_first', fail_first)
    _FlakyCoreHandler.attempts = 0
    _FlakyCoreHandler.bodies = []
    server = HTTPServer(('127.0.0.1', 0), _FlakyCoreHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    monkeypatch.setattr(brain_mod, 'CORE_BASE',
                        f'http://127.0.0.1:{server.server_address[1]}')
    # D-F18-5: zero out the inter-attempt backoff so the suite never sleeps.
    monkeypatch.setattr(brain_mod, 'ALERT_REPORT_BACKOFF_S', (0.0, 0.0))
    monkeypatch.setenv('MINNA_CORE_INTERNAL_TOKEN', 'test-token')
    try:
        asyncio.run(brain_mod._report_internal_alert('usr-flaky', 'ses-flaky', 'sz_pilot'))
    finally:
        server.shutdown()
        thread.join(timeout=5)


def test_alert_report_failure_is_retried_not_dropped(monkeypatch):
    """Two failed core replies then a success: the report is attempted exactly
    3 times (backoff 2s/8s, zeroed here) and the delivered report lands as a
    ``safety_alerts`` row — a transient core outage must not eat an alert."""
    from tests.db_helpers import db_rows

    _run_flaky_report(monkeypatch, fail_first=2)
    assert _FlakyCoreHandler.attempts == 3, (
        f'a failed report must be retried to 3 attempts, saw {_FlakyCoreHandler.attempts}'
    )
    assert len(_FlakyCoreHandler.bodies) == 1, 'only the accepted attempt delivers a body'
    body = _FlakyCoreHandler.bodies[0]
    assert body['reason_code'] == 'self_harm_or_abuse'
    assert 'alert' not in body and 'text' not in body, 'ids/codes only, zero content'
    rows = db_rows('safety_alerts')
    assert len(rows) == 1, 'the delivered report must become exactly one alert row'
    assert rows[0]['session_id'] == 'ses-flaky'
    assert rows[0]['status'] == 'open'


def test_alert_report_exhausted_retries_leave_error_not_row(monkeypatch, caplog):
    """Core keeps 500ing: 3 attempts, the final failure is logged (ids hashed,
    error type only) and NO alert row exists — nothing was silently dropped
    into a false-success state either."""
    from tests.db_helpers import db_rows

    _run_flaky_report(monkeypatch, fail_first=99)
    assert _FlakyCoreHandler.attempts == 3
    assert _FlakyCoreHandler.bodies == [], 'a 500ing core must never receive a body'
    assert len(db_rows('safety_alerts')) == 0
    errors = [r for r in caplog.records if 'safety alert report failed' in r.getMessage()]
    assert errors, 'exhausted retries must leave the final error log line'
    line = errors[-1].getMessage()
    assert 'error_type=' in line
    assert 'ses-flaky' not in line, 'privacy: raw session key never logged'


def test_missing_internal_token_is_logged_not_silent(monkeypatch, caplog):
    """D-F18-5: the no-token early return used to be invisible (audit:
    "连尝试都没有"). Still no attempt is made — but the skip is now an ERROR
    line with the session hash, never raw ids."""
    monkeypatch.delenv('MINNA_CORE_INTERNAL_TOKEN', raising=False)

    class _NoPostHandler(BaseHTTPRequestHandler):
        hits = 0

        def do_POST(self):  # noqa: N802 - http.server API
            _NoPostHandler.hits += 1
            self.send_response(200)
            self.end_headers()

        def log_message(self, *_args):
            return None

    server = HTTPServer(('127.0.0.1', 0), _NoPostHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    monkeypatch.setattr(brain_mod, 'CORE_BASE',
                        f'http://127.0.0.1:{server.server_address[1]}')
    try:
        with caplog.at_level('ERROR', logger='minna.brain.app'):
            asyncio.run(brain_mod._report_internal_alert('usr-3', 'ses-3', ''))
    finally:
        server.shutdown()
        thread.join(timeout=5)
    assert _NoPostHandler.hits == 0, 'no token means no attempt, as before'
    skips = [r for r in caplog.records if 'safety alert report skipped' in r.getMessage()]
    assert skips, 'the no-token skip must be visible in the log'
    line = skips[-1].getMessage()
    assert 'no_token' in line
    assert 'ses-3' not in line, 'privacy: raw session key never logged'
