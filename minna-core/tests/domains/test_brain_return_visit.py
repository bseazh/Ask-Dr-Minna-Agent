"""OV-P2 (plan.md 设计 3 + 设计 4): memory-write fix + cross-session return visit.

Coverage map (task card 2.1-2.5):
- 设计 4.1 deterministic facts reverse-parser: strict label whitelist, the
  identity/issue split, enum + placeholder refusal, last-line-wins, no
  invention (``facts_parser.parse_longterm_facts``);
- 设计 3.2 the core issue stays a LITERAL parent fragment (≤24 chars, polite
  openings stripped) across snapshot -> durable facts -> restore;
- 设计 4.2 cold start: identity slots restored immediately (never re-asked),
  the OLD issue only STASHED with ``return_visit_status="pending"`` (T-6);
- 设计 4.3 the two-turn closure: pending turn asks THE ONE confirm question
  with zero OV calls (不检索 pinned), a confirming short answer (「还行吧」,
  which the noise gate would kill — mine B.3) reaches the judge, the judge's
  one-turn advice unlock fires the books and merges the stash (T-4 / M5),
  and a brand-new issue discards the stash while keeping the identity slots
  (T-5);
- the reference metrics: an enum 「核心困扰」 line is a backfill_unsupported
  violation, the parent-word fragment is not, and the working-memory
  reference falls back to the durable core issue when the slot carries the
  internal enum.

The brain-level tests reuse the fake DashScope / fake OpenViking stack from
the guideline-router suite — local HTTPServers, no real service.
"""
from __future__ import annotations

import sys
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi.testclient import TestClient

THIS_MINNA_CORE = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(THIS_MINNA_CORE))

from evals import metrics  # noqa: E402  (path set above)

from minna.brain import app as brain_mod
from minna.brain import facts_parser
from minna.brain import guards as input_guards
from minna.brain import guideline_router as gr
from minna.brain import longterm_memory
from minna.brain import state_machine as sm
from minna.brain.prompts import (
    LONGTERM_MEMORY_RULES,
    LONGTERM_MEMORY_RETURN_RULES,
    RETURN_VISIT_CONFIRM_PROMPT,
)

from tests.domains.test_brain_guideline_router import (  # noqa: E402
    CANNED,
    OV_HIT,
    OV_L2_BODY,
    _FakeOVHandler,
    _fake_stack,
    _JudgeLLMHandler,
    _post_turn,
    _sse_frames,
    _system_prompt_of,
    _wire,
)

# The committed facts document a returning parent's profile carries (the
# extraction prose plus the fixed-format backfill lines).
FACTS_DOC = (
    "这位家长之前来聊过孩子的事，聊到睡觉。\n"
    "- 孩子年龄：5岁\n"
    "- 主要带养人：妈妈\n"
    "- 【补充】核心困扰：孩子到了睡觉时间不肯自己睡\n"
    "试过的方法：讲故事哄睡\n"
    "准备程度：束手无策\n"
)
PRIOR_ISSUE = "孩子到了睡觉时间不肯自己睡"


@pytest.fixture(autouse=True)
def _fresh_return_state():
    sm.reset_all()
    _JudgeLLMHandler.reset()
    _FakeOVHandler.reset()
    yield
    sm.reset_all()
    _JudgeLLMHandler.reset()
    _FakeOVHandler.reset()


def _stub_longterm(monkeypatch, doc: str = FACTS_DOC) -> None:
    """Long-term memory ON with a fixed facts document and no episodic hits."""
    async def _facts(session_id: str) -> dict:
        return {"exists": bool(doc), "content": doc,
                "mod_time": "2026-12-10T21:30:00+08:00", "length": len(doc)}

    async def _recall(query: str, session_id: str, limit: int = 3) -> dict:
        return {"memories": [], "elapsed_ms": 0}

    monkeypatch.setattr(longterm_memory, "enabled", lambda: True)
    monkeypatch.setattr(longterm_memory, "session_facts", _facts)
    monkeypatch.setattr(longterm_memory, "recall_episodic", _recall)


def _judge_prompt_user_content(index: int = -1) -> str:
    payload = _JudgeLLMHandler.judge_payloads[index]
    return str(payload["messages"][1]["content"])


# ---------------------------------------------------------------------------
# 设计 4.1 — the deterministic facts reverse-parser
# ---------------------------------------------------------------------------

def test_facts_parser_splits_identity_from_old_issue():
    parsed = facts_parser.parse_longterm_facts(FACTS_DOC)
    # Identity slots go live immediately — a returning parent is never
    # re-asked them (T-6).
    assert parsed.identity_slots == {"child_age": "5岁", "caregiver_role": "妈妈"}
    # The old issue stays separated, with the routing subject DERIVED from the
    # parent's words (the internal enum semantics stay untouched).
    assert parsed.issue_slots["core_issue"] == PRIOR_ISSUE
    assert parsed.issue_slots["topic_subject"] == sm.TOPIC_CHILD
    assert parsed.issue_slots["tried_methods"] == "讲故事哄睡"
    assert parsed.issue_slots["parent_readiness"] == "束手无策"


def test_facts_parser_never_invents_or_leaks_values():
    doc = (
        "# 家庭档案\n"
        "* **话题对象**：family_relation\n"      # markdown + an internal enum
        "【补充】核心困扰：child\n"               # a leaked enum value
        "孩子年龄：未知\n"                          # placeholder
        "家庭情况：无\n"                            # placeholder
        "对方状态：(对方还没说到)\n"                # placeholder prose
        "这位家长上次聊了很多，语气比上次轻松一些。\n"  # prose line, no label
        "试过的方法：讲道理、奖励贴纸\n"
        "核心困扰：孩子写作业拖拉，怎么催都不动\n"
        "孩子年龄：6岁\n"                           # last line wins
        "核心困扰：拒绝上学\n"                      # last line wins
    )
    parsed = facts_parser.parse_longterm_facts(doc)
    assert parsed.identity_slots == {"child_age": "6岁"}
    assert parsed.issue_slots == {
        "core_issue": "拒绝上学",
        "tried_methods": "讲道理、奖励贴纸",
        "topic_subject": sm.TOPIC_CHILD,
    }
    # No enum, no placeholder, no prose ever lands in a slot VALUE (the
    # derived topic_subject is routing state and legitimately an enum).
    values = list(parsed.identity_slots.values()) + [
        value for key, value in parsed.issue_slots.items() if key != "topic_subject"]
    blob = "|".join(values)
    for banned in ("child", "family_relation", "未知", "无", "还没说到"):
        assert banned not in blob
    # A value longer than the slot budget is cut, never fabricated.
    long_doc = "核心困扰：" + "拖" * 60
    parsed_long = facts_parser.parse_longterm_facts(long_doc)
    assert parsed_long.issue_slots["core_issue"] == "拖" * facts_parser.VALUE_MAX_CHARS
    assert facts_parser.parse_longterm_facts("").identity_slots == {}
    assert facts_parser.parse_longterm_facts("").issue_slots == {}


# ---------------------------------------------------------------------------
# 设计 3.2 — the core issue stays the parent's own literal fragment
# ---------------------------------------------------------------------------

def test_core_issue_fragment_is_a_literal_parent_substring():
    from minna.brain.state_machine import _extract_core_issue_fragment as extract
    # The worry lands in the LAST clause of the turn.
    turn = "我们家孩子今年5岁，平时都是奶奶在带，最近两周到了睡觉时间就是不肯自己睡。"
    fragment = extract(turn)
    assert fragment == "最近两周到了睡觉时间就是不肯自己睡"
    assert fragment in turn
    # Polite/opening fillers are stripped from the head only, spoken content
    # never cut.
    assert extract("我们试了两天还是拖") == "试了两天还是拖"
    assert extract("你好，孩子最近不肯上学") == "孩子最近不肯上学"
    # The cap is 24 chars and the value is never the internal enum.
    capped = extract("孩子" + "磨磨蹭蹭不肯写作业，" * 5)
    assert len(capped) <= 24 and capped
    assert extract("嗯") == ""
    assert extract("哈哈哈") == ""


def test_core_issue_roundtrips_through_snapshot_and_restore():
    state = sm.get_or_create("snapshot-roundtrip")
    sm.record_user_turn(state, "孩子今年六岁了，讲道理完全没用，快愁死了")
    assert state.core_issue == "讲道理完全没用，快愁死了"
    payload = sm.snapshot_memory(state)
    assert payload["facts"]["core_issue"] == state.core_issue
    # A fresh state restores it (fill-empty-only).
    fresh = sm.SessionDialogueState(session_id="snapshot-roundtrip-b")
    assert sm.restore_memory(fresh, payload) is True
    assert fresh.core_issue == state.core_issue
    # A live session keeps its OWN line — the durable copy never overwrites.
    other = sm.SessionDialogueState(session_id="snapshot-roundtrip-c")
    other.core_issue = "不肯上学"
    sm.restore_memory(other, payload)
    assert other.core_issue == "不肯上学"


def test_apply_prior_issue_snapshot_merges_fill_empty_only():
    state = sm.get_or_create("stash-merge")
    state.prior_issue_snapshot = {
        "core_issue": PRIOR_ISSUE,
        "topic_subject": sm.TOPIC_CHILD,
        "tried_methods": "讲故事哄睡",
        "parent_readiness": "束手无策",
    }
    state.core_issue = "已经有的新困扰"        # filled slots stay
    state.topic_subject = "bogus_enum"        # live value stays either way
    applied = sm.apply_prior_issue_snapshot(state)
    assert applied == 2
    assert state.core_issue == "已经有的新困扰"
    assert state.tried_methods == "讲故事哄睡"
    assert state.parent_readiness == "束手无策"
    # An unknown routing enum is refused, never merged.
    state2 = sm.get_or_create("stash-merge-bad")
    state2.prior_issue_snapshot = {"topic_subject": "school_refusal"}
    assert sm.apply_prior_issue_snapshot(state2) == 0
    assert state2.topic_subject == ""
    # An empty stash is a no-op.
    assert sm.apply_prior_issue_snapshot(sm.get_or_create("stash-merge-empty")) == 0


# ---------------------------------------------------------------------------
# 设计 4.2 — the cold start backfill + stash
# ---------------------------------------------------------------------------

def test_cold_start_restores_identity_and_stashes_the_old_issue(monkeypatch, tmp_path):
    """Router OFF: the pure cold-start mechanics — identity slots live, the
    old issue stashed (never applied), the pending status set."""
    with _fake_stack() as (llm_base, gateway_base):
        _wire(monkeypatch, tmp_path, llm_base, gateway_base, router='')
        _stub_longterm(monkeypatch)
        client = TestClient(brain_mod.app)
        res = _post_turn(client, 'return-cold', '嗨，我又来了', channel='text')
        assert res.status_code == 200
        state = sm.get_or_create('return-cold')
        # Identity slots live: never re-asked (T-6).
        assert state.child_age == '5岁'
        assert state.caregiver_role == '妈妈'
        # The old issue is STASHED, not applied (T-5 precondition).
        assert state.core_issue == ''
        assert state.prior_issue_snapshot.get('core_issue') == PRIOR_ISSUE
        assert state.return_visit_status == sm.RETURN_VISIT_PENDING
        # The reply prompt shows the restored identity, never the old issue.
        system = _system_prompt_of(_JudgeLLMHandler.requests[-1])
        assert '孩子年龄:5岁' in system
        assert f'核心困扰:{PRIOR_ISSUE}' not in system
        # Pending turn: the long-term rules already allow raising the old
        # topic (the rules swap), while the standing rules stay out.
        assert '本轮可以自然提起上次聊过的事' in system
        assert '不主动提起上次的话题' not in system


# ---------------------------------------------------------------------------
# 设计 4.3 — the two-turn return-visit closure
# ---------------------------------------------------------------------------

def test_pending_turn_asks_the_confirm_question_and_never_retrieves(monkeypatch, tmp_path):
    """T-3: the pending turn answers with the ONE confirm question — zero OV
    calls even when the judgment wished for the books (Design 4.3 不检索)."""
    _JudgeLLMHandler.judge_delta = {
        'criteria': {}, 'slots': {},
        'next_stage': sm.STAGE_1,
        'retrieve': {'wanted': True, 'query': '孩子不肯自己睡 怎么办'},
        'interrupt': 'none',
        'new_issue': False,
    }
    with _fake_stack() as (llm_base, gateway_base):
        _wire(monkeypatch, tmp_path, llm_base, gateway_base)
        _stub_longterm(monkeypatch)
        client = TestClient(brain_mod.app)
        res = _post_turn(client, 'return-t3', '嗨，我又来了', channel='text')
        assert res.status_code == 200
        metas, spoken = _sse_frames(res)
        assert len(_JudgeLLMHandler.requests) == 2, 'judgment + answer, nothing else'
        # 不检索: no searching frame, no OV call, empty citations.
        assert [m.get('stage') for m in metas] == ['citations']
        assert metas[0]['citations'] == []
        assert _FakeOVHandler.search_calls == []
        # The judge SAW the return-visit context.
        judge_content = _judge_prompt_user_content()
        assert 'return_visit_status:pending' in judge_content
        assert PRIOR_ISSUE in judge_content
        # The reply prompt carries the confirm task with the parent's own
        # fragment, not the parked stage's prompt.
        system = _system_prompt_of(_JudgeLLMHandler.requests[-1])
        assert '【本轮任务·回访确认】' in system
        assert PRIOR_ISSUE in system
        assert '【阶段任务·情绪承接】' not in system
        # The machine moved to the judged stage but the stash stays stashed
        # until the parent confirms.
        state = sm.get_or_create('return-t3')
        assert state.stage == sm.STAGE_1
        assert state.return_visit_status == sm.RETURN_VISIT_AWAITING_CONFIRM
        assert state.core_issue == ''
        assert state.prior_issue_snapshot.get('core_issue') == PRIOR_ISSUE


def test_confirming_answer_unlocks_advice_and_merges_the_old_issue(monkeypatch, tmp_path):
    """T-4 / M5: a bare 「还行吧」 (noise-gate bait) reaches the judge, the
    one-turn advice unlock fires the books, and the stashed slots merge."""
    _FakeOVHandler.hits = [OV_HIT]
    _FakeOVHandler.read_bodies = {OV_HIT['uri']: OV_L2_BODY}
    session = 'return-t4'
    with _fake_stack() as (llm_base, gateway_base):
        _wire(monkeypatch, tmp_path, llm_base, gateway_base)
        _stub_longterm(monkeypatch)
        client = TestClient(brain_mod.app)
        # Turn 1: pending -> awaiting_confirm (reuse the T-3 shape).
        _JudgeLLMHandler.judge_delta = {
            'criteria': {}, 'slots': {}, 'next_stage': sm.STAGE_1,
            'retrieve': {'wanted': False, 'query': ''},
            'interrupt': 'none', 'new_issue': False,
        }
        _post_turn(client, session, '嗨，我又来了', channel='text')
        assert sm.get_or_create(session).return_visit_status == sm.RETURN_VISIT_AWAITING_CONFIRM
        # Turn 2: the confirming answer is NOT killed by the noise gate.
        _JudgeLLMHandler.judge_delta = {
            'criteria': {}, 'slots': {},
            'next_stage': sm.STAGE_4,
            'retrieve': {'wanted': True, 'query': '孩子到了睡觉时间不肯自己睡 家长束手无策'},
            'interrupt': 'none', 'new_issue': False,
        }
        res = _post_turn(client, session, '还行吧', channel='text')
        assert res.status_code == 200
        metas, spoken = _sse_frames(res)
        assert len(_JudgeLLMHandler.judge_payloads) == 2, 'the confirm answer reached the judge'
        assert len(_JudgeLLMHandler.requests) == 4, 'still 2 model calls per turn'
        assert spoken == CANNED[sm.STAGE_4], 'answered under the advice prompt'
        # The books opened on the judged advice stage.
        assert [m.get('stage') for m in metas] == ['searching', 'citations']
        assert len(_FakeOVHandler.search_calls) == 1
        assert PRIOR_ISSUE in _FakeOVHandler.search_queries[0]
        system = _system_prompt_of(_JudgeLLMHandler.requests[-1])
        assert '【阶段任务·专业解答】' in system
        assert '【本轮任务·回访确认】' not in system
        # The fetched context really reached the answer prompt.
        assert '先幫他把感受說出來' in system
        # The stashed old-issue slots merged into the live state.
        state = sm.get_or_create(session)
        assert state.return_visit_status == sm.RETURN_VISIT_CONFIRMED_OLD
        assert state.core_issue == PRIOR_ISSUE
        assert state.tried_methods == '讲故事哄睡'
        assert state.parent_readiness == '束手无策'
        assert state.topic_subject == sm.TOPIC_CHILD
        assert state.prior_issue_snapshot.get('core_issue') == PRIOR_ISSUE


def test_confirm_short_answers_all_reach_the_judge(monkeypatch, tmp_path):
    """The whitelist branch (mine B.3): 好的 / OK / 係呀 / 嗯 pass the noise
    gate on the awaiting_confirm turn — each costs the 2-call budget, so the
    judgment (not a clarify template) answers them."""
    _FakeOVHandler.hits = [OV_HIT]
    _FakeOVHandler.read_bodies = {OV_HIT['uri']: OV_L2_BODY}
    with _fake_stack() as (llm_base, gateway_base):
        _wire(monkeypatch, tmp_path, llm_base, gateway_base)
        _stub_longterm(monkeypatch)
        client = TestClient(brain_mod.app)
        for index, answer in enumerate(('好的', 'OK', '係呀', '嗯')):
            session = f'return-confirm-{index}'
            _JudgeLLMHandler.judge_delta = {
                'criteria': {}, 'slots': {}, 'next_stage': sm.STAGE_1,
                'retrieve': {'wanted': False, 'query': ''},
                'interrupt': 'none', 'new_issue': False,
            }
            _post_turn(client, session, '嗨，我又来了', channel='text')
            _JudgeLLMHandler.judge_delta = {
                'criteria': {}, 'slots': {}, 'next_stage': sm.STAGE_4,
                'retrieve': {'wanted': True, 'query': PRIOR_ISSUE},
                'interrupt': 'none', 'new_issue': False,
            }
            res = _post_turn(client, session, answer, channel='text')
            assert res.status_code == 200
            _, spoken = _sse_frames(res)
            assert spoken == CANNED[sm.STAGE_4], answer
            state = sm.get_or_create(session)
            assert state.return_visit_status == sm.RETURN_VISIT_CONFIRMED_OLD, answer


def test_new_issue_discards_the_stash_but_keeps_identity(monkeypatch, tmp_path):
    """T-5: a returning parent with a DIFFERENT matter — the old issue never
    pollutes the new one; identity slots stay so nothing is re-asked."""
    _JudgeLLMHandler.judge_delta = {
        'criteria': {}, 'slots': {},
        'next_stage': sm.STAGE_1,
        'retrieve': {'wanted': False, 'query': ''},
        'interrupt': 'none',
        'new_issue': True,
    }
    with _fake_stack() as (llm_base, gateway_base):
        _wire(monkeypatch, tmp_path, llm_base, gateway_base)
        _stub_longterm(monkeypatch)
        client = TestClient(brain_mod.app)
        new_turn = '其实我今天想聊的是我自己，最近工作压力特别大，晚上都睡不着'
        res = _post_turn(client, 'return-new', new_turn, channel='text')
        assert res.status_code == 200
        metas, spoken = _sse_frames(res)
        assert len(_JudgeLLMHandler.requests) == 2
        assert _FakeOVHandler.search_calls == []
        system = _system_prompt_of(_JudgeLLMHandler.requests[-1])
        assert '【本轮任务·回访确认】' not in system
        assert '【阶段任务·情绪承接】' in system
        # The stash is gone; the live core issue is THIS turn's own fragment.
        state = sm.get_or_create('return-new')
        assert state.return_visit_status == sm.RETURN_VISIT_NEW_ISSUE
        assert state.prior_issue_snapshot == {}
        assert state.core_issue and state.core_issue in new_turn
        assert state.core_issue != PRIOR_ISSUE
        # Identity slots survived (never re-asked), now under the new subject.
        assert state.child_age == '5岁'
        assert state.caregiver_role == '妈妈'
        assert state.topic_subject == sm.TOPIC_SELF_EMOTION
        assert f'核心困扰:{PRIOR_ISSUE}' not in system
        assert f'核心困扰:{state.core_issue}' in system


# ---------------------------------------------------------------------------
# reference metrics — an enum 「核心困扰」 line is a violation, words are not
# ---------------------------------------------------------------------------

def test_enum_core_issue_line_is_a_backfill_unsupported_violation():
    parent_lines = ["孩子5岁，最近两周到了睡觉时间就是不肯自己睡。"]
    bad = metrics.hallucination_rate("【补充】核心困扰：child", parent_lines, [])
    assert bad["violations"] == 1
    assert bad["details"] == [{"kind": "backfill_unsupported", "value": "child"}]
    good = metrics.hallucination_rate(
        "【补充】核心困扰：到了睡觉时间就是不肯自己睡", parent_lines, [])
    assert good["violations"] == 0 and good["checked"] == 1


def test_working_memory_reference_falls_back_to_the_core_issue():
    facts = {"facts": {"slots": {"topic_subject": "child"},
                       "core_issue": "孩子到了睡觉时间不肯自己睡"}}
    result = metrics.working_memory_coverage(
        facts, {"topic_subject": "不肯自己睡"})
    assert result["matched"] == 1, 'the durable parent-word fragment is judged'
    row = result["per_slot"][0]
    assert row["recorded"] == "孩子到了睡觉时间不肯自己睡"
    # Without the durable fragment the enum still counts as a miss.
    bare = metrics.working_memory_coverage(
        {"facts": {"slots": {"topic_subject": "child"}}}, {"topic_subject": "不肯自己睡"})
    assert bare["matched"] == 0
    # A human topic value keeps the loose comparison.
    human = metrics.working_memory_coverage(
        {"facts": {"slots": {"topic_subject": "不肯自己睡"}}}, {"topic_subject": "不肯自己睡"})
    assert human["matched"] == 1


def test_confirm_prompt_template_carries_the_prior_issue_and_the_rules():
    rendered = RETURN_VISIT_CONFIRM_PROMPT.format(prior_issue=PRIOR_ISSUE)
    assert PRIOR_ISSUE in rendered
    assert '不检索' in rendered
    # The two long-term rule variants differ exactly in the raise-the-topic
    # clause (mine B.5).
    assert '本轮可以自然提起上次聊过的事' in LONGTERM_MEMORY_RETURN_RULES
    assert '不主动提起上次的话题' in LONGTERM_MEMORY_RULES
    assert LONGTERM_MEMORY_RETURN_RULES not in LONGTERM_MEMORY_RULES
