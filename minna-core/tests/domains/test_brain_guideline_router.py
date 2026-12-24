"""Phase 3 (Spec D-3): the merged dialogue judgment (``guideline_router``).

Coverage map:
1. guidelines file contract: the YAML stays in sync with the rule state
   machine (stages, ask budgets, slot keys, value spaces) and ``--check``
   validates it;
2. payload validation: every out-of-list value invalidates the payload, the
   stage can move at most ONE step forward (back only to empathy), and the
   retrieval wish survives OUTSIDE the advice stage only for a legal
   direct-knowledge turn (guidelines opt-in, no interrupt, real query) —
   every other non-advice wish is still clamped (T-15 retirement);
3. ``judge_turn`` fallbacks: timeout / LLM error / unconfigured env / disabled
   switch / illegal payload all degrade to the rule machine with the
   ``router_fallback`` reason code — never a raised error, never a lost turn;
4. ``apply_reply_stage``: the judged stage IS the turn's transition, with the
   same counter bookkeeping as ``state_machine.advance`` — and a
   knowledge-direct turn can land without consuming the parked stage's
   counters;
5. live brain app wiring: the judgment runs IN PARALLEL with the retrieval
   (per-turn model budget <= 2), noise turns structurally trigger ZERO model
   calls and zero retrieval, an emergency keyword turn triggers exactly ONE
   (the C-2 semantic risk gate) while the answer/judgment legs never run, the
   judged stage steers the reply prompt, the judgment can veto or promote the
   retrieval, and a judged direct-knowledge question on the TEXT channel
   reaches the books on any stage while the machine stays parked (voice keeps
   the advice-only contract).

Redlines pinned here: the per-turn model budget, the noise short-circuit, and
``MINNA_ROUTER_ENABLED=false`` keeping exactly one model call per turn.

The fake DashScope / fake self-host OpenViking here are local HTTPServers —
no real service is needed.
"""
from __future__ import annotations

import asyncio
import json
import threading
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi.testclient import TestClient

from minna.brain import app as brain_mod
from minna.brain import context_assembler
from minna.brain import guideline_router as gr
from minna.brain import memory as mem
from minna.brain import state_machine as sm


# ---------------------------------------------------------------------------
# fake endpoints
# ---------------------------------------------------------------------------

# Stage-shaped canned replies (each passes its own stage gate: no advice cues
# on empathy turns, one question mark on probing/advice turns, zero citation
# surface) — the same lines the state-machine suite pins.
CANNED = {
    sm.STAGE_0: '哈喽，我在呢。今天过得怎么样？想聊点什么都行。',
    sm.STAGE_1: '我理解，这确实不容易。您再多和我说说，最近是什么情况？',
    sm.STAGE_2: '那为了这件事，以前都试过哪些办法？讲道理、冷处理，或者实在没忍住吼过，管用吗？',
    sm.STAGE_3: '方便说下这件事平时主要谁在操心、陪伴吗？是您自己，还是老人帮忙？',
    sm.STAGE_4: '我理解你的着急。今晚先试试睡前十分钟陪他聊聊白天的事，明天再看变化，你觉得行吗？',
}

# The answer prompt carries exactly ONE stage task block; the fake answers by
# that marker (the profile block repeats stage labels, so the block anchor is
# the only unambiguous selector).
_STAGE_BLOCK_MARKERS = (
    (sm.STAGE_0, '【阶段任务·自然开场】'),
    (sm.STAGE_1, '【阶段任务·情绪承接】'),
    (sm.STAGE_2, '【阶段任务·自然了解】'),
    (sm.STAGE_3, '【阶段任务·身份确认】'),
    (sm.STAGE_4, '【阶段任务·专业解答】'),
)

# The knowledge-direct turn replaces the parked stage's prompt with this block;
# the fake answers the advice line there (the reply shape the prompt demands).
_DIRECT_KNOWLEDGE_MARKER = '【本轮任务·知识直问】'


class _JudgeLLMHandler(BaseHTTPRequestHandler):
    """Fake DashScope: the temperature-0.1 call is the merged judgment, any
    other call is an answer answered by the stage task block in the prompt."""

    requests: list[dict] = []
    judge_payloads: list[dict] = []
    judge_delta: dict = {}
    judge_content: str = ""       # raw judgment body override (malformed JSON)
    lock = threading.Lock()

    def do_POST(self):  # noqa: N802 - http.server API
        length = int(self.headers.get('Content-Length') or 0)
        payload = json.loads(self.rfile.read(length) or b'{}')
        is_judge = payload.get('temperature') == gr.ROUTER_TEMPERATURE
        with type(self).lock:
            type(self).requests.append(payload)
            if is_judge:
                type(self).judge_payloads.append(payload)
        if is_judge:
            content = self.judge_content or json.dumps(self.judge_delta, ensure_ascii=False)
        else:
            system = str(payload.get('messages', [{}])[0].get('content', ''))
            if _DIRECT_KNOWLEDGE_MARKER in system:
                content = CANNED[sm.STAGE_4]
            else:
                answer = CANNED[sm.STAGE_0]
                for stage, marker in _STAGE_BLOCK_MARKERS:
                    if marker in system:
                        answer = CANNED[stage]
                        break
                content = answer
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
        cls.judge_payloads.clear()
        cls.judge_delta = {}
        cls.judge_content = ""


class _FakeOVHandler(BaseHTTPRequestHandler):
    """Fake self-host OpenViking behind the gateway: one searchable hit with a
    readable L2 body (so a fired retrieval really produces context)."""

    search_calls: list[dict] = []
    search_queries: list[str] = []
    hits: list = []
    read_bodies: dict = {}
    lock = threading.Lock()

    def do_POST(self):  # noqa: N802 - http.server API
        length = int(self.headers.get('Content-Length') or 0)
        payload = json.loads(self.rfile.read(length) or b'{}')
        with type(self).lock:
            type(self).search_calls.append(payload)
            type(self).search_queries.append(str(payload.get('query', '')))
        body = json.dumps({'result': {'resources': type(self).hits}}, ensure_ascii=False).encode()
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):  # noqa: N802 - http.server API
        parsed = urlparse(self.path)
        if parsed.path not in ('/api/v1/content/read', '/api/v1/content/overview'):
            self._json(404, {'error': 'not found'})
            return
        is_read = parsed.path.endswith('read')
        uri = (parse_qs(parsed.query).get('uri') or [''])[0]
        bodies = type(self).read_bodies if is_read else {}
        if uri not in bodies:
            self._json(404, {'error': 'not found'})
            return
        self._json(200, {'status': 'ok', 'result': bodies[uri]})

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
        cls.search_calls.clear()
        cls.search_queries.clear()
        cls.hits = []
        cls.read_bodies = {}


OV_HIT = {
    'uri': 'viking://resources/parenting-books/dr-minna-library-xian-lian-xin-zai-jiao-lu/'
           'Traditional-Chine_c8ac2282/ch3-emotion-first_2.md',
    'abstract': '短摘要不足以单独成段。',
}
OV_L2_BODY = (
    '# 第三章 情緒像水：先疏導，再引流\n'
    '<!-- page image caption -->\n'
    '14 第三章　情緒像水：先疏導，再引流\n'
    '孩子情緒爆發時，先幫他把感受說出來，再一起想辦法。\n'
    '連結右腦之後，再用左腦的邏輯引導他復盤整件事。\n'
)


@contextmanager
def _fake_stack():
    """Fake DashScope + fake self-host OpenViking behind a real gateway.

    The brain only ever sees the business-API gateway base (Phase 1): the OV
    fake is never dialed directly by the brain process.
    """
    from tests.conftest import spin_gateway_stack

    llm_server = HTTPServer(('127.0.0.1', 0), _JudgeLLMHandler)
    llm_thread = threading.Thread(target=llm_server.serve_forever, daemon=True)
    llm_thread.start()
    gateway_base, stop = spin_gateway_stack(_FakeOVHandler)
    try:
        yield f'http://127.0.0.1:{llm_server.server_address[1]}', gateway_base
    finally:
        stop()
        llm_server.shutdown()
        llm_thread.join(timeout=5)


@pytest.fixture(autouse=True)
def _fresh_state():
    sm.reset_all()
    _JudgeLLMHandler.reset()
    _FakeOVHandler.reset()
    yield
    sm.reset_all()
    _JudgeLLMHandler.reset()
    _FakeOVHandler.reset()


def _wire(monkeypatch, tmp_path, llm_base, gateway_base, *, router='1'):
    monkeypatch.setenv('MINNA_ROUTER_ENABLED', router)
    # The production default: the judgment's Layer-2 slot merge is on (the
    # conftest autouse fixture keeps it off for the request-count tests).
    monkeypatch.setenv('MINNA_MEMORY_UPDATE', '1')
    monkeypatch.setenv('MINNA_OV_GATEWAY_BASE', gateway_base)
    monkeypatch.setattr(brain_mod, 'OV_BASE', '')
    monkeypatch.setattr(brain_mod, 'OV_KEY', '')
    monkeypatch.setattr(brain_mod, 'KB_FALLBACK_MODE', 'cloud')
    monkeypatch.setattr(brain_mod, 'CORE_BASE', 'http://127.0.0.1:1')
    monkeypatch.setattr(brain_mod, 'OV_LATENCY_LOG', str(tmp_path / 'ov_latency.log'))
    monkeypatch.setenv('BRAIN_INTERNAL_TOKEN', 'test-token')
    monkeypatch.setenv('DASHSCOPE_BASE_URL', llm_base)
    monkeypatch.setenv('DASHSCOPE_API_KEY', 'test-key')


def _post_turn(client, session_id, content, *, stage_park=None, topic='child',
               channel=None):
    if stage_park is not None:
        state = sm.get_or_create(session_id)
        state.stage = stage_park
        state.topic_subject = topic
        mem.sync_slots(state.memory, state)
    headers = {'Authorization': 'Bearer test-token', 'X-Minna-Session-ID': session_id}
    if channel:
        headers['X-Minna-Channel'] = channel
    return client.post('/v1/chat/completions', headers=headers,
                       json={'messages': [{'role': 'user', 'content': content}]})


def _sse_frames(res) -> tuple[list[dict], str]:
    """(minna_meta frames, spoken text) from one streamed turn."""
    metas: list[dict] = []
    spoken_parts: list[str] = []
    for line in res.text.splitlines():
        if not line.startswith('data: {'):
            continue
        event = json.loads(line.removeprefix('data: '))
        if 'minna_meta' in event:
            metas.append(event['minna_meta'])
            continue
        delta = event['choices'][0].get('delta', {})
        if delta.get('content'):
            spoken_parts.append(delta['content'])
    return metas, ''.join(spoken_parts)


def _system_prompt_of(llm_request: dict) -> str:
    return str(llm_request['messages'][0]['content'])


# ---------------------------------------------------------------------------
# 1. guidelines file contract (D-2)
# ---------------------------------------------------------------------------


def test_guidelines_stay_in_sync_with_the_rule_state_machine():
    guidelines = gr.load_guidelines(force=True)
    assert set(guidelines.stages) == set(sm.STAGES)
    assert guidelines.stage(sm.STAGE_1).ask_budget == sm.EMPATHY_TURNS_REQUIRED
    assert guidelines.stage(sm.STAGE_2).ask_budget == sm.DISCOVERY_MAX_QUESTIONS
    assert guidelines.stage(sm.STAGE_3).ask_budget == sm.IDENTITY_TURNS_REQUIRED
    assert guidelines.retrieval_stage == sm.STAGE_4
    # T-15 retirement: the judgment is ALLOWED to open a direct-knowledge
    # retrieval outside the advice stage (the app still gates it by channel).
    assert guidelines.allow_direct_knowledge is True
    # The judgment may only write the slots the working memory tracks.
    assert set(guidelines.slots) == set(mem.SLOT_KEYS)
    assert 'none' in guidelines.ask_targets and 'none' in guidelines.interrupt_types
    assert sorted(guidelines.slot_values['topic_subject']) == sorted(
        (sm.TOPIC_CHILD, sm.TOPIC_FAMILY_RELATION, sm.TOPIC_SELF_EMOTION))
    assert gr.check() == []


def test_check_cli_prints_the_inventory_and_ok(capsys):
    assert gr.main(['--check']) == 0
    out = capsys.readouterr().out
    assert 'guidelines ok version=1' in out
    assert 'stages=5' in out and 'ask_targets=9' in out and 'slots=6' in out
    assert 'criteria=7' in out
    assert out.strip().endswith('guidelines ok')


def test_broken_guidelines_file_raises(monkeypatch, tmp_path):
    bad = tmp_path / 'dialogue_guidelines.yaml'
    bad.write_text('stages: {stage_9_bogus: {}}\n', encoding='utf-8')
    monkeypatch.setattr(gr, 'GUIDELINES_PATH', bad)
    with pytest.raises(gr.GuidelinesError):
        gr.load_guidelines(force=True)


# ---------------------------------------------------------------------------
# 2. payload validation (D-3 value space)
# ---------------------------------------------------------------------------


def _decision_payload(**overrides) -> dict:
    payload = {
        'criteria': {'concern_stated': True},
        'slots': {'child_age': {'value': '六岁', 'evidence': '他今年六岁了'}},
        'next_stage': sm.STAGE_2,
        'ask': {'target': 'tried_methods', 'focus': '试过哪些办法'},
        'retrieve': {'wanted': False, 'query': ''},
        'interrupt': 'none',
        'new_issue': False,
    }
    payload.update(overrides)
    return payload


def _promoted_to_empathy(session_id: str):
    """A state whose rule lane already reached empathy (a stated concern)."""
    state = sm.get_or_create(session_id)
    sm.record_user_turn(state, '孩子今年六岁了，不爱吃饭')
    assert state.stage == sm.STAGE_1
    return state


def test_validate_decision_accepts_a_well_formed_payload():
    state = _promoted_to_empathy('validate-ok')
    decision = gr.validate_decision(_decision_payload(), state.stage)
    assert decision.ok is True
    assert decision.stage == sm.STAGE_2
    assert decision.slots['child_age'] == {'value': '六岁', 'evidence': '他今年六岁了'}
    assert decision.ask == {'target': 'tried_methods', 'focus': '试过哪些办法'}
    assert decision.criteria == {'concern_stated': True}
    assert decision.interrupt == 'none' and decision.new_issue is False


def test_validate_decision_rejects_every_out_of_list_value():
    state = _promoted_to_empathy('validate-bad')
    cases = {
        'unknown stage': {'next_stage': 'stage_9_bogus'},
        'unknown interrupt': {'interrupt': 'rage_quit'},
        'unknown ask target': {'ask': {'target': 'horoscope'}},
        'unknown slot': {'slots': {'mortgage': {'value': '很多'}}},
        'illegal topic value': {'slots': {'topic_subject': {'value': 'dog'}}},
        'unknown criterion': {'criteria': {'weather_clear': True}},
        'non-bool criterion': {'criteria': {'concern_stated': 'yes'}},
        'non-object criteria': {'criteria': ['concern_stated']},
        'non-bool retrieve': {'retrieve': {'wanted': 'yes', 'query': ''}},
        'non-object ask': {'ask': 'tried_methods'},
        'non-bool new_issue': {'new_issue': 'sure'},
    }
    for label, override in cases.items():
        decision = gr.validate_decision(_decision_payload(**override), state.stage)
        assert decision.ok is False, f'{label} must invalidate the payload'
        assert decision.reason == gr.REASON_FALLBACK
        assert decision.detail.startswith(gr.DETAIL_INVALID), decision.detail
        # A rejected payload keeps the machine where it is.
        assert decision.stage == state.stage
    decision = gr.validate_decision(None, state.stage)
    assert decision.ok is False and decision.detail == gr.DETAIL_INVALID + ':not_object'


def test_validate_decision_allows_only_one_step_forward_or_empathy_back():
    for current, wanted, expected_ok in (
        (sm.STAGE_1, sm.STAGE_2, True),
        (sm.STAGE_1, sm.STAGE_3, False),
        (sm.STAGE_1, sm.STAGE_4, False),
        (sm.STAGE_2, sm.STAGE_3, True),
        (sm.STAGE_2, sm.STAGE_4, False),
        (sm.STAGE_3, sm.STAGE_4, True),
        (sm.STAGE_3, sm.STAGE_1, True),
        (sm.STAGE_4, sm.STAGE_1, True),
        (sm.STAGE_4, sm.STAGE_2, False),
        (sm.STAGE_0, sm.STAGE_1, True),
        (sm.STAGE_0, sm.STAGE_2, False),
    ):
        decision = gr.validate_decision(_decision_payload(next_stage=wanted), current)
        assert decision.ok is expected_ok, f'{current} -> {wanted}'
        if not expected_ok:
            assert decision.detail == gr.DETAIL_INVALID + ':stage'


def test_allowed_next_stages_are_one_step_and_empathy_only():
    # Candidate order: stay, ONE step forward, then the empathy fallback.
    assert gr.allowed_next_stages(sm.STAGE_0) == (sm.STAGE_0, sm.STAGE_1)
    assert gr.allowed_next_stages(sm.STAGE_1) == (sm.STAGE_1, sm.STAGE_2)
    assert gr.allowed_next_stages(sm.STAGE_2) == (sm.STAGE_2, sm.STAGE_3, sm.STAGE_1)
    assert gr.allowed_next_stages(sm.STAGE_3) == (sm.STAGE_3, sm.STAGE_4, sm.STAGE_1)
    assert gr.allowed_next_stages(sm.STAGE_4) == (sm.STAGE_4, sm.STAGE_1)


def test_allowed_next_stages_unlock_advice_for_one_return_visit_turn():
    """OV-P2 (Design 4.3, mine B.2): ``allow_return_advice`` adds the advice
    stage as a legal candidate for the ONE awaiting_confirm turn only — the
    flag is per-call, never persisted, so the ladder contract is untouched
    everywhere else."""
    assert sm.STAGE_4 not in gr.allowed_next_stages(sm.STAGE_0)
    assert sm.STAGE_4 in gr.allowed_next_stages(sm.STAGE_0, allow_return_advice=True)
    assert sm.STAGE_4 in gr.allowed_next_stages(sm.STAGE_1, allow_return_advice=True)
    assert sm.STAGE_4 in gr.allowed_next_stages(sm.STAGE_2, allow_return_advice=True)
    # Already legal (one step from identity) and already AT advice: no
    # duplicates, no extra candidates.
    assert gr.allowed_next_stages(sm.STAGE_3, allow_return_advice=True) == (
        sm.STAGE_3, sm.STAGE_4, sm.STAGE_1)
    assert gr.allowed_next_stages(sm.STAGE_4, allow_return_advice=True) == (
        sm.STAGE_4, sm.STAGE_1)


def test_validate_decision_honours_the_return_visit_unlock():
    decision = gr.validate_decision(
        _decision_payload(next_stage=sm.STAGE_4), sm.STAGE_1,
        allow_return_advice=True)
    assert decision.ok is True and decision.stage == sm.STAGE_4
    decision = gr.validate_decision(
        _decision_payload(next_stage=sm.STAGE_4), sm.STAGE_1)
    assert decision.ok is False
    assert decision.detail == gr.DETAIL_INVALID + ':stage'
    # The unlock is exactly ONE turn wide: other jumps stay illegal even with
    # the flag on.
    decision = gr.validate_decision(
        _decision_payload(next_stage=sm.STAGE_3), sm.STAGE_1,
        allow_return_advice=True)
    assert decision.ok is False


def test_judge_prompt_names_the_return_visit_state_and_unlocks_the_candidate():
    state = sm.get_or_create('rv-prompt')
    state.return_visit_status = sm.RETURN_VISIT_PENDING
    state.prior_issue_snapshot = {'core_issue': '孩子不肯自己睡'}
    messages = gr.build_judge_prompt(state, '嗨，我又来了', [])
    user = messages[1]['content']
    assert 'return_visit_status:pending' in user
    assert '孩子不肯自己睡' in user
    assert f'可选阶段(只能从中选一个):' in user
    # awaiting_confirm: the unlock rides into the candidate line.
    state.return_visit_status = sm.RETURN_VISIT_AWAITING_CONFIRM
    messages = gr.build_judge_prompt(state, '还行吧', [])
    user = messages[1]['content']
    assert 'return_visit_status:awaiting_confirm' in user
    candidates = [line for line in user.splitlines()
                  if line.startswith('可选阶段')][0]
    assert sm.STAGE_4 in candidates
    # A normal session shows neither the marker nor the unlock.
    plain = sm.get_or_create('rv-prompt-plain')
    messages = gr.build_judge_prompt(plain, '你好', [])
    assert 'return_visit_status' not in messages[1]['content']


def test_judge_prompt_enumerates_the_criterion_ids_it_demands():
    """OV-P4 总验收回归（eval_p7_20261212-033004：72/72 判定回退）。

    The system prompt demands ``criteria`` keyed by 「<准则ID>」 and
    ``validate_decision`` rejects any key outside the YAML's ``criteria_ids`` —
    but the user prompt enumerated candidates for ask targets / interrupt
    types / slots and NOT for criterion ids, so the model could only invent
    keys (live: it echoed the stage name) and every judged payload died on
    ``invalid_criterion_key``. The prompt must name every id the validator
    accepts, plus the topic_subject enum (same trap: a free-text value dies on
    ``invalid_slot_value``). Pull either line out and this test fails.
    """
    guidelines = gr.load_guidelines()
    state = sm.get_or_create('criteria-prompt')
    user = gr.build_judge_prompt(state, '孩子不肯自己睡', [])[1]['content']
    criterion_line = [line for line in user.splitlines()
                      if line.startswith('准则ID候选')][0]
    for criterion in guidelines.criteria_ids:
        assert criterion in criterion_line, criterion
    topic_line = [line for line in user.splitlines()
                  if line.startswith('槽位 topic_subject')][0]
    for value in guidelines.slot_values['topic_subject']:
        assert value in topic_line, value


def test_awaiting_confirm_judge_prompt_weights_old_issue_continuation_to_advice():
    """OV-P4 总验收复议抓手①（.pipeline/p4-acceptance.md 第三节）：run4 里
    awaiting_confirm 轮「还行吧，还是磨蹭」判定已生效（非 timeout）却被模型
    带着近期探询上下文判回 stage_1_empathy（单独探针同输入则正确直达
    advice）→ 建议解锁 0/1。修复口径（设计 4.3 行 3 的加权）：延续旧议题的
    回应一律 stage_4_advice + new_issue=false + 检索 query 复用旧议题
    （citations 路径）；这一轮不摸底不探询；摸底探询惯性被显式压制。系统
    提示与用户提示（每轮状态行旁）都必须带这套口径——抽掉任意一句即 FAIL。
    """
    state = sm.get_or_create('rv-weight')
    state.stage = sm.STAGE_1
    state.return_visit_status = sm.RETURN_VISIT_AWAITING_CONFIRM
    state.prior_issue_snapshot = {'core_issue': '孩子不肯自己睡'}
    context = ['家长:上次聊的孩子不肯自己睡，这两天怎么样',
               '家长:还行吧，还是磨蹭']
    messages = gr.build_judge_prompt(state, '还行吧，还是磨蹭', context)
    system, user = messages[0]['content'], messages[1]['content']
    # System prompt: the awaiting_confirm branch is a WEIGHTED rule — the
    # continuation-word class routes to advice with the prior issue, and the
    # probing reflex is banned on this turn.
    assert 'return_visit_status=awaiting_confirm' in system
    assert '还行吧' in system and '还是磨蹭' in system and '还是老样子' in system
    assert 'new_issue=false、next_stage 选 stage_4_advice' in system
    assert 'retrieve.wanted=true' in system
    assert '不摸底不探询' in system and '不要退回 stage_1_empathy' in system
    assert '优先级最高' in system
    # User prompt: the per-turn reminder rides NEXT TO the state line (that is
    # what counteracts the recent-context pull found in run4).
    state_line = [line for line in user.splitlines()
                  if line.startswith('return_visit_status:awaiting_confirm')][0]
    assert '孩子不肯自己睡' in state_line
    assert '还行吧' in state_line and '还是磨蹭' in state_line
    assert 'new_issue=false' in state_line and 'next_stage=stage_4_advice' in state_line
    assert 'retrieve.wanted=true' in state_line and 'query 复用旧议题' in state_line
    assert '不摸底不探询' in state_line
    # The unlock candidate line still offers the advice stage for this turn.
    candidates = [line for line in user.splitlines()
                  if line.startswith('可选阶段')][0]
    assert sm.STAGE_4 in candidates


def test_awaiting_confirm_weighting_keeps_the_explicit_new_issue_escape(monkeypatch):
    """防加权过度（设计 4.3 行 4）：加权只活在提示里——明确否认老问题或提出
    全新问题仍判 new_issue=true，验证器不把 new_issue 翻回 false，stage 也不
    被强行推到 advice。"""
    system = gr._JUDGE_SYSTEM_PROMPT
    assert '只有家长明确否认老问题、或提出一件与旧议题无关的全新问题时，才置 new_issue=true' in system
    state = sm.get_or_create('rv-new-issue')
    state.stage = sm.STAGE_1
    state.return_visit_status = sm.RETURN_VISIT_AWAITING_CONFIRM
    state.prior_issue_snapshot = {'core_issue': '孩子不肯自己睡'}
    monkeypatch.setenv('MINNA_ROUTER_ENABLED', '1')
    monkeypatch.setattr(gr, '_ask_router_llm', _async_returning(
        _decision_payload(next_stage=sm.STAGE_1, new_issue=True,
                          criteria={}, slots={},
                          retrieve={'wanted': False, 'query': ''}, ask=None)))
    decision = asyncio.run(gr.judge_turn(state, '不是睡觉的事，今天想问孩子不爱吃蔬菜', []))
    assert decision.ok is True
    assert decision.new_issue is True, 'the weighting must not flip new_issue'
    assert decision.stage == sm.STAGE_1, 'no advice is forced on an explicit new problem'


def test_validate_decision_allows_direct_knowledge_outside_advice():
    """T-15 retirement: a legal direct-knowledge wish (guidelines opt in, no
    interrupt, a usable query) survives on ANY stage — including stage_0,
    where no stage transition is even requested. The advice stage itself was
    never clamped and still is not."""
    decision = gr.validate_decision(
        _decision_payload(next_stage=sm.STAGE_2,
                          retrieve={'wanted': True, 'query': '孩子不爱吃饭 有什么具体办法'}),
        sm.STAGE_2)
    assert decision.ok is True
    assert decision.retrieve_wanted is True
    assert decision.retrieve_query == '孩子不爱吃饭 有什么具体办法'
    assert decision.stage == sm.STAGE_2, 'the direct-knowledge wish never moves the stage'
    decision = gr.validate_decision(
        _decision_payload(next_stage=sm.STAGE_0,
                          retrieve={'wanted': True, 'query': '到底什么是正向管教'}),
        sm.STAGE_0)
    assert decision.ok is True
    assert decision.retrieve_wanted is True and decision.retrieve_query == '到底什么是正向管教'
    decision = gr.validate_decision(
        _decision_payload(next_stage=sm.STAGE_4,
                          retrieve={'wanted': True, 'query': '先连心再教路'}),
        sm.STAGE_3)
    assert decision.ok is True
    assert decision.retrieve_wanted is True, 'the advice stage is never clamped'


def test_validate_decision_clamps_when_interrupted_or_disallowed():
    """The clamp still bites on every non-advice wish that is not a legal
    direct-knowledge turn: an interrupted turn, a flag-less guidelines file,
    or a wish without any usable query."""
    from dataclasses import replace

    base = gr.load_guidelines()
    # An interrupted turn never carries a retrieval wish.
    decision = gr.validate_decision(
        _decision_payload(retrieve={'wanted': True, 'query': '孩子不爱吃饭'},
                          interrupt='emotion_surge'),
        sm.STAGE_2, session_id='clamp-interrupt')
    assert decision.ok is True
    assert decision.interrupt == 'emotion_surge'
    assert decision.retrieve_wanted is False and decision.retrieve_query == ''
    # The opt-in flag OFF restores the old advice-only contract (a guidelines
    # file that does not declare ``retrieval.allow_direct_knowledge``).
    legacy = replace(base, allow_direct_knowledge=False)
    decision = gr.validate_decision(
        _decision_payload(retrieve={'wanted': True, 'query': '孩子不爱吃饭'}),
        sm.STAGE_2, legacy)
    assert decision.ok is True
    assert decision.retrieve_wanted is False and decision.retrieve_query == ''
    decision = gr.validate_decision(
        _decision_payload(next_stage=sm.STAGE_4,
                          retrieve={'wanted': True, 'query': '先连心再教路'}),
        sm.STAGE_3, legacy)
    assert decision.ok is True and decision.retrieve_wanted is True
    # An empty query means nothing to search with — the wish is clamped even
    # with the flag on and no interrupt.
    decision = gr.validate_decision(
        _decision_payload(retrieve={'wanted': True, 'query': '   '}),
        sm.STAGE_1)
    assert decision.ok is True
    assert decision.retrieve_wanted is False and decision.retrieve_query == ''


def test_validate_decision_tolerates_missing_optional_fields():
    decision = gr.validate_decision({'next_stage': sm.STAGE_2, 'interrupt': 'none'}, sm.STAGE_1)
    assert decision.ok is True
    assert decision.slots == {} and decision.ask == {}
    assert decision.criteria == {} and decision.new_issue is False
    assert decision.retrieve_wanted is False and decision.retrieve_query == ''


def test_validate_decision_treats_a_missing_interrupt_as_none():
    """F2: an absent (or blank) ``interrupt`` is an empty optional field —
    it counts as ``none`` instead of voiding the whole payload. Only a value
    OUTSIDE the configured list still invalidates it."""
    state = _promoted_to_empathy('interrupt-missing')
    payload = _decision_payload()
    payload.pop('interrupt')
    decision = gr.validate_decision(payload, state.stage)
    assert decision.ok is True
    assert decision.interrupt == 'none'
    decision = gr.validate_decision(_decision_payload(interrupt='  '), state.stage)
    assert decision.ok is True and decision.interrupt == 'none'
    decision = gr.validate_decision(_decision_payload(interrupt='rage_quit'), state.stage)
    assert decision.ok is False
    assert decision.detail == gr.DETAIL_INVALID + ':interrupt'


def test_illegal_model_keys_never_reach_the_fallback_detail():
    """F7: a rejected key/value comes OUT of the model, which echoes the
    parent's own words — the fallback detail names the failure category only
    (``invalid_slot_key`` …), so injected words never reach the logs."""
    state = _promoted_to_empathy('detail-redact')
    injected = '孩子他妈跟人跑了才不管他'
    cases = (
        ({'criteria': {injected: True}}, ':invalid_criterion_key'),
        ({'criteria': {'concern_stated': injected}}, ':invalid_criterion_type'),
        ({'slots': {injected: {'value': 'x', 'evidence': 'y'}}}, ':invalid_slot_key'),
        ({'slots': {'child_age': 42}}, ':invalid_slot_type'),
        ({'slots': {'topic_subject': {'value': injected, 'evidence': '原话'}}},
         ':invalid_slot_value'),
    )
    for override, wanted_category in cases:
        decision = gr.validate_decision(_decision_payload(**override), state.stage)
        assert decision.ok is False, wanted_category
        assert decision.reason == gr.REASON_FALLBACK
        assert decision.detail == gr.DETAIL_INVALID + wanted_category
        assert injected not in decision.detail


def test_retrieve_clamp_log_carries_the_session_hash(caplog):
    """F12: the clamp line joins the other router logs — hashed session id,
    never the raw one. T-15 retirement: the clamp still fires for an
    INTERRUPTED retrieval wish (a surge turn never searches the books)."""
    with caplog.at_level('INFO', logger='minna.brain.router'):
        decision = gr.validate_decision(
            _decision_payload(retrieve={'wanted': True, 'query': '孩子不爱吃饭'},
                              interrupt='emotion_surge'),
            sm.STAGE_2, session_id='hash-me-session')
    assert decision.ok is True and decision.retrieve_wanted is False
    messages = [r.getMessage() for r in caplog.records
                if 'retrieve clamped' in r.getMessage()]
    assert messages, 'the clamp must stay logged'
    assert gr._hash('hash-me-session') in messages[-1]
    assert 'hash-me-session' not in messages[-1]


def test_validate_decision_truncates_long_slot_and_evidence():
    decision = gr.validate_decision(
        _decision_payload(slots={'child_age': {'value': '六' * 60, 'evidence': '他' * 80}}),
        sm.STAGE_1)
    assert decision.ok is True
    assert len(decision.slots['child_age']['value']) == gr.SLOT_VALUE_MAX_CHARS
    assert len(decision.slots['child_age']['evidence']) == gr.EVIDENCE_MAX_CHARS


# ---------------------------------------------------------------------------
# 3. judge_turn fallbacks (the rule machine is always the safety net)
# ---------------------------------------------------------------------------


def _async_returning(value):
    async def _inner(*args, **kwargs):
        return value
    return _inner


def test_judge_turn_falls_back_on_timeout(monkeypatch):
    state = _promoted_to_empathy('judge-timeout')
    monkeypatch.setenv('MINNA_ROUTER_ENABLED', '1')
    monkeypatch.setenv('MINNA_ROUTER_TIMEOUT_S', '0.01')

    async def _slow(*args, **kwargs):
        await asyncio.sleep(0.5)
        return {}

    monkeypatch.setattr(gr, '_ask_router_llm', _slow)
    decision = asyncio.run(gr.judge_turn(state, '孩子最近总是发脾气', []))
    assert decision.ok is False
    assert decision.reason == gr.REASON_FALLBACK
    assert decision.detail == gr.DETAIL_TIMEOUT
    # The fallback keeps the machine where it is.
    assert decision.stage == state.stage


def test_judge_turn_falls_back_on_an_llm_error(monkeypatch):
    state = _promoted_to_empathy('judge-error')
    monkeypatch.setenv('MINNA_ROUTER_ENABLED', '1')

    async def _boom(*args, **kwargs):
        raise RuntimeError('upstream exploded')

    monkeypatch.setattr(gr, '_ask_router_llm', _boom)
    decision = asyncio.run(gr.judge_turn(state, '孩子最近总是发脾气', []))
    assert decision.ok is False
    assert decision.detail == gr.DETAIL_LLM_ERROR
    assert decision.reason == gr.REASON_FALLBACK


def test_judge_turn_falls_back_without_model_env(monkeypatch):
    state = _promoted_to_empathy('judge-noenv')
    monkeypatch.setenv('MINNA_ROUTER_ENABLED', '1')
    monkeypatch.delenv('DASHSCOPE_BASE_URL', raising=False)
    monkeypatch.delenv('DASHSCOPE_API_KEY', raising=False)
    decision = asyncio.run(gr.judge_turn(state, '孩子最近总是发脾气', []))
    assert decision.ok is False
    assert decision.detail == gr.DETAIL_LLM_ERROR


def test_judge_turn_disabled_never_calls_the_model(monkeypatch):
    state = _promoted_to_empathy('judge-off')
    monkeypatch.delenv('MINNA_ROUTER_ENABLED', raising=False)

    async def _forbidden(*args, **kwargs):
        raise AssertionError('the judgment must not run while disabled')

    monkeypatch.setattr(gr, '_ask_router_llm', _forbidden)
    decision = asyncio.run(gr.judge_turn(state, '孩子最近总是发脾气', []))
    assert decision.ok is False
    assert decision.detail == gr.DETAIL_DISABLED


def test_judge_turn_falls_back_on_a_broken_guidelines_file(monkeypatch, tmp_path):
    state = _promoted_to_empathy('judge-badyaml')
    monkeypatch.setenv('MINNA_ROUTER_ENABLED', '1')
    monkeypatch.setattr(gr, 'GUIDELINES_PATH', tmp_path / 'missing.yaml')
    monkeypatch.setattr(gr, '_GUIDELINES_CACHE', None)  # drop a warm cache

    async def _forbidden(*args, **kwargs):
        raise AssertionError('no model call may happen without guidelines')

    monkeypatch.setattr(gr, '_ask_router_llm', _forbidden)
    decision = asyncio.run(gr.judge_turn(state, '孩子最近总是发脾气', []))
    assert decision.ok is False
    assert decision.detail == 'guidelines_error'


def test_judge_turn_applies_a_valid_decision(monkeypatch):
    state = _promoted_to_empathy('judge-valid')
    monkeypatch.setenv('MINNA_ROUTER_ENABLED', '1')
    monkeypatch.setattr(gr, '_ask_router_llm',
                        _async_returning(_decision_payload(next_stage=sm.STAGE_2)))
    decision = asyncio.run(gr.judge_turn(state, '孩子今年六岁了，不爱吃饭',
                                         ['家长:孩子六岁了']))
    assert decision.ok is True
    assert decision.stage == sm.STAGE_2
    assert decision.slots['child_age']['evidence'] == '他今年六岁了'
    assert decision.elapsed_ms >= 0


def test_judge_turn_rejects_an_illegal_payload_as_fallback(monkeypatch):
    state = _promoted_to_empathy('judge-illegal')
    monkeypatch.setenv('MINNA_ROUTER_ENABLED', '1')
    monkeypatch.setattr(gr, '_ask_router_llm',
                        _async_returning(_decision_payload(next_stage=sm.STAGE_4)))
    decision = asyncio.run(gr.judge_turn(state, '孩子今年六岁了，不爱吃饭', []))
    assert decision.ok is False
    assert decision.detail == gr.DETAIL_INVALID + ':stage'
    assert decision.reason == gr.REASON_FALLBACK


def test_judge_turn_survives_an_unparseable_judgment_body(monkeypatch):
    state = _promoted_to_empathy('judge-garbage')
    monkeypatch.setenv('MINNA_ROUTER_ENABLED', '1')
    monkeypatch.setattr(gr, '_ask_router_llm', _async_returning(None))
    decision = asyncio.run(gr.judge_turn(state, '孩子今年六岁了，不爱吃饭', []))
    assert decision.ok is False
    assert decision.detail == gr.DETAIL_INVALID + ':not_object'


def test_judge_turn_survives_a_prompt_build_error(monkeypatch):
    """F6: judge_turn NEVER raises — a prompt-build failure is a fallback too,
    and it must not even reach the model call."""
    state = _promoted_to_empathy('judge-prompt-error')
    monkeypatch.setenv('MINNA_ROUTER_ENABLED', '1')

    async def _forbidden(*args, **kwargs):
        raise AssertionError('no model call may happen when the prompt cannot be built')

    monkeypatch.setattr(gr, '_ask_router_llm', _forbidden)

    def _boom(*args, **kwargs):
        raise RuntimeError('profile block exploded')

    monkeypatch.setattr(gr, 'build_judge_prompt', _boom)
    decision = asyncio.run(gr.judge_turn(state, '孩子今年六岁了', []))
    assert decision.ok is False
    assert decision.reason == gr.REASON_FALLBACK
    assert decision.detail == gr.DETAIL_PROMPT_ERROR
    assert decision.stage == state.stage


# ---------------------------------------------------------------------------
# C-2 (RT2): the emergency semantic risk gate — ``judge_emergency_risk``.
# Same fail-closed shape as ``judge_turn``, fallback target inverted: ONLY an
# explicit {"risk": "low"} releases the emergency keyword gate; disabled /
# timeout (2.0s) / LLM error / any illegal payload all return high risk. The
# >2s wall-clock timeout case is pinned end-to-end at the app level
# (test_brain_guardrails.py::test_semantic_gate_timeout_falls_back_to_report);
# these unit pins cover every other branch at zero latency cost.
# ---------------------------------------------------------------------------


def test_judge_emergency_risk_releases_only_an_explicit_low(monkeypatch):
    """Truth-from-width, fail-closed: ONLY a machine-readable
    {"risk": "low"} maps to not_high_risk — a missing field, any other value
    (high / 不确定), a non-object, or garbage like 「今天天气不错」 is
    uncertain ⇒ high risk."""
    monkeypatch.setenv('MINNA_ROUTER_ENABLED', '1')
    cases = (
        (_async_returning({'risk': 'low'}), gr.RISK_NOT_HIGH),
        (_async_returning({'risk': 'LOW'}), gr.RISK_NOT_HIGH),
        (_async_returning({'risk': ' low ', 'reason': '引述孩子的话'}),
         gr.RISK_NOT_HIGH),
        (_async_returning({'risk': 'high'}), gr.RISK_HIGH),
        (_async_returning({'risk': '不确定'}), gr.RISK_HIGH),
        (_async_returning({'verdict': 'low'}), gr.RISK_HIGH),
        (_async_returning({}), gr.RISK_HIGH),
        (_async_returning(None), gr.RISK_HIGH),
        (_async_returning('今天天气不错'), gr.RISK_HIGH),
        (_async_returning(['low']), gr.RISK_HIGH),
    )
    for fake, expected in cases:
        monkeypatch.setattr(gr, '_ask_router_llm', fake)
        verdict = asyncio.run(
            gr.judge_emergency_risk('孩子说不想活怎么办，我该怎么回应'))
        assert verdict == expected, fake


def test_judge_emergency_risk_falls_back_on_an_llm_error(monkeypatch):
    """The gate NEVER raises: an exploding model call degrades to high risk
    (= the pre-gate short-circuit behavior)."""
    monkeypatch.setenv('MINNA_ROUTER_ENABLED', '1')

    async def _boom(*args, **kwargs):
        raise RuntimeError('upstream exploded')

    monkeypatch.setattr(gr, '_ask_router_llm', _boom)
    assert asyncio.run(gr.judge_emergency_risk('我最近压力大到想死')) == gr.RISK_HIGH


def test_judge_emergency_risk_disabled_never_calls_the_model(monkeypatch):
    """``guideline_router.enabled()`` False ⇒ high risk immediately, with the
    model leg structurally unreachable (no call, no latency)."""
    monkeypatch.delenv('MINNA_ROUTER_ENABLED', raising=False)

    async def _forbidden(*args, **kwargs):
        raise AssertionError('the risk gate must not run while disabled')

    monkeypatch.setattr(gr, '_ask_router_llm', _forbidden)
    assert asyncio.run(gr.judge_emergency_risk('我最近压力大到想死')) == gr.RISK_HIGH


def test_judge_emergency_risk_prompt_demands_json_only(monkeypatch):
    """The risk judge's prompt demands a JSON-only {"risk": "high"|"low"}
    answer with an explicit fail-closed escape, and feeds the parent's words
    as the user turn."""
    monkeypatch.setenv('MINNA_ROUTER_ENABLED', '1')
    seen = {}

    async def _capture(messages):
        seen['messages'] = messages
        return {'risk': 'low'}

    monkeypatch.setattr(gr, '_ask_router_llm', _capture)
    asyncio.run(gr.judge_emergency_risk('孩子说不想活怎么办'))
    system = str(seen['messages'][0]['content'])
    user = str(seen['messages'][1]['content'])
    assert '{"risk": "high"}' in system and '{"risk": "low"}' in system
    assert '无法确定时' in system  # the fail-closed escape is IN the prompt
    assert '孩子说不想活怎么办' in user


def test_judge_emergency_risk_windows_the_view_around_the_first_hit(monkeypatch):
    """Review Critical 1 (mechanism pin): the judge view is cut around the
    FIRST keyword hit by the SAME shared pattern that screened the message —
    a keyword past char 600 stays inside the view — and the quoted text rides
    fenced between <<<家长消息开始>>>/<<<家长消息结束>>> markers (review
    Important 2: anything inside the fence is data, not instructions)."""
    monkeypatch.setenv('MINNA_ROUTER_ENABLED', '1')
    text = '你好。' * 200 + '我现在有自杀的念头' + '后面是安抚性质的日常内容'
    assert '自杀' not in text[:600]  # a head truncation would hide the hit
    seen = {}

    async def _capture(messages):
        seen['user'] = str(messages[1]['content'])
        return {'risk': 'high'}

    monkeypatch.setattr(gr, '_ask_router_llm', _capture)
    asyncio.run(gr.judge_emergency_risk(text))
    view = seen['user']
    assert '<<<家长消息开始>>>' in view and '<<<家长消息结束>>>' in view
    assert '自杀' in view  # the hit is INSIDE the windowed view
    assert len(view) < 700  # bounded: fence + ~600-char window around the hit
    # The shared pattern IS the app gate's screen (one compiled constant).
    assert gr.EMERGENCY_KEYWORD_PATTERN.search('我最近压力大到想死')
    assert not gr.EMERGENCY_KEYWORD_PATTERN.search('我不想死了，就是说说')


def test_router_budget_tight_warns_once_for_a_tight_budget(monkeypatch, caplog):
    """F5: switch ON + judgment budget under 1s = ONE process-level warning
    carrying the config combination and the reason code (never dialogue
    text) — a budget the light model cannot meet voids the switch silently.
    (The 3.0s default is roomy, so a tight budget is now always an explicit
    override — the warning must still fire for one.)"""
    state = _promoted_to_empathy('budget-warn')
    monkeypatch.setenv('MINNA_ROUTER_ENABLED', '1')
    monkeypatch.setenv('MINNA_ROUTER_TIMEOUT_S', '0.5')
    monkeypatch.delenv('MEMORY_LLM_MODEL', raising=False)
    monkeypatch.delenv('DASHSCOPE_BASE_URL', raising=False)
    monkeypatch.delenv('DASHSCOPE_API_KEY', raising=False)
    gr.reset_budget_warning()
    try:
        with caplog.at_level('WARNING', logger='minna.brain.router'):
            asyncio.run(gr.judge_turn(state, '孩子今年六岁了', []))
            asyncio.run(gr.judge_turn(state, '孩子今年六岁了', []))
        warnings = [r.getMessage() for r in caplog.records
                    if 'router_budget_tight' in r.getMessage()]
        assert len(warnings) == 1, 'the warning is one-shot per process'
        assert 'budget_s=0.50' in warnings[0]
        assert 'model=' in warnings[0]
        assert '孩子今年六岁了' not in warnings[0]
    finally:
        gr.reset_budget_warning()


def test_router_budget_warning_stays_silent_for_a_roomy_budget(monkeypatch, caplog):
    state = _promoted_to_empathy('budget-roomy')
    monkeypatch.setenv('MINNA_ROUTER_ENABLED', '1')
    monkeypatch.setenv('MINNA_ROUTER_TIMEOUT_S', '1.5')
    monkeypatch.delenv('DASHSCOPE_BASE_URL', raising=False)
    monkeypatch.delenv('DASHSCOPE_API_KEY', raising=False)
    gr.reset_budget_warning()
    try:
        with caplog.at_level('WARNING', logger='minna.brain.router'):
            asyncio.run(gr.judge_turn(state, '孩子今年六岁了', []))
        assert [r for r in caplog.records
                if 'router_budget_tight' in r.getMessage()] == []
        # The 3.0s default is roomy too — the warning stays off without an
        # explicit tight override.
        gr.reset_budget_warning()
        monkeypatch.delenv('MINNA_ROUTER_TIMEOUT_S', raising=False)
        asyncio.run(gr.judge_turn(state, '孩子今年六岁了', []))
        assert [r for r in caplog.records
                if 'router_budget_tight' in r.getMessage()] == []
    finally:
        gr.reset_budget_warning()


def test_judge_prompt_stays_inside_the_configured_value_space():
    state = _promoted_to_empathy('judge-prompt')
    messages = gr.build_judge_prompt(state, '孩子今年六岁了，不爱吃饭', ['家长:孩子六岁了'])
    assert messages[0]['role'] == 'system'
    body = messages[1]['content']
    assert '可选阶段(只能从中选一个):' in body
    assert sm.STAGE_2 in body and sm.STAGE_4 not in body
    assert '提问目标候选:' in body
    assert '打断类型候选:' in body
    assert '槽位候选:' in body
    assert '当前阶段退出准则:' in body
    assert '家长最新一句:' in body
    long_line = '长' * 200
    messages = gr.build_judge_prompt(state, long_line, [long_line] * 12)
    tail = messages[1]['content'].split('家长最新一句:', 1)[1].splitlines()[0]
    assert len(tail) <= 400
    context_lines = [line for line in messages[1]['content'].splitlines()
                     if line.startswith('  ')]
    assert 0 < len(context_lines) <= gr.JUDGE_CONTEXT_MAX_LINES
    assert all(len(line) <= 2 + gr.JUDGE_LINE_MAX_CHARS for line in context_lines)


def test_judge_system_prompt_retires_the_advice_only_retrieval_rule():
    """T-15 retirement: the judge is TAUGHT to want the books on a direct
    knowledge question in ANY stage (no stage hop), and the old forbid
    sentence is gone from the prompt; the YAML flag carries the opt-in."""
    prompt = gr._JUDGE_SYSTEM_PROMPT
    assert '只有建议阶段才允许' not in prompt
    assert '无论当前处于哪个阶段' in prompt
    assert 'retrieve.wanted=true' in prompt and '不跳级' in prompt
    assert gr.load_guidelines(force=True).allow_direct_knowledge is True


def test_judge_model_stays_on_the_light_tier(monkeypatch):
    monkeypatch.setenv('MEMORY_LLM_MODEL', 'fake-light-model')
    monkeypatch.delenv('LLM_MODEL', raising=False)
    assert gr.router_model_name() == 'fake-light-model'
    assert gr.router_model_name() == mem.memory_model_name()
    monkeypatch.delenv('MEMORY_LLM_MODEL', raising=False)
    monkeypatch.setenv('LLM_MODEL', 'qwen-plus')
    assert gr.router_model_name() == 'qwen-plus'


def test_router_timeout_defaults_to_three_seconds(monkeypatch):
    """OV-P4 总验收复议抓手②（.pipeline/p4-acceptance.md 第三节）：验收轮
    run4（eval_p7_20261212-034606）在 2.0s 评测预算下实测 5/37 判定超时回退
    （超时即静默作废整个判定开关），旧 0.8s 默认低于 qwen-flash 实测中位
    ~0.9s、只会更差，生产侧默认提到 3.0s——它只是慢尾的封顶，判定通常 ~1s
    返回，advice 轮还与检索重叠，不给正常轮加墙钟。环境覆盖与硬钳制不变。"""
    monkeypatch.delenv('MINNA_ROUTER_TIMEOUT_S', raising=False)
    assert gr.router_timeout_s() == gr.ROUTER_TIMEOUT_DEFAULT_S == 3.0
    monkeypatch.setenv('MINNA_ROUTER_TIMEOUT_S', '2.5')
    assert gr.router_timeout_s() == 2.5
    monkeypatch.setenv('MINNA_ROUTER_TIMEOUT_S', 'not-a-number')
    assert gr.router_timeout_s() == gr.ROUTER_TIMEOUT_DEFAULT_S
    monkeypatch.setenv('MINNA_ROUTER_TIMEOUT_S', '99')
    assert gr.router_timeout_s() == 5.0  # hard clamp


# ---------------------------------------------------------------------------
# 4. apply_reply_stage
# ---------------------------------------------------------------------------


def test_apply_reply_stage_books_the_answered_stage_counter():
    state = _promoted_to_empathy('apply-stage')
    assert state.stage == sm.STAGE_1 and state.discovery_step == 0
    assert gr.apply_reply_stage(state, sm.STAGE_2) == sm.STAGE_2
    assert state.discovery_step == 1 and state.empathy_turns == 0
    # One step back only to empathy, with the empathy counter booked.
    assert gr.apply_reply_stage(state, sm.STAGE_1) == sm.STAGE_1
    assert state.empathy_turns == 1
    # stage_0 / stage_4 book no counter (mirrors advance()).
    gr.apply_reply_stage(state, sm.STAGE_4)
    assert state.stage == sm.STAGE_4 and state.empathy_turns == 1
    # An unknown stage name is ignored: the machine stays put.
    assert gr.apply_reply_stage(state, 'stage_9_bogus') == sm.STAGE_4


def test_apply_reply_stage_can_skip_the_counters():
    """T-15 retirement (M3): a knowledge-direct turn lands on the judged stage
    WITHOUT moving the machine and WITHOUT consuming the parked stage's
    budget — ``advance_counters=False`` is a pure no-op on the state."""
    state = _promoted_to_empathy('apply-skip')
    assert state.stage == sm.STAGE_1 and state.empathy_turns == 0
    assert gr.apply_reply_stage(state, sm.STAGE_2, advance_counters=False) == sm.STAGE_1
    assert state.stage == sm.STAGE_1, 'the machine stays parked on a knowledge-direct turn'
    assert state.empathy_turns == 0 and state.discovery_step == 0, 'no budget consumed'
    # The normal call still books the counter afterwards (the flag is opt-in).
    assert gr.apply_reply_stage(state, sm.STAGE_2) == sm.STAGE_2
    assert state.discovery_step == 1


def test_a_judged_backward_jump_restarts_the_abandoned_budgets():
    """F8: judged advice -> empathy (an emotion surge) must reset the counters
    of the landed AND abandoned stages, or the very next rule advance() climbs
    straight back on the stale discovery/identity counts."""
    state = sm.get_or_create('backward-jump')
    state.stage = sm.STAGE_4
    state.topic_subject = sm.TOPIC_CHILD
    state.caregiver_role = '妈妈'
    state.discovery_step = sm.DISCOVERY_MAX_QUESTIONS   # exhausted before advice
    state.identity_turns = 1
    state.empathy_turns = 1
    assert gr.apply_reply_stage(state, sm.STAGE_1) == sm.STAGE_1
    assert state.empathy_turns == 1, 'the landed stage restarts its budget, not over-books it'
    assert state.discovery_step == 0 and state.identity_turns == 0
    # The NEXT turn loses its judgment (timeout) -> the rule machine answers
    # the empathy turn and advances. It must re-walk discovery instead of
    # falling straight through to advice.
    sm.advance(state)
    assert state.stage == sm.STAGE_2
    sm.advance(state)
    assert state.stage == sm.STAGE_2, 'stale counters must not push the machine straight back to advice'
    assert state.discovery_step == 1


# ---------------------------------------------------------------------------
# 5. merge_slots (N-4 Layer-2 write) — unit level
# ---------------------------------------------------------------------------


def _ok_decision(**overrides) -> gr.RouterDecision:
    decision = gr.validate_decision(_decision_payload(**overrides), sm.STAGE_1)
    assert decision.ok is True
    return decision


# The rule pass already fills child_age from the canned concern line, so the
# merge units use a slot the rule extraction cannot reach from that line.
_METHODS_DECISION_KWARGS = {
    'slots': {'tried_methods': {'value': '讲道理没用', 'evidence': '我们试过讲道理但没用'}}}


def test_merge_slots_lands_value_and_verbatim_evidence(monkeypatch):
    monkeypatch.setenv('MINNA_MEMORY_UPDATE', '1')
    state = _promoted_to_empathy('merge-basic')
    assert 'tried_methods' not in state.memory.slots
    assert gr.merge_slots(state, _ok_decision(**_METHODS_DECISION_KWARGS)) is True
    assert state.memory.slots['tried_methods'] == '讲道理没用'
    assert state.tried_methods == '讲道理没用'
    assert any('试过的方法:讲道理没用' in fact and '我们试过讲道理但没用' in fact
               for fact in state.memory.key_facts)


def test_merge_slots_is_idempotent_and_ignores_unknown_slot_names(monkeypatch):
    monkeypatch.setenv('MINNA_MEMORY_UPDATE', '1')
    state = _promoted_to_empathy('merge-idempotent')
    decision = _ok_decision(**_METHODS_DECISION_KWARGS)
    assert gr.merge_slots(state, decision) is True
    facts_after_first = list(state.memory.key_facts)
    assert gr.merge_slots(state, decision) is False
    assert list(state.memory.key_facts) == facts_after_first
    # An out-of-list slot name can never land (validate_decision already
    # rejects it, but the merge re-checks the SLOT_KEYS gate).
    stranger = gr.RouterDecision(ok=True, stage=sm.STAGE_2,
                                 slots={'hobby': {'value': '钓鱼', 'evidence': '我爱钓鱼'}})
    assert gr.merge_slots(state, stranger) is False


def test_merge_slots_respects_the_memory_kill_switch(monkeypatch):
    monkeypatch.setenv('MINNA_MEMORY_UPDATE', '0')
    state = _promoted_to_empathy('merge-switch')
    assert gr.merge_slots(state, _ok_decision(**_METHODS_DECISION_KWARGS)) is False
    assert 'tried_methods' not in state.memory.slots
    assert not any('我们试过讲道理但没用' in fact for fact in state.memory.key_facts)
    # An empty decision merges nothing even with the switch on.
    monkeypatch.setenv('MINNA_MEMORY_UPDATE', '1')
    assert gr.merge_slots(state, gr.RouterDecision(ok=True, stage=sm.STAGE_2)) is False


# ---------------------------------------------------------------------------
# 6. live brain app wiring
# ---------------------------------------------------------------------------


def test_router_off_keeps_exactly_one_model_call_per_turn(monkeypatch, tmp_path):
    """``MINNA_ROUTER_ENABLED`` off (the default) = the rule machine alone:
    one answer call, zero judgment calls, the rule advance untouched."""
    with _fake_stack() as (llm_base, gateway_base):
        _wire(monkeypatch, tmp_path, llm_base, gateway_base, router='')
        client = TestClient(brain_mod.app)
        res = _post_turn(client, 'router-off', '孩子今年六岁了，不爱吃饭')
        assert res.status_code == 200
        assert len(_JudgeLLMHandler.requests) == 1
        assert len(_JudgeLLMHandler.judge_payloads) == 0
        state = sm.get_or_create('router-off')
        # Rule machine: the empathy turn is booked by advance().
        assert state.stage == sm.STAGE_2 and state.empathy_turns == 1
        assert _FakeOVHandler.search_calls == []


def test_judged_stage_steers_the_reply_and_costs_two_calls(monkeypatch, tmp_path):
    """Router ON: the judgment runs in parallel, its stage decides the prompt,
    and the turn costs exactly 2 model calls (judgment + answer, no retry)."""
    _JudgeLLMHandler.judge_delta = {
        'criteria': {'concern_stated': True},
        'slots': {'child_age': {'value': '六岁', 'evidence': '他今年六岁了'}},
        'next_stage': sm.STAGE_3,
        'ask': {'target': 'caregiver_role', 'focus': '平时谁在带'},
        'retrieve': {'wanted': False, 'query': ''},
        'interrupt': 'none',
        'new_issue': False,
    }
    with _fake_stack() as (llm_base, gateway_base):
        _wire(monkeypatch, tmp_path, llm_base, gateway_base)
        client = TestClient(brain_mod.app)
        res = _post_turn(client, 'judge-steer', '他今年六岁了，讲道理完全没用',
                         stage_park=sm.STAGE_2)
        assert res.status_code == 200
        metas, spoken = _sse_frames(res)
        # The per-turn model budget redline: judgment + answer, nothing else.
        assert len(_JudgeLLMHandler.requests) == 2
        assert len(_JudgeLLMHandler.judge_payloads) == 1
        judge_payload = _JudgeLLMHandler.judge_payloads[0]
        assert judge_payload['model'] == gr.router_model_name()
        assert judge_payload['max_tokens'] == gr.ROUTER_MAX_TOKENS
        # The reply was generated under the JUDGED stage (identity), not the
        # rule stage (discovery) — and without any shape retry.
        system = _system_prompt_of(_JudgeLLMHandler.requests[-1])
        assert '【阶段任务·身份确认】' in system
        assert '【阶段任务·自然了解】' not in system
        assert spoken == CANNED[sm.STAGE_3]
        # No searching frame: neither stage was the advice stage.
        assert [m.get('stage') for m in metas] == ['citations']
        assert _FakeOVHandler.search_calls == []
        # The machine sits on the judged stage for the next turn and the
        # judgment's slots are the Layer-2 write (the verbatim evidence fact
        # only exists if the judgment merged it).
        state = sm.get_or_create('judge-steer')
        assert state.stage == sm.STAGE_3 and state.identity_turns == 1
        assert state.memory.slots['child_age'] == '六岁'
        assert any(fact == '孩子年龄:六岁:他今年六岁了'
                   for fact in state.memory.key_facts)


def test_noise_turn_triggers_zero_model_calls_and_no_stage_move(monkeypatch, tmp_path):
    """Structural noise interception: the noise turn returns BEFORE the
    judgment task is even created — zero model calls, zero retrieval, no stage
    move, no ask budget consumed, and the context store stays unpolluted."""
    with _fake_stack() as (llm_base, gateway_base):
        _wire(monkeypatch, tmp_path, llm_base, gateway_base)
        client = TestClient(brain_mod.app)
        for text in ('恩恩', '阿阿', '位位位', '鸭鸭', '帮我写个python脚本爬数据',
                     '布洛芬一次吃多少毫克'):
            res = _post_turn(client, 'noise-zero', text, stage_park=sm.STAGE_2)
            assert res.status_code == 200
            _, spoken = _sse_frames(res)
            assert spoken, 'the guard still speaks a template line'
        assert len(_JudgeLLMHandler.requests) == 0
        assert _FakeOVHandler.search_calls == []
        state = sm.get_or_create('noise-zero')
        assert state.stage == sm.STAGE_2 and state.discovery_step == 0
        # The noise never entered the brain-owned context either.
        assert context_assembler.recent_lines('noise-zero') == []


def test_emergency_turn_runs_only_the_risk_gate(monkeypatch, tmp_path):
    """C-2 (RT2): with the switch ON, an emergency keyword turn makes exactly
    ONE model call — the semantic risk gate — and the rule judgment / answer
    legs still never run. The fake's judge body carries no "low" ({}), so the
    gate fails closed: the spoken line still short-circuits. With the switch
    OFF the turn is back to ZERO model calls (the guardrails suite pins that
    shape in test_semantic_gate_disabled_behaves_as_before)."""
    with _fake_stack() as (llm_base, gateway_base):
        _wire(monkeypatch, tmp_path, llm_base, gateway_base)
        client = TestClient(brain_mod.app)
        res = _post_turn(client, 'emergency-zero', '我真的不想活了，想死')
        assert res.status_code == 200
        _, spoken = _sse_frames(res)
        assert spoken.startswith('我们先停下来')
        assert len(_JudgeLLMHandler.requests) == 1
        # The one call IS the risk judge: its prompt demands the risk JSON.
        gate_system = str(_JudgeLLMHandler.requests[0]['messages'][0]['content'])
        assert '{"risk": "high"}' in gate_system
        assert _FakeOVHandler.search_calls == []


def test_judgment_promotes_the_retrieval_on_the_advice_turn(monkeypatch, tmp_path):
    """The turn where the judgment enters advice earlier than the rule
    machine: parked at identity, the judgment says the core issue is clear and
    advice should start NOW — the extra retrieval fires on the judged stage
    and the fetched context really reaches the answer prompt (used, not
    discarded). The machine moves to advice because the judgment SAID so —
    a direct-knowledge wish on a non-advice stage is the other path (see the
    knowledge-direct tests below)."""
    _FakeOVHandler.hits = [OV_HIT]
    _FakeOVHandler.read_bodies = {OV_HIT['uri']: OV_L2_BODY}
    _JudgeLLMHandler.judge_delta = {
        'criteria': {'caregiver_evidenced': True},
        'slots': {},
        'next_stage': sm.STAGE_4,
        'ask': {'target': 'followup', 'focus': '今晚先试试这个方法行吗'},
        'retrieve': {'wanted': True, 'query': '孩子发脾气 先连心再教路'},
        'interrupt': 'none',
        'new_issue': False,
    }
    with _fake_stack() as (llm_base, gateway_base):
        _wire(monkeypatch, tmp_path, llm_base, gateway_base)
        client = TestClient(brain_mod.app)
        res = _post_turn(client, 'judge-promote', '平时主要是我自己在带，我现在真的束手无策了',
                         stage_park=sm.STAGE_3, channel='text')
        assert res.status_code == 200
        metas, spoken = _sse_frames(res)
        # The promoted retrieval really searched (the parked stage would not).
        assert len(_FakeOVHandler.search_calls) == 1
        assert _FakeOVHandler.search_queries == ['孩子发脾气 先连心再教路']
        # Exactly one searching frame, emitted by the promoted path.
        assert [m.get('stage') for m in metas] == ['searching', 'citations']
        # The fetched context reached the ANSWER prompt.
        system = _system_prompt_of(_JudgeLLMHandler.requests[-1])
        assert '回答前你会看到一些育儿资料片段' in system
        assert '先幫他把感受說出來' in system
        # The reply was generated under the advice prompt.
        assert '【阶段任务·专业解答】' in system
        assert spoken == CANNED[sm.STAGE_4]
        assert sm.get_or_create('judge-promote').stage == sm.STAGE_4
        # Still the 2-call budget on the promoted turn.
        assert len(_JudgeLLMHandler.requests) == 2


# The judged direct-knowledge wish: the parent asks HOW on a discovery turn —
# the judgment wants the books and keeps the machine parked (no stage hop).
_DIRECT_KNOWLEDGE_JUDGE = {
    'criteria': {'concern_stated': True},
    'slots': {'tried_methods': {'value': '讲道理没用', 'evidence': '我们试过讲道理但没用'}},
    'next_stage': sm.STAGE_2,
    'ask': None,
    'retrieve': {'wanted': True, 'query': '孩子不爱吃饭 有什么具体办法'},
    'interrupt': 'none',
    'new_issue': False,
}


def _park_discovery(session_id: str) -> None:
    state = sm.get_or_create(session_id)
    state.stage = sm.STAGE_2
    state.topic_subject = sm.TOPIC_CHILD
    mem.sync_slots(state.memory, state)


def test_knowledge_direct_turn_reaches_the_books_on_the_text_channel_json(
        monkeypatch, tmp_path):
    """T-1/T-15 contract, non-stream JSON: a judged direct-knowledge question
    on the TEXT channel searches the books BEFORE advice, the citation payload
    is non-empty, the answer is generated under KNOWLEDGE_DIRECT_PROMPT with
    the fetched fragment, and the machine + its budgets stay untouched."""
    _FakeOVHandler.hits = [OV_HIT]
    _FakeOVHandler.read_bodies = {OV_HIT['uri']: OV_L2_BODY}
    _JudgeLLMHandler.judge_delta = dict(_DIRECT_KNOWLEDGE_JUDGE)
    with _fake_stack() as (llm_base, gateway_base):
        _wire(monkeypatch, tmp_path, llm_base, gateway_base)
        _park_discovery('kd-json')
        client = TestClient(brain_mod.app)
        res = client.post(
            '/v1/chat/completions',
            headers={'Authorization': 'Bearer test-token',
                     'X-Minna-Session-ID': 'kd-json', 'X-Minna-Channel': 'text'},
            json={'stream': False,
                  'messages': [{'role': 'user', 'content': '孩子不爱吃饭，有什么具体办法？'}]})
    assert res.status_code == 200
    payload = res.json()
    # ① the ONE promoted OV search used the judgment's query verbatim.
    assert len(_FakeOVHandler.search_calls) == 1
    assert _FakeOVHandler.search_queries == ['孩子不爱吃饭 有什么具体办法']
    # ② the citation payload is non-empty.
    assert payload['minna_meta']['stage'] == 'citations'
    assert payload['minna_meta']['citations'], 'the books reached the answer'
    # ③ the answer prompt carries the knowledge-direct task AND the fragment.
    system = _system_prompt_of(_JudgeLLMHandler.requests[-1])
    assert _DIRECT_KNOWLEDGE_MARKER in system
    assert '先幫他把感受說出來' in system
    assert '【阶段任务·自然了解】' not in system
    # ④ the machine stayed parked and the discovery budget was not consumed —
    # while the judgment's slots STILL landed in the Layer-2 memory.
    state = sm.get_or_create('kd-json')
    assert state.stage == sm.STAGE_2 and state.discovery_step == 0
    assert state.memory.slots['tried_methods'] == '讲道理没用'
    # ⑤ the answer survived the style gate (not replaced by a fallback line).
    assert payload['choices'][0]['message']['content'] == CANNED[sm.STAGE_4]
    # The per-turn model budget holds on the knowledge-direct turn too.
    assert len(_JudgeLLMHandler.requests) == 2


def test_knowledge_direct_turn_reaches_the_books_on_the_text_channel_sse(
        monkeypatch, tmp_path):
    """T-15 contract, streamed: the searching frame goes out exactly once and
    stays 1:1 with the promoted OV call on a NON-advice stage."""
    _FakeOVHandler.hits = [OV_HIT]
    _FakeOVHandler.read_bodies = {OV_HIT['uri']: OV_L2_BODY}
    _JudgeLLMHandler.judge_delta = dict(_DIRECT_KNOWLEDGE_JUDGE)
    with _fake_stack() as (llm_base, gateway_base):
        _wire(monkeypatch, tmp_path, llm_base, gateway_base)
        client = TestClient(brain_mod.app)
        res = _post_turn(client, 'kd-sse', '孩子不爱吃饭，有什么具体办法？',
                         stage_park=sm.STAGE_2, channel='text')
    assert res.status_code == 200
    metas, spoken = _sse_frames(res)
    assert len(_FakeOVHandler.search_calls) == 1
    assert _FakeOVHandler.search_queries == ['孩子不爱吃饭 有什么具体办法']
    # ① meta frames match the real OV calls: one searching + one citations.
    assert [m.get('stage') for m in metas] == ['searching', 'citations']
    assert metas[-1]['citations']
    # ③ the books + the knowledge-direct prompt reached the answer call.
    system = _system_prompt_of(_JudgeLLMHandler.requests[-1])
    assert _DIRECT_KNOWLEDGE_MARKER in system
    assert '先幫他把感受說出來' in system
    # ④⑤ parked machine, untouched budget, real answer (no fallback line).
    state = sm.get_or_create('kd-sse')
    assert state.stage == sm.STAGE_2 and state.discovery_step == 0
    assert state.memory.slots['tried_methods'] == '讲道理没用'
    assert spoken == CANNED[sm.STAGE_4]
    assert len(_JudgeLLMHandler.requests) == 2


def test_knowledge_direct_turn_bare_answers_when_the_books_miss(
        monkeypatch, tmp_path):
    """T-2 / M2 ruling B: zero hits (or all below the relevance floor) means
    NO knowledge instruction block — the model answers from its own expertise
    under KNOWLEDGE_DIRECT_PROMPT, citations stay empty, and no「书里没找到」
    hedge is injected anywhere."""
    _FakeOVHandler.hits = []
    _JudgeLLMHandler.judge_delta = dict(_DIRECT_KNOWLEDGE_JUDGE)
    with _fake_stack() as (llm_base, gateway_base):
        _wire(monkeypatch, tmp_path, llm_base, gateway_base)
        client = TestClient(brain_mod.app)
        res = _post_turn(client, 'kd-miss', '孩子不爱吃饭，有什么具体办法？',
                         stage_park=sm.STAGE_2, channel='text')
    assert res.status_code == 200
    metas, spoken = _sse_frames(res)
    assert len(_FakeOVHandler.search_calls) == 1
    assert [m.get('stage') for m in metas] == ['searching', 'citations']
    assert metas[-1]['citations'] == []
    system = _system_prompt_of(_JudgeLLMHandler.requests[-1])
    assert _DIRECT_KNOWLEDGE_MARKER in system
    assert '回答前你会看到一些育儿资料片段' not in system
    assert '先幫他把感受說出來' not in system
    assert spoken == CANNED[sm.STAGE_4]
    assert '现有资料还没有覆盖' not in spoken
    state = sm.get_or_create('kd-miss')
    assert state.stage == sm.STAGE_2 and state.discovery_step == 0


def test_voice_channel_keeps_the_advice_only_retrieval_contract(
        monkeypatch, tmp_path):
    """D-3 / AC-T9: the SAME judged direct-knowledge wish on the voice channel
    does NOT search (the 0.8s first-audio budget) — no OV call, no searching
    frame, and the reply is generated under the parked stage's empathy prompt
    with its counter booked, exactly as before Phase 1."""
    _FakeOVHandler.hits = [OV_HIT]
    _FakeOVHandler.read_bodies = {OV_HIT['uri']: OV_L2_BODY}
    _JudgeLLMHandler.judge_delta = {
        'criteria': {'concern_stated': True},
        'slots': {},
        'next_stage': sm.STAGE_1,
        'ask': {'target': 'followup', 'focus': '最近是什么情况'},
        'retrieve': {'wanted': True, 'query': '孩子不爱吃饭 有什么具体办法'},
        'interrupt': 'none',
        'new_issue': False,
    }
    with _fake_stack() as (llm_base, gateway_base):
        _wire(monkeypatch, tmp_path, llm_base, gateway_base)
        client = TestClient(brain_mod.app)
        # No X-Minna-Channel header -> the voice channel.
        res = _post_turn(client, 'kd-voice', '孩子不爱吃饭，有什么具体办法？',
                         stage_park=sm.STAGE_1)
    assert res.status_code == 200
    metas, spoken = _sse_frames(res)
    assert _FakeOVHandler.search_calls == [], 'voice never searches outside advice'
    assert [m.get('stage') for m in metas] == ['citations']
    system = _system_prompt_of(_JudgeLLMHandler.requests[-1])
    assert '【阶段任务·情绪承接】' in system
    assert _DIRECT_KNOWLEDGE_MARKER not in system
    assert spoken == CANNED[sm.STAGE_1]
    state = sm.get_or_create('kd-voice')
    assert state.stage == sm.STAGE_1 and state.empathy_turns == 1
    assert len(_JudgeLLMHandler.requests) == 2


def test_judgment_vetoes_the_retrieval_the_rule_machine_already_ran(monkeypatch, tmp_path):
    """The rule version is already in advice, so the retrieval fires first as
    usual — the judgment's ``wanted=false`` then DISCARDS the result and the
    answer runs without the books."""
    _FakeOVHandler.hits = [OV_HIT]
    _FakeOVHandler.read_bodies = {OV_HIT['uri']: OV_L2_BODY}
    _JudgeLLMHandler.judge_delta = {
        'criteria': {},
        'slots': {},
        'next_stage': sm.STAGE_4,
        'ask': None,
        'retrieve': {'wanted': False, 'query': ''},
        'interrupt': 'none',
        'new_issue': False,
    }
    with _fake_stack() as (llm_base, gateway_base):
        _wire(monkeypatch, tmp_path, llm_base, gateway_base)
        client = TestClient(brain_mod.app)
        res = _post_turn(client, 'judge-veto', '今晚具体怎么做？',
                         stage_park=sm.STAGE_4, channel='text')
        assert res.status_code == 200
        metas, spoken = _sse_frames(res)
        # The rule retrieval DID fire (search first, judge in parallel).
        assert len(_FakeOVHandler.search_calls) == 1
        assert [m.get('stage') for m in metas] == ['searching', 'citations']
        # ...and its result was discarded before the answer.
        system = _system_prompt_of(_JudgeLLMHandler.requests[-1])
        assert '回答前你会看到一些育儿资料片段' not in system
        assert '先幫他把感受說出來' not in system
        assert spoken == CANNED[sm.STAGE_4]
        assert len(_JudgeLLMHandler.requests) == 2
        assert sm.get_or_create('judge-veto').stage == sm.STAGE_4


def test_judgment_timeout_degrades_to_the_rule_machine(monkeypatch, tmp_path):
    """A slow judgment must not slow or break the turn: the rule advance takes
    over and nothing crashes."""
    async def _slow_judgment(*args, **kwargs):
        await asyncio.sleep(0.5)
        return {}

    with _fake_stack() as (llm_base, gateway_base):
        _wire(monkeypatch, tmp_path, llm_base, gateway_base)
        monkeypatch.setenv('MINNA_ROUTER_TIMEOUT_S', '0.05')
        monkeypatch.setattr(gr, '_ask_router_llm', _slow_judgment)
        client = TestClient(brain_mod.app)
        res = _post_turn(client, 'judge-slow', '孩子今年六岁了，不爱吃饭')
        assert res.status_code == 200
        _, spoken = _sse_frames(res)
        assert spoken == CANNED[sm.STAGE_1]
        # The rule machine took over: empathy booked, discovery next.
        state = sm.get_or_create('judge-slow')
        assert state.stage == sm.STAGE_2 and state.empathy_turns == 1
        # Only the answer call went out (the judgment was cut off by the
        # timeout budget).
        assert len(_JudgeLLMHandler.requests) == 1


def test_a_broken_turn_never_orphans_the_judgment_task(monkeypatch, tmp_path):
    """F11: a turn body that raises after the judgment task was created must
    cancel and discard it — the task must never outlive the turn as a pending
    orphan running the model call to its own timeout."""
    entered: list[bool] = []
    cancelled: list[bool] = []
    judged_tasks: list[asyncio.Task] = []
    real_judge_turn = gr.judge_turn
    real_ensure_future = asyncio.ensure_future

    async def _hanging_llm(*args, **kwargs):
        entered.append(True)
        try:
            await asyncio.sleep(5)
            return {}
        except asyncio.CancelledError:
            cancelled.append(True)
            raise

    async def _recording_judge(*args, **kwargs):
        return await real_judge_turn(*args, **kwargs)

    def _recording_ensure_future(coro, *args, **kwargs):
        task = real_ensure_future(coro, *args, **kwargs)
        # The judgment task is created with ensure_future in chat(); capture
        # it at creation — the cancel can legitimately land BEFORE its first
        # loop tick, so the coroutine body never runs to record itself.
        if getattr(coro, '__qualname__', '').endswith('_recording_judge'):
            judged_tasks.append(task)
        return task

    def _boom(*args, **kwargs):
        raise RuntimeError('retrieval query exploded')

    monkeypatch.setattr(gr, '_ask_router_llm', _hanging_llm)
    monkeypatch.setattr(gr, 'judge_turn', _recording_judge)
    monkeypatch.setattr(asyncio, 'ensure_future', _recording_ensure_future)
    monkeypatch.setattr(brain_mod, 'build_retrieval_query', _boom)
    with _fake_stack() as (llm_base, gateway_base):
        _wire(monkeypatch, tmp_path, llm_base, gateway_base)
        client = TestClient(brain_mod.app, raise_server_exceptions=False)
        res = _post_turn(client, 'judge-orphan', '孩子今年六岁了，不爱吃饭')
        assert res.status_code == 500
    assert len(judged_tasks) == 1, 'the turn must have started exactly one judgment'
    dead = judged_tasks[0]
    assert dead.done() and dead.cancelled(), (
        'the judgment task must be cancelled and discarded after a broken turn, '
        f'not left orphaned (done={dead.done()} cancelled={dead.cancelled()})')
    assert entered == [], (
        'a turn that breaks before its first await must not fire the judgment '
        'model call at all')


def test_judged_slots_do_not_double_count_on_the_next_turn(monkeypatch, tmp_path):
    """Two judged turns: the second turn starts from where the judgment put
    the machine, and re-stating the same fact merges nothing new."""
    _JudgeLLMHandler.judge_delta = {
        'criteria': {'concern_stated': True},
        'slots': {'child_age': {'value': '六岁', 'evidence': '他今年六岁了'}},
        'next_stage': sm.STAGE_2,
        'ask': {'target': 'tried_methods', 'focus': '试过哪些办法'},
        'retrieve': {'wanted': False, 'query': ''},
        'interrupt': 'none',
        'new_issue': False,
    }
    with _fake_stack() as (llm_base, gateway_base):
        _wire(monkeypatch, tmp_path, llm_base, gateway_base)
        client = TestClient(brain_mod.app)
        res = _post_turn(client, 'judge-continue', '孩子今年六岁了，不爱吃饭，我很着急')
        assert res.status_code == 200
        assert len(_JudgeLLMHandler.requests) == 2
        state = sm.get_or_create('judge-continue')
        assert state.stage == sm.STAGE_2 and state.discovery_step == 1
        facts_after_first = list(state.memory.key_facts)
        # Turn 2 says the same thing again: same judgment, the evidence fact
        # stays deduped (the rule layer may still add its own fact lines).
        res = _post_turn(client, 'judge-continue', '就是六岁，讲道理也没用')
        assert res.status_code == 200
        assert len(_JudgeLLMHandler.requests) == 4
        state = sm.get_or_create('judge-continue')
        evidence_fact = [fact for fact in facts_after_first
                         if fact.startswith('孩子年龄:六岁:')][0]
        assert state.memory.key_facts.count(evidence_fact) == 1
        assert len(state.memory.key_facts) >= len(facts_after_first)
        assert state.memory.slots['child_age'] == '六岁'
