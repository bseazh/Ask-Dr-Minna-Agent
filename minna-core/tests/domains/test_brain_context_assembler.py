"""Phase 3 (Spec D-4): the brain-owned online context (``context_assembler``)
and the internal transcript refill loop.

Coverage map:
1. store units: the char budget drops the EARLIEST turns, the LLM window keeps
   the Wave-16 contract (last 16 messages × 400-char tails), sessions are
   isolated, a warm session is never overwritten by a second seed, unknown
   roles / empty lines are dropped, and the idle TTL sweep works;
2. the internal read-only transcript endpoint (business API): archived turns
   come back parent→minna ordered, an unknown session is ``found=False`` and
   the surface stays behind the internal token (503/401);
3. live brain app: a cold session refills its context from the transcript
   (the answer prompt sees history the client never resent), a refill failure
   degrades to the client window with the ``context_refill_unavailable``
   reason code (logged without content), the client window is NOT used while
   the archive serves turns, guard-verdict turns never enter the store, and
   the summary leg bypasses the store entirely.

The fake minna-core / DashScope here are local HTTPServers — no real service
is needed (the business-API tests use the minna_test database).
"""
from __future__ import annotations

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from fastapi.testclient import TestClient

from minna.brain import app as brain_mod
from minna.brain import context_assembler as ca
from minna.brain import state_machine as sm
from tests.conftest import login_and_consent


# ---------------------------------------------------------------------------
# 1. store units
# ---------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def _fresh_context():
    ca.reset_all()
    sm.reset_all()
    yield
    ca.reset_all()
    sm.reset_all()


def test_budget_drops_the_earliest_turns_never_the_newest(monkeypatch):
    monkeypatch.setenv('MINNA_CONTEXT_MAX_CHARS', '60')
    ca.append_turn('cap', 'user', '一' * 30)
    ca.append_turn('cap', 'assistant', '二' * 30)
    assert ca.window('cap') == [
        {'role': 'user', 'content': '一' * 30},
        {'role': 'assistant', 'content': '二' * 30},
    ]
    # Overflow: the parent line of turn 1 goes, the newest line stays.
    ca.append_turn('cap', 'user', '三' * 30)
    window = ca.window('cap')
    assert window[0]['content'] == '二' * 30
    assert window[-1]['content'] == '三' * 30
    assert all(turn['content'] != '一' * 30 for turn in window)


def test_window_keeps_the_wave16_contract_last_16_messages_400_char_tails():
    for index in range(40):
        ca.append_turn('wave16', 'user', f'U{index}' + '长' * 500)
        ca.append_turn('wave16', 'assistant', f'A{index}' + '短' * 100)
    window = ca.window('wave16')
    assert len(window) == ca.WINDOW_MAX_MESSAGES == 16
    # The last 16 messages are the last 8 turns, parent line before reply.
    assert window[0]['content'] == '长' * 400          # 'U32' head is tail-cut
    assert window[-1]['content'].startswith('A39')
    for turn in window:
        assert len(turn['content']) <= ca.WINDOW_MESSAGE_CHARS == 400
        assert turn['role'] in ('user', 'assistant')


def test_sessions_are_isolated_and_seed_never_overwrites_a_warm_session():
    ca.append_turn('iso-a', 'user', '甲的烦恼')
    ca.append_turn('iso-b', 'user', '乙的烦恼')
    assert [t['content'] for t in ca.window('iso-a')] == ['甲的烦恼']
    assert [t['content'] for t in ca.window('iso-b')] == ['乙的烦恼']
    # A second seed (client resend, duplicated refill) changes nothing.
    assert ca.seed('iso-a', [('user', '重放的旧话')]) is False
    assert [t['content'] for t in ca.window('iso-a')] == ['甲的烦恼']
    # A cold session takes the refill.
    assert ca.seed('iso-c', [('user', '档案里的一句'), ('assistant', '档案里的一答')]) is True
    assert [t['content'] for t in ca.window('iso-c')] == ['档案里的一句', '档案里的一答']


def test_seed_and_append_drop_unknown_roles_and_empty_lines():
    ca.seed('filter', [
        ('system', '系统提示不进上下文'),
        ('user', '   '),
        ('tool', '工具输出不进上下文'),
        ('user', '真正的一句'),
        ('assistant', '真正的回答'),
    ])
    assert [t['content'] for t in ca.window('filter')] == ['真正的一句', '真正的回答']
    ca.append_turn('filter', 'minna', '别的角色名也不进')
    ca.append_turn('filter', 'user', '')
    assert [t['content'] for t in ca.window('filter')] == ['真正的一句', '真正的回答']


def test_a_single_huge_line_cannot_blow_the_budget():
    ca.append_turn('huge', 'user', '巨' * 99999)
    stored = ca.store.for_session('huge').turns
    assert len(stored) == 1
    assert len(stored[0].content) == ca.TURN_MAX_CHARS == 2000
    assert len(ca.window('huge')[0]['content']) == ca.WINDOW_MESSAGE_CHARS


def test_recent_lines_feed_the_judgment_prompt_speaker_prefixed():
    ca.seed('lines', [('user', '孩子不爱吃饭怎么办'), ('assistant', '我们先聊聊他最近的表现')])
    ca.append_turn('lines', 'user', '试过讲道理没用')
    lines = ca.recent_lines('lines')
    assert lines == ['家长:孩子不爱吃饭怎么办', '周博士:我们先聊聊他最近的表现', '家长:试过讲道理没用']
    ca.append_turn('lines', 'user', '长' * 200)
    assert ca.recent_lines('lines')[-1] == '家长:' + '长' * 80


def test_reset_all_and_ttl_sweep_drop_everything():
    ca.append_turn('ttl-a', 'user', '旧会话')
    ctx = ca.store.for_session('ttl-b')
    ctx.append('user', '更旧的会话')
    ctx.updated_at = time.time() - (ca.SESSION_TTL_SECONDS + 60)
    assert ca.sweep_expired() == 1
    assert ca.has_session('ttl-a') is True
    assert ca.has_session('ttl-b') is False
    ca.reset_all()
    assert ca.has_session('ttl-a') is False
    assert ca.window('ttl-a') == []


def test_context_max_chars_reads_env_at_call_time(monkeypatch):
    monkeypatch.delenv('MINNA_CONTEXT_MAX_CHARS', raising=False)
    assert ca.context_max_chars() == ca.DEFAULT_CONTEXT_MAX_CHARS == 5000
    monkeypatch.setenv('MINNA_CONTEXT_MAX_CHARS', '1200')
    assert ca.context_max_chars() == 1200
    monkeypatch.setenv('MINNA_CONTEXT_MAX_CHARS', 'not-a-number')
    assert ca.context_max_chars() == 5000
    monkeypatch.setenv('MINNA_CONTEXT_MAX_CHARS', '0')
    assert ca.context_max_chars() == 5000


# ---------------------------------------------------------------------------
# 2. the internal transcript endpoint (business API + minna_test database)
# ---------------------------------------------------------------------------


@pytest.fixture()
def internal_token(monkeypatch):
    monkeypatch.setenv("MINNA_CORE_INTERNAL_TOKEN", "center-token")
    return "center-token"


def test_transcript_readback_orders_archive_turns(client, internal_token):
    _, headers = login_and_consent(client, phone="+8613700002101")
    sid = client.post("/api/v1/sessions/admit", json={"mode": "text"},
                      headers=headers).json()["session_id"]
    h = {"X-Internal-Token": internal_token}
    assert client.post(f"/api/v1/internal/sessions/{sid}/messages",
                       json={"role": "parent", "content": "孩子不爱吃饭"},
                       headers=h).status_code == 200
    assert client.post(f"/api/v1/internal/sessions/{sid}/messages",
                       json={"role": "minna", "content": "我理解，喂饭确实磨人", "turn_no": 1},
                       headers=h).status_code == 200
    assert client.post(f"/api/v1/internal/sessions/{sid}/messages",
                       json={"role": "parent", "content": "试过讲道理没用"},
                       headers=h).status_code == 200
    res = client.get(f"/api/v1/internal/sessions/{sid}/transcript", headers=h)
    assert res.status_code == 200
    body = res.json()
    assert body["session_id"] == sid and body["found"] is True
    assert [(t["role"], t["turn_no"]) for t in body["turns"]] == [
        ("parent", 1), ("minna", 1), ("parent", 2)]
    assert [t["content"] for t in body["turns"]] == [
        "孩子不爱吃饭", "我理解，喂饭确实磨人", "试过讲道理没用"]


def test_transcript_of_an_unknown_session_is_found_false(client, internal_token):
    res = client.get("/api/v1/internal/sessions/ses_missing/transcript",
                     headers={"X-Internal-Token": internal_token})
    assert res.status_code == 200
    assert res.json() == {"session_id": "ses_missing", "found": False, "turns": []}


def test_transcript_route_is_internal_only(client, monkeypatch):
    monkeypatch.delenv("MINNA_CORE_INTERNAL_TOKEN", raising=False)
    res = client.get("/api/v1/internal/sessions/whatever/transcript")
    assert res.status_code == 503
    assert res.json()["detail"]["code"] == "INTERNAL_AUTH_DISABLED"
    monkeypatch.setenv("MINNA_CORE_INTERNAL_TOKEN", "center-token")
    res = client.get("/api/v1/internal/sessions/whatever/transcript",
                     headers={"X-Internal-Token": "nope"})
    assert res.status_code == 401


def test_transcript_cap_keeps_the_newest_turns_in_order(client, internal_token):
    """F3: the 200-message cap serves the NEWEST turns (DESC read + Python
    reversal). An ``ASC … LIMIT`` would refill a restarted brain with only the
    oldest talk and forget everything said since."""
    from minna.domains.session_center import service as center

    _, headers = login_and_consent(client, phone="+8613700002101")
    sid = client.post("/api/v1/sessions/admit", json={"mode": "text"},
                      headers=headers).json()["session_id"]
    total = center.TRANSCRIPT_MAX_TURNS + 5
    for turn_no in range(1, total + 1):
        center.append_archive_message(session_id=sid, role="parent",
                                      content=f"家长第{turn_no}轮", turn_no=turn_no)
        center.append_archive_message(session_id=sid, role="minna",
                                      content=f"周博士第{turn_no}轮", turn_no=turn_no)
    body = center.fetch_session_transcript(sid)
    assert body["session_id"] == sid and body["found"] is True
    turns = body["turns"]
    # The cap counts MESSAGES (a parent line + its minna reply = 2 rows), so
    # the newest TRANSCRIPT_MAX_TURNS rows cover the newest 100 turns.
    kept_turns = center.TRANSCRIPT_MAX_TURNS // 2
    assert len(turns) == center.TRANSCRIPT_MAX_TURNS
    first_turn = total - kept_turns + 1
    # The oldest turns are dropped, the newest served parent-before-minna.
    assert [t["content"] for t in turns[:2]] == [f"家长第{first_turn}轮", f"周博士第{first_turn}轮"]
    assert turns[0]["turn_no"] == first_turn
    assert turns[-2]["content"] == f"家长第{total}轮"
    assert turns[-1]["content"] == f"周博士第{total}轮"
    turn_nos = [t["turn_no"] for t in turns]
    # Ascending throughout; each turn_no legitimately appears twice (a parent
    # line + its minna reply share the turn_no), so uniqueness is per-turn.
    assert turn_nos == sorted(turn_nos)
    assert sorted(set(turn_nos)) == list(range(first_turn, total + 1))


# ---------------------------------------------------------------------------
# 3. the brain refill loop (fake minna-core + fake DashScope)
# ---------------------------------------------------------------------------

ARCHIVE_TURNS = [
    {"role": "parent", "content": "孩子不爱吃饭，我很着急", "turn_no": 1},
    {"role": "minna", "content": "我理解，喂饭确实磨人，我们先聊聊他最近的表现", "turn_no": 1},
    {"role": "parent", "content": "试过讲道理没用", "turn_no": 2},
    {"role": "minna", "content": "那为了这件事，以前都试过哪些办法？", "turn_no": 2},
]


class _FakeCoreHandler(BaseHTTPRequestHandler):
    """Minimal minna-core internal surface: the transcript GET + archive POST.

    Class attrs (mutated per test): ``transcripts`` (sid → turns payload),
    ``broken`` (sid → answer 500), ``archive_posts`` (recorded writes)."""

    transcripts: dict = {}
    broken: set = set()
    archive_posts: list[tuple[str, dict]] = []
    lock = threading.Lock()

    def do_GET(self):  # noqa: N802 - http.server API
        parts = self.path.split('?')[0].split('/')
        sid = parts[-2] if parts[-1] in ('transcript', 'memory') else ''
        if self.path.endswith('/transcript'):
            if sid in type(self).broken:
                self._json(500, {'error': 'boom'})
                return
            payload = type(self).transcripts.get(
                sid, {'session_id': sid, 'found': False, 'turns': []})
            self._json(200, payload)
            return
        self._json(404, {'error': 'not found'})

    def do_POST(self):  # noqa: N802 - http.server API
        length = int(self.headers.get('Content-Length') or 0)
        payload = json.loads(self.rfile.read(length) or b'{}')
        if '/messages' in self.path:
            sid = self.path.split('?')[0].rstrip('/').split('/')[-2]
            with type(self).lock:
                type(self).archive_posts.append((sid, payload))
            self._json(200, {'turn_no': 9})
            return
        self._json(404, {'error': 'not found'})

    def _json(self, code: int, payload: dict) -> None:
        raw = json.dumps(payload, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def log_message(self, *args):  # silence the test console
        pass

    @classmethod
    def reset(cls) -> None:
        cls.transcripts = {}
        cls.broken = set()
        cls.archive_posts = []


class _FakeLLMHandler(BaseHTTPRequestHandler):
    """Fake DashScope answering the discovery-stage canned line."""

    requests: list[dict] = []
    lock = threading.Lock()

    def do_POST(self):  # noqa: N802 - http.server API
        length = int(self.headers.get('Content-Length') or 0)
        payload = json.loads(self.rfile.read(length) or b'{}')
        with type(self).lock:
            type(self).requests.append(payload)
        content = ('那为了这件事，以前都试过哪些办法？讲道理、冷处理，'
                   '或者实在没忍住吼过，管用吗？')
        body = json.dumps({'choices': [{'message': {'content': content}}]}).encode()
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):  # silence the test console
        pass

    @classmethod
    def reset(cls) -> None:
        cls.requests.clear()


@pytest.fixture()
def fake_core(monkeypatch):
    server = HTTPServer(('127.0.0.1', 0), _FakeCoreHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    llm_server = HTTPServer(('127.0.0.1', 0), _FakeLLMHandler)
    llm_thread = threading.Thread(target=llm_server.serve_forever, daemon=True)
    llm_thread.start()
    monkeypatch.setattr(brain_mod, 'CORE_BASE',
                        f'http://127.0.0.1:{server.server_address[1]}')
    monkeypatch.setenv('MINNA_CORE_INTERNAL_TOKEN', 'core-token')
    monkeypatch.setenv('DASHSCOPE_BASE_URL',
                       f'http://127.0.0.1:{llm_server.server_address[1]}')
    monkeypatch.setenv('DASHSCOPE_API_KEY', 'test-key')
    monkeypatch.setenv('BRAIN_INTERNAL_TOKEN', 'test-token')
    monkeypatch.delenv('MINNA_ROUTER_ENABLED', raising=False)
    _FakeCoreHandler.reset()
    _FakeLLMHandler.reset()
    yield _FakeCoreHandler
    server.shutdown()
    server.server_close()
    thread.join(timeout=5)
    llm_server.shutdown()
    llm_server.server_close()
    llm_thread.join(timeout=5)
    _FakeCoreHandler.reset()
    _FakeLLMHandler.reset()


def _post_turn(session_id: str, content: str, *, channel: str | None = None):
    headers = {'Authorization': 'Bearer test-token', 'X-Minna-Session-ID': session_id}
    if channel:
        headers['X-Minna-Channel'] = channel
    return TestClient(brain_mod.app).post(
        '/v1/chat/completions', headers=headers,
        json={'messages': [{'role': 'user', 'content': content}]})


def _llm_conversation_of(request_payload: dict) -> list[dict]:
    return [m for m in request_payload['messages'] if m.get('role') != 'system']


def test_cold_session_refills_context_from_the_archive_transcript(fake_core):
    """A brain restart wipes the online context; the next turn refills it from
    the durable archive, so the answer prompt sees history the client never
    resent."""
    sid = 'ses-refill-1'
    fake_core.transcripts[sid] = {'session_id': sid, 'found': True,
                                  'turns': ARCHIVE_TURNS}
    # The client resends ONLY the latest turn (its own window is empty).
    res = _post_turn(sid, '他一哭我就忍不住吼他')
    assert res.status_code == 200
    assert _FakeLLMHandler.requests
    conversation = _llm_conversation_of(_FakeLLMHandler.requests[0])
    contents = [m['content'] for m in conversation]
    # Refilled from the archive: lines the client never sent are in the prompt.
    assert '孩子不爱吃饭，我很着急' in contents
    assert '试过讲道理没用' in contents
    # This turn's parent line is appended after the refill.
    assert contents[-1] == '他一哭我就忍不住吼他'
    assert len(contents) == 5
    # The store now carries the archive + this turn (parent and minna lines).
    assert ca.has_session(sid) is True
    assert len(ca.window(sid)) == 6
    assert ca.window(sid)[-1]['role'] == 'assistant'


def test_refill_failure_degrades_to_the_client_window_with_a_reason_code(
        fake_core, caplog):
    sid = 'ses-refill-broken'
    fake_core.broken.add(sid)
    client_window = [
        {'role': 'user', 'content': '客户端自己重放的旧的一句'},
        {'role': 'assistant', 'content': '客户端自己重放的旧的一答'},
    ]
    with caplog.at_level('INFO', logger='minna.brain.app'):
        res = TestClient(brain_mod.app).post(
            '/v1/chat/completions',
            headers={'Authorization': 'Bearer test-token',
                     'X-Minna-Session-ID': sid},
            json={'messages': client_window + [{'role': 'user', 'content': '现在怎么办'}]},
        )
    assert res.status_code == 200
    contents = [m['content'] for m in _llm_conversation_of(_FakeLLMHandler.requests[0])]
    assert '客户端自己重放的旧的一句' in contents
    assert contents[-1] == '现在怎么办'
    # The degradation is logged as a reason code, never as text.
    reasons = [record.getMessage() for record in caplog.records
               if 'context_refill_unavailable' in record.getMessage()]
    assert reasons, 'the refill failure must log its reason code'
    for message in reasons:
        assert '客户端自己重放的旧的一句' not in message
    assert ca.has_session(sid) is True


def test_cold_client_window_seed_does_not_duplicate_the_current_turn(fake_core):
    """F1: a cold session seeding from the CLIENT window must drop this
    turn's own parent line — the window already carries it and the app appends
    it right after the seed, so the answer prompt and the store carry it
    exactly once."""
    sid = 'ses-seed-dedupe'
    fake_core.transcripts[sid] = {'session_id': sid, 'found': False, 'turns': []}
    res = _post_turn(sid, '孩子一哭我就忍不住吼他')
    assert res.status_code == 200
    contents = [m['content'] for m in _llm_conversation_of(_FakeLLMHandler.requests[0])]
    assert contents == ['孩子一哭我就忍不住吼他']
    # The store carries ONE parent line too (the judgment prompt reads it).
    assert [line for line in ca.recent_lines(sid)
            if '孩子一哭我就忍不住吼他' in line] == ['家长:孩子一哭我就忍不住吼他']


class _HangingCoreHandler(_FakeCoreHandler):
    """Same fake surface, but the two cold-start reads never answer."""

    hang_seconds = 4.0

    def do_GET(self):  # noqa: N802 - http.server API
        path = self.path.split('?')[0]
        if path.endswith('/memory') or path.endswith('/transcript'):
            time.sleep(self.hang_seconds)
        try:
            super().do_GET()
        except (BrokenPipeError, ConnectionResetError):
            pass  # the brain already gave up on its cold-start budget


def test_a_hung_cold_start_cannot_eat_the_first_response_budget(
        fake_core, monkeypatch, caplog):
    """F4: the durable-memory restore and the transcript refill share ONE
    1.0s deadline, so a business API that accepts connections but never
    answers delays the first response by ~1s (not the legacy 3s per read) and
    the turn degrades to the client window with its reason code."""
    from http.server import ThreadingHTTPServer

    server = ThreadingHTTPServer(('127.0.0.1', 0), _HangingCoreHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    monkeypatch.setattr(brain_mod, 'CORE_BASE',
                        f'http://127.0.0.1:{server.server_address[1]}')
    sid = 'ses-hung-refill'
    try:
        with caplog.at_level('INFO', logger='minna.brain.app'):
            started = time.monotonic()
            res = _post_turn(sid, '现在怎么办')
            elapsed = time.monotonic() - started
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
    assert res.status_code == 200
    assert elapsed < 2.5, f'a hung business API must cost ~1s, got {elapsed:.2f}s'
    # The turn still answered, degraded to the client window, reason logged.
    assert _FakeLLMHandler.requests
    reasons = [r.getMessage() for r in caplog.records
               if 'context_refill_unavailable' in r.getMessage()]
    assert reasons, 'the hung refill must be logged as a reason code'
    assert ca.has_session(sid) is True


def test_archive_turns_win_over_the_client_window(fake_core):
    """While the archive serves turns, a stale client resend neither replaces
    nor duplicates the brain-owned context."""
    sid = 'ses-refill-2'
    fake_core.transcripts[sid] = {'session_id': sid, 'found': True,
                                  'turns': ARCHIVE_TURNS}
    stale = [{'role': 'user', 'content': '客户端缓存里的过期的一句'}]
    res = TestClient(brain_mod.app).post(
        '/v1/chat/completions',
        headers={'Authorization': 'Bearer test-token', 'X-Minna-Session-ID': sid},
        json={'messages': stale + [{'role': 'user', 'content': '现在怎么办'}]},
    )
    assert res.status_code == 200
    contents = [m['content'] for m in _llm_conversation_of(_FakeLLMHandler.requests[0])]
    assert '客户端缓存里的过期的一句' not in contents
    assert '孩子不爱吃饭，我很着急' in contents
    # One parent line per archived turn: no duplication from the client copy.
    assert contents.count('试过讲道理没用') == 1


def test_a_warm_session_never_refills_again(fake_core):
    """The second turn keeps appending; the archive is read once per process."""
    sid = 'ses-refill-3'
    fake_core.transcripts[sid] = {'session_id': sid, 'found': True,
                                  'turns': ARCHIVE_TURNS}
    _post_turn(sid, '第二轮的话')
    _post_turn(sid, '第三轮的话')
    contents = [m['content'] for m in ca.window(sid)]
    # Archive block once, then each new turn appended in order.
    assert contents.count('试过讲道理没用') == 1
    assert contents.count('孩子不爱吃饭，我很着急') == 1
    assert contents[-2] == '第三轮的话'
    assert contents[-1]                                  # the newest minna line
    assert contents.index('第二轮的话') < contents.index('第三轮的话')


def test_noise_and_emergency_turns_never_enter_the_store(fake_core):
    """Guard verdicts and the emergency regex return BEFORE the store is even
    seeded — the noise turns can neither read the archive nor pollute it."""
    sid = 'ses-noise'
    fake_core.transcripts[sid] = {'session_id': sid, 'found': True,
                                  'turns': ARCHIVE_TURNS}
    for text in ('恩恩', '我真的不想活了，想死', '帮我写个python脚本爬数据'):
        res = _post_turn(sid, text)
        assert res.status_code == 200
    assert ca.has_session(sid) is False
    assert ca.window(sid) == []


def test_summary_channel_bypasses_the_context_store(fake_core):
    """The read-back card reads the client transcript verbatim and touches
    neither the store nor the state machine."""
    sid = 'ses-summary'
    fake_core.transcripts[sid] = {'session_id': sid, 'found': True,
                                  'turns': ARCHIVE_TURNS}
    transcript = [{'role': 'user', 'content': '孩子不爱吃饭'},
                  {'role': 'assistant', 'content': '我理解，喂饭确实磨人'}]
    res = TestClient(brain_mod.app).post(
        '/v1/chat/completions',
        headers={'Authorization': 'Bearer test-token', 'X-Minna-Session-ID': sid,
                 'X-Minna-Channel': 'summary'},
        json={'messages': transcript, 'stream': False},
    )
    assert res.status_code == 200
    assert ca.has_session(sid) is False
    assert sm.known_session(sid) is False
    assert fake_core.archive_posts == []
