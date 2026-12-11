"""Wave 16 + Phase 3 BE: three-layer session memory (``minna.brain.memory``),
the Layer-3 retrieval anchor (``knowledge.build_retrieval_query``) and the
per-turn merged judgment's slot write (``guideline_router.merge_slots``).

Coverage map:
1. ``WorkingMemory`` data-structure contract: fact dedupe/cap, slot mirror,
   conservative LLM merge (``has_real_concern`` only flips to True, values are
   length-capped, unknown fields ignored), snapshot isolation;
2. ``extract_rule_facts`` / ``observe_user_turn``: high-confidence atomic
   facts + the real-concern flag, zero latency, no raw transcript storage;
3. ``anchor_text`` / ``knowledge.memory_anchor_text``: main line first, facts
   next, hard length cap, empty when nothing is known;
4. ``build_retrieval_query(messages, memory=...)``: the anchor LEADS the query
   (a bare follow-up never searches on its own words again), the no-memory
   legacy fusion is untouched;
5. one integration test over the live brain app: the merged judgment runs on
   the turn (parallel with the answer path), its slots + verbatim evidence
   land in the working memory, and a broken judgment endpoint degrades to the
   rule machine without breaking the answer;
6. ``guideline_router.merge_slots`` units: value + evidence write, kill
   switch, length caps.

Redlines pinned here: the memory module logs nothing (no utterance text ever
leaves the process), ``MINNA_MEMORY_UPDATE=0`` is a real kill switch for the
slot merge, and the retired post-answer background extraction stays gone
(no ``schedule_working_memory_update`` anywhere).
"""
from __future__ import annotations

import json
import os
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from minna.brain import app as brain_mod
from minna.brain import guideline_router as gr
from minna.brain import memory as mem
from minna.brain import state_machine as sm
from minna.brain.knowledge import build_retrieval_query, memory_anchor_text


# ---------------------------------------------------------------------------
# 1. WorkingMemory data structure
# ---------------------------------------------------------------------------


def test_working_memory_fact_cap_and_dedupe():
    m = mem.WorkingMemory()
    assert m.add_fact("") is False
    assert m.add_fact("孩子年龄:六岁") is True
    # Duplicate facts are ignored, and one fact never exceeds the char cap.
    assert m.add_fact("孩子年龄:六岁") is False
    long_fact = "很" * 200
    assert m.add_fact(long_fact) is True
    assert all(len(f) <= mem.FACT_MAX_CHARS for f in m.key_facts)
    # The oldest fact is dropped once the cap is reached (newest picture wins).
    for i in range(mem.KEY_FACTS_MAX + 2):
        m.add_fact(f"事实{i}")
    assert len(m.key_facts) <= mem.KEY_FACTS_MAX
    assert m.key_facts[-1] == f"事实{mem.KEY_FACTS_MAX + 1}"


def test_working_memory_missing_slots_order():
    m = mem.WorkingMemory()
    m.slots = {mem.SLOT_CHILD_AGE: "六岁"}
    missing = m.missing_slots()
    assert mem.SLOT_CHILD_AGE not in missing
    # Canonical tracking order is preserved.
    expected = [k for k in mem.SLOT_KEYS if k != mem.SLOT_CHILD_AGE]
    assert missing == expected


def test_merge_llm_is_conservative():
    m = mem.WorkingMemory()
    m.has_real_concern = True
    m.core_topic = "孩子的事"
    payload = {
        "core_topic": "x" * 500,                       # length-capped
        "key_facts": ["只肯吃炸鸡", 42, "   ", "只肯吃炸鸡"],  # junk ignored
        "running_summary": "y" * 500,                  # length-capped
        "has_real_concern": False,                     # can NEVER flip back
        "slots": {"child_age": "六岁", "made_up_slot": "nope", "caregiver_role": 7},
        "unknown_field": "ignored",
    }
    assert m.merge_llm(payload) is True
    assert len(m.core_topic) <= mem.CORE_TOPIC_MAX_CHARS
    assert len(m.running_summary) <= mem.SUMMARY_MAX_CHARS
    assert m.has_real_concern is True
    assert m.key_facts.count("只肯吃炸鸡") == 1
    assert "made_up_slot" not in m.slots
    assert m.slots["child_age"] == "六岁"
    assert "caregiver_role" not in m.slots  # non-string values are ignored
    # Non-dict payloads merge nothing.
    assert m.merge_llm(["nope"]) is False
    assert m.merge_llm(None) is False


def test_snapshot_is_a_copy():
    m = mem.WorkingMemory(core_topic="孩子的事", key_facts=["只肯吃炸鸡"])
    snap = m.snapshot()
    snap["key_facts"].append("mutated")
    snap["core_topic"] = "mutated"
    assert m.key_facts == ["只肯吃炸鸡"]
    assert m.core_topic == "孩子的事"


def test_prompt_lines_and_to_prompt_lines_empty():
    assert mem.to_prompt_lines(None) == []
    m = mem.WorkingMemory(core_topic="孩子的事",
                          key_facts=["孩子年龄:六岁", "只肯吃炸鸡"],
                          running_summary="孩子挑食，家长束手无策")
    lines = mem.to_prompt_lines(m)
    assert lines[0] == "核心主线:孩子的事"
    assert "关键事实:孩子年龄:六岁；只肯吃炸鸡" == lines[1]
    assert lines[2] == "最近小结:孩子挑食，家长束手无策"


# ---------------------------------------------------------------------------
# 2. rule extraction + concern flag
# ---------------------------------------------------------------------------


def test_extract_rule_facts_atomic_and_capped():
    facts = mem.extract_rule_facts("孩子六岁了，只肯吃肯德基炸鸡薯条，讲道理完全没用，我现在束手无策")
    joined = " | ".join(facts)
    assert "孩子年龄:六岁" in joined
    assert "饮食:" in joined and "炸鸡" in joined
    assert "试过:" in joined and "讲道理" in joined
    assert "家长状态:觉得束手无策" in joined
    # Atomic fragments, never the raw sentence.
    for fact in facts:
        assert len(fact) <= mem.FACT_MAX_CHARS
        assert "束手无策，" not in fact
    # Nothing certain -> nothing stored.
    assert mem.extract_rule_facts("嗯") == []
    assert mem.extract_rule_facts("") == []


def test_observe_user_turn_sets_the_concern_flag():
    m = mem.WorkingMemory()
    assert mem.observe_user_turn(m, "今天天气不错") is False
    assert m.key_facts == []
    # A distress cue raises the flag, and bare "累" chit-chat does NOT.
    assert mem.observe_user_turn(m, "最近带孩子有点烦") is True
    assert m.has_real_concern is True
    fresh = mem.WorkingMemory()
    assert mem.observe_user_turn(fresh, "今天好累") is False
    # None memory and empty text are safe no-ops.
    assert mem.observe_user_turn(None, "孩子发脾气") is False
    assert mem.observe_user_turn(m, "  ") is True


def test_concern_signal_never_presumes_a_subject():
    # Light-chat openers must NOT promote the lane.
    for text in ("你好", "在吗", "今天好累", "哈哈哈", "吃过了"):
        m = mem.WorkingMemory()
        assert mem.observe_user_turn(m, text) is False, text
    # Real worries do.
    for text in ("最近有点烦", "孩子不上学怎么办", "和老公吵架了", "晚上失眠睡不着"):
        m = mem.WorkingMemory()
        assert mem.observe_user_turn(m, text) is True, text


# ---------------------------------------------------------------------------
# 3. anchors
# ---------------------------------------------------------------------------


def test_memory_anchor_text_main_line_first():
    m = mem.WorkingMemory(core_topic="孩子厌食，只肯吃炸鸡",
                          key_facts=["孩子年龄:六岁", "讲道理没用", "束手无策",
                                     "追着喂", "爱看动画片"])
    anchor = m.anchor_text()
    assert anchor.startswith("孩子厌食，只肯吃炸鸡")
    assert "孩子年龄:六岁" in anchor
    # Hard cap: at most 120 chars even with a packed memory.
    assert len(anchor) <= 120
    # Empty memory -> empty anchor.
    assert mem.WorkingMemory().anchor_text() == ""
    assert m.anchor_text(max_chars=10) == anchor[:10]


def test_knowledge_anchor_read_via_getattr():
    # A plain object (no import of the state machine) works too.
    class _Like:
        core_topic = "孩子的事"
        key_facts = ["孩子年龄:六岁"]
    assert memory_anchor_text(_Like()) == "孩子的事 孩子年龄:六岁"
    assert memory_anchor_text(None) == ""
    assert memory_anchor_text(object()) == ""


# ---------------------------------------------------------------------------
# 4. retrieval anchoring
# ---------------------------------------------------------------------------


def test_build_retrieval_query_leads_with_the_anchor():
    memory = mem.WorkingMemory(core_topic="孩子厌食，只肯吃炸鸡",
                               key_facts=["孩子年龄:六岁", "讲道理没用"])
    messages = [
        {"role": "user", "content": "孩子厌食，只肯吃炸鸡怎么办"},
        {"role": "assistant", "content": "先别急。"},
        # A bare follow-up: the old code searched the library on these words.
        {"role": "user", "content": "讲道理，束手无策，我"},
    ]
    query, rewritten = build_retrieval_query(messages, memory=memory)
    assert rewritten is True
    # The session main line LEADS; the follow-up trails it, never stands alone.
    assert query.startswith("孩子厌食，只肯吃炸鸡")
    assert "束手无策" in query
    assert len(query) <= 200


def test_build_retrieval_query_caps_a_long_followup():
    memory = mem.WorkingMemory(core_topic="主线" * 30)
    messages = [{"role": "user", "content": "追" * 400}]
    query, rewritten = build_retrieval_query(messages, memory=memory)
    assert rewritten is True
    assert query.startswith("主线")
    assert len(query) <= 200


def test_build_retrieval_query_without_memory_keeps_legacy_shape():
    messages = [
        {"role": "user", "content": "孩子不爱吃饭怎么办"},
        {"role": "assistant", "content": "先连心，再教路。"},
        {"role": "user", "content": "那他还是不听"},
    ]
    query, rewritten = build_retrieval_query(messages, memory=None)
    # The short-anaphora fusion still applies verbatim.
    assert rewritten is True
    assert "孩子不爱吃饭怎么办" in query and "那他还是不听" in query
    # No anchor -> nothing changes for a plain single turn.
    q2, r2 = build_retrieval_query([{"role": "user", "content": "孩子发烧怎么办"}], memory=None)
    assert (q2, r2) == ("孩子发烧怎么办", False)
    # Empty turns + an anchor still return the anchor.
    q3, r3 = build_retrieval_query([], memory=mem.WorkingMemory(core_topic="孩子的事"))
    assert (q3, r3) == ("孩子的事", True)
    assert build_retrieval_query([], memory=None) == ("", False)


# ---------------------------------------------------------------------------
# 5. state-machine integration: sync + promotion
# ---------------------------------------------------------------------------


def test_record_user_turn_feeds_the_working_memory():
    state = sm.get_or_create("memory-record")
    sm.record_user_turn(state, "孩子六岁了，只肯吃肯德基炸鸡薯条")
    assert state.memory.core_topic == "孩子的事"
    assert any(f.startswith("孩子年龄:六岁") for f in state.memory.key_facts)
    assert state.memory.has_real_concern is True
    assert state.memory.slots[mem.SLOT_CHILD_AGE] == "六岁"
    # The Layer-3 anchor is non-empty from the very first rule pass.
    assert memory_anchor_text(state.memory).startswith("孩子的事")


def test_light_chat_opener_promotes_only_on_a_real_concern():
    state = sm.get_or_create("memory-promote")
    sm.record_user_turn(state, "你好呀，今天天气不错")
    assert state.stage == sm.STAGE_0
    assert state.core_issue == ""
    # A stated concern switches the lane inside the very same turn.
    sm.record_user_turn(state, "最近有点烦，睡不好")
    assert state.stage == sm.STAGE_1
    assert state.memory.has_real_concern is True
    # The empathy turn budget is only consumed by advance().
    assert state.empathy_turns == 0


def test_advance_never_consumes_the_opening_lane():
    state = sm.get_or_create("memory-advance")
    sm.record_user_turn(state, "哈喽")
    assert sm.advance(state) == sm.STAGE_0
    assert state.empathy_turns == 0 and state.discovery_step == 0


def test_memory_update_kill_switch_gates_the_slot_merge():
    """``MINNA_MEMORY_UPDATE`` now gates ONLY the judgment's slot merge (the
    retired background extraction is gone — no scheduler, no task set)."""
    assert hasattr(mem, "memory_update_enabled") is True
    assert not hasattr(mem, "schedule_working_memory_update")
    assert not hasattr(mem, "_BACKGROUND_TASKS")
    enabled = os.environ.get("MINNA_MEMORY_UPDATE")
    state = sm.get_or_create("memory-kill-switch")
    decision = gr.RouterDecision(
        ok=True, stage=state.stage,
        slots={"child_age": {"value": "六岁", "evidence": "他今年六岁了"}},
    )
    try:
        os.environ["MINNA_MEMORY_UPDATE"] = "0"
        assert mem.memory_update_enabled() is False
        assert gr.merge_slots(state, decision) is False
        assert state.child_age == "" and state.memory.slots == {}
        for flag in ("false", "off", "no"):
            os.environ["MINNA_MEMORY_UPDATE"] = flag
            assert mem.memory_update_enabled() is False
        os.environ["MINNA_MEMORY_UPDATE"] = "1"
        assert mem.memory_update_enabled() is True
        assert gr.merge_slots(state, decision) is True
        assert state.memory.slots[mem.SLOT_CHILD_AGE] == "六岁"
    finally:
        if enabled is None:
            os.environ.pop("MINNA_MEMORY_UPDATE", None)
        else:
            os.environ["MINNA_MEMORY_UPDATE"] = enabled


# ---------------------------------------------------------------------------
# 6. merged judgment over the live brain app (slots in, answer out)
# ---------------------------------------------------------------------------


class _FakeJudgeAnswerLLMHandler(BaseHTTPRequestHandler):
    """One endpoint for both per-turn calls.

    The merged judgment is the temperature-0.1 light-model call; everything
    else is the main answer call. Payloads are recorded so the tests can pin
    the per-turn model budget (<= 2 calls)."""

    payloads: list[dict] = []
    judge_payloads: list[dict] = []
    answer_payloads: list[dict] = []
    judge_delta: dict = {}
    judge_content: str = ""      # raw judgment body override (garbage tests)
    answer_content: str = "好的，我先听你说。愿意的话，再跟我多说说他平时的样子，我想多听一点。"
    lock = threading.Lock()

    def do_POST(self):  # noqa: N802 - http.server API
        length = int(self.headers.get("Content-Length") or 0)
        payload = json.loads(self.rfile.read(length) or b"{}")
        is_judge = payload.get("temperature") == gr.ROUTER_TEMPERATURE
        if is_judge:
            content = self.judge_content or json.dumps(self.judge_delta, ensure_ascii=False)
        else:
            content = self.answer_content
        body = json.dumps({"choices": [{"message": {"content": content}}]}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
        with _FakeJudgeAnswerLLMHandler.lock:
            _FakeJudgeAnswerLLMHandler.payloads.append(payload)
            if is_judge:
                _FakeJudgeAnswerLLMHandler.judge_payloads.append(payload)
            else:
                _FakeJudgeAnswerLLMHandler.answer_payloads.append(payload)

    def log_message(self, *args):  # silence the test console
        pass

    @classmethod
    def reset(cls) -> None:
        cls.payloads.clear()
        cls.judge_payloads.clear()
        cls.answer_payloads.clear()
        cls.judge_delta = {}
        cls.judge_content = ""
        cls.answer_content = "好的，我先听你说。愿意的话，再跟我多说说他平时的样子，我想多听一点。"


_JUDGE_DELTA = {
    "criteria": {"concern_stated": True},
    "slots": {
        "child_age": {"value": "六岁", "evidence": "他今年六岁了"},
        "tried_methods": {"value": "讲道理", "evidence": "讲道理完全没用"},
    },
    "next_stage": "stage_2_discovery",
    "ask": {"target": "parent_readiness", "focus": "现在是有思路还是束手无策"},
    "retrieve": {"wanted": False, "query": ""},
    "interrupt": "none",
    "new_issue": True,
}


def _start_fake_llm(monkeypatch, tmp_path):
    """Router ON + the fake light-model endpoint; returns the bound port."""
    monkeypatch.setenv("MINNA_ROUTER_ENABLED", "1")
    monkeypatch.setenv("MINNA_MEMORY_UPDATE", "1")
    monkeypatch.setenv("DASHSCOPE_API_KEY", "test-key")
    monkeypatch.setenv("MEMORY_LLM_MODEL", "fake-judge-model")
    monkeypatch.setenv("MINNA_OV_GATEWAY_BASE", "")  # gateway leg off
    monkeypatch.setattr(brain_mod, "OV_BASE", "")
    monkeypatch.setattr(brain_mod, "OV_KEY", "")
    monkeypatch.setattr(brain_mod, "KB_FALLBACK_MODE", "cloud")
    monkeypatch.setattr(brain_mod, "CORE_BASE", "http://127.0.0.1:1")
    monkeypatch.setattr(brain_mod, "OV_LATENCY_LOG", str(tmp_path / "ov.log"))
    monkeypatch.setenv("BRAIN_INTERNAL_TOKEN", "test-token")
    server = HTTPServer(("127.0.0.1", 0), _FakeJudgeAnswerLLMHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    monkeypatch.setenv("DASHSCOPE_BASE_URL", f"http://127.0.0.1:{server.server_address[1]}")
    return server, thread


def test_judgment_slots_merge_into_working_memory_over_the_app(monkeypatch, tmp_path):
    """Phase 3 (N-4): the merged judgment IS the Layer-2 write.

    One valid turn costs exactly 2 model calls (judgment + answer), the
    judgment's slots land in the working memory with their verbatim evidence,
    and the machine sits on the judged stage for the next turn."""
    from fastapi.testclient import TestClient

    server, thread = _start_fake_llm(monkeypatch, tmp_path)
    _FakeJudgeAnswerLLMHandler.judge_delta = dict(_JUDGE_DELTA)
    # A stage-2-shaped reply (one question, no advice) survives the style gate
    # so the assertion sees the model's own words, not the fallback template.
    _FakeJudgeAnswerLLMHandler.answer_content = (
        "收到，孩子不爱吃饭确实让人操心。你们之前试过讲道理这些办法吗？")
    try:
        res = TestClient(brain_mod.app).post(
            "/v1/chat/completions",
            headers={"Authorization": "Bearer test-token",
                     "X-Minna-Session-ID": "memory-judge-e2e"},
            json={"messages": [{"role": "user",
                                "content": "孩子今年六岁了，不爱吃饭，讲道理完全没用"}]},
        )
        assert res.status_code == 200
        spoken = "".join(
            json.loads(line.removeprefix("data: "))["choices"][0]["delta"].get("content", "")
            for line in res.text.splitlines()
            if line.startswith("data: {") and "minna_meta" not in line
        )
        assert "试过讲道理" in spoken
        # Per-turn model budget redline: judgment + answer, nothing else.
        assert len(_FakeJudgeAnswerLLMHandler.payloads) == 2
        assert len(_FakeJudgeAnswerLLMHandler.judge_payloads) == 1
        # The judgment runs on the same light tier as the retired extraction.
        judge = _FakeJudgeAnswerLLMHandler.judge_payloads[0]
        assert judge["model"] == "fake-judge-model"
        assert judge["max_tokens"] == gr.ROUTER_MAX_TOKENS
        assert judge["temperature"] == gr.ROUTER_TEMPERATURE
        system_text = judge["messages"][0]["content"]
        assert "只输出 JSON" in system_text and "绝不编造" in system_text
        user_text = judge["messages"][1]["content"]
        assert "家长最新一句" in user_text and "可选阶段" in user_text
        # The judged stage applied (one step forward from empathy), and the
        # answer prompt asked under it.
        state = sm.get_or_create("memory-judge-e2e")
        assert state.stage == sm.STAGE_2
        assert state.discovery_step == 1
        # The slots + verbatim evidence are the Layer-2 write.
        assert state.memory.slots[mem.SLOT_CHILD_AGE] == "六岁"
        assert state.memory.slots[mem.SLOT_TRIED_METHODS] == "讲道理"
        assert state.child_age == "六岁"
        assert any("他今年六岁了" in f for f in state.memory.key_facts)
        assert state.memory.has_real_concern is True
    finally:
        server.shutdown()
        thread.join(timeout=5)
        _FakeJudgeAnswerLLMHandler.reset()


def test_answer_path_survives_a_broken_judgment_payload(monkeypatch, tmp_path):
    """Phase 3 fallback redline: an illegal judgment payload degrades to the
    rule state machine (``router_fallback``), the answer is untouched, and the
    garbage merges NOTHING into the memory."""
    from fastapi.testclient import TestClient

    server, thread = _start_fake_llm(monkeypatch, tmp_path)
    _FakeJudgeAnswerLLMHandler.judge_content = "我不是 JSON，我就是一段没有结构的闲聊文本。"
    try:
        res = TestClient(brain_mod.app).post(
            "/v1/chat/completions",
            headers={"Authorization": "Bearer test-token",
                     "X-Minna-Session-ID": "memory-broken-judge"},
            json={"messages": [{"role": "user",
                                "content": "孩子六岁了，只肯吃肯德基炸鸡薯条，讲道理完全没用"}]},
        )
        assert res.status_code == 200
        spoken = "".join(
            json.loads(line.removeprefix("data: "))["choices"][0]["delta"].get("content", "")
            for line in res.text.splitlines()
            if line.startswith("data: {") and "minna_meta" not in line
        )
        assert "多听一点" in spoken
        # The judgment was attempted and the answer was produced — 2 calls.
        assert len(_FakeJudgeAnswerLLMHandler.payloads) == 2
        # The rule machine took over: empathy turn consumed, then stage 2.
        state = sm.get_or_create("memory-broken-judge")
        assert state.stage == sm.STAGE_2
        assert state.empathy_turns == 1
        # The garbage judgment merged NOTHING.
        assert state.memory.slots.get(mem.SLOT_CHILD_AGE, "") != "闲聊文本"
        assert all("闲聊文本" not in f for f in state.memory.key_facts)
        assert state.child_age == "六岁"  # from the RULE pass, not the judgment
    finally:
        server.shutdown()
        thread.join(timeout=5)
        _FakeJudgeAnswerLLMHandler.reset()


# ---------------------------------------------------------------------------
# 7. Wave 16 E2E backstop: the 8-turn window must not forget the main line
# ---------------------------------------------------------------------------


SCREENSHOT_WINDOW_TURNS = (
    "我家小孩比较厌食，只肯吃肯德基炸鸡薯条",
    "讲道理完全没用",
    "他今年6岁",
    "我现在束手无策",
    "他吃饭的时候还要看着电视",
    "平时就我看着他吃饭",
    "零食也不敢让他多吃",
    "晚上也不肯好好吃",
    "你说我该怎么办",
    "我",
)


def test_eight_turn_window_still_anchors_the_first_topic():
    """The Wave 16 regression this whole layer exists for: after 8+ turns the
    Layer-1 sliding window (``[-16:]``) has already dropped the first turn,
    yet the stage-4 retrieval query must still search on「厌食/炸鸡」 — the
    bare「我」follow-up never searches the library on its own words again."""
    state = sm.get_or_create("memory-window")
    conversation: list[dict] = []
    for text in SCREENSHOT_WINDOW_TURNS:
        sm.record_user_turn(state, text)
        conversation.append({"role": "user", "content": text})
        conversation.append({"role": "assistant", "content": "好的，我先听你说。"})
    assert len(conversation) > 16
    window = conversation[-16:]
    window_text = " ".join(str(m.get("content", "")) for m in window)
    # Layer 1 really did forget: the first turn is out of the window.
    assert "厌食" not in window_text and "炸鸡" not in window_text
    # Layer 2/3 carry it instead: the anchor leads the retrieval query.
    assert state.memory.core_topic == "孩子的事"
    assert any("厌食" in f for f in state.memory.key_facts)
    query, rewritten = build_retrieval_query(window, memory=state.memory)
    assert rewritten is True
    assert "厌食" in query
    assert "炸鸡" in query or "肯德基" in query
    # The anchor LEADS — the topic sits in the first half of the query.
    assert query.index("厌食") < len(query) // 2
    assert "比赛" not in query
    # A mocked background delta naming the main line explicitly keeps the
    # same shape: the merged core topic becomes the head of the query.
    assert state.memory.merge_llm({"core_topic": "孩子厌食，只肯吃炸鸡"}) is True
    query2, rewritten2 = build_retrieval_query(window, memory=state.memory)
    assert rewritten2 is True
    assert query2.startswith("孩子厌食，只肯吃炸鸡")
    assert "厌食" in query2


# ---------------------------------------------------------------------------
# 8. merged judgment slot write: value + evidence merge (task-level units)
# ---------------------------------------------------------------------------


def test_merge_slots_lands_value_and_verbatim_evidence(monkeypatch):
    """Phase 3 (N-4): ``guideline_router.merge_slots`` is the Layer-2 write.

    Slot values land in the working memory AND the state-machine slots the
    stage prompts read; the verbatim evidence becomes a short atomic fact;
    ``has_real_concern`` only flips to True; nothing is scheduled after the
    answer (the post-answer extraction is retired)."""
    monkeypatch.setenv("MINNA_MEMORY_UPDATE", "1")
    state = sm.get_or_create("memory-merge-slots")
    sm.record_user_turn(state, "孩子今年六岁了，不爱吃饭")
    stage_before, step_before = state.stage, state.discovery_step
    decision = gr.RouterDecision(
        ok=True, stage=state.stage,
        criteria={"concern_stated": True},
        slots={
            "child_age": {"value": "六岁", "evidence": "孩子今年六岁了"},
            "tried_methods": {"value": "讲道理", "evidence": "讲道理完全没用"},
            # A plain-string slot value (tolerated shape) still lands.
            "parent_readiness": {"value": "束手无策", "evidence": ""},
        },
        new_issue=True,
    )
    assert gr.merge_slots(state, decision) is True
    assert state.memory.slots[mem.SLOT_CHILD_AGE] == "六岁"
    assert state.memory.slots[mem.SLOT_TRIED_METHODS] == "讲道理"
    assert state.memory.slots[mem.SLOT_PARENT_READINESS] == "束手无策"
    # The state slots the profile block renders are filled too.
    assert state.child_age == "六岁"
    assert state.tried_methods == "讲道理"
    # Evidence facts are short and carry the verbatim line.
    assert any("孩子今年六岁了" in f for f in state.memory.key_facts)
    assert all(len(f) <= mem.FACT_MAX_CHARS for f in state.memory.key_facts)
    assert state.memory.has_real_concern is True
    # The rule path's own bookkeeping is untouched by a memory write.
    assert (state.stage, state.discovery_step) == (stage_before, step_before)


def test_merge_slots_caps_an_invented_value_and_never_fires_twice(monkeypatch):
    """A judgment that repeats known facts merges nothing (dedupe), and an
    over-long value is capped, never truncated into a new fact."""
    monkeypatch.setenv("MINNA_MEMORY_UPDATE", "1")
    state = sm.get_or_create("memory-merge-caps")
    decision = gr.RouterDecision(
        ok=True, stage=state.stage,
        slots={"child_age": {"value": "六岁" * 40, "evidence": "很" * 100}},
    )
    assert gr.merge_slots(state, decision) is True
    first = state.memory.snapshot()
    assert len(state.memory.slots[mem.SLOT_CHILD_AGE]) <= mem.SLOT_VALUE_MAX_CHARS
    # Re-applying the same decision merges nothing new.
    assert gr.merge_slots(state, decision) is False
    assert state.memory.snapshot() == first


def test_merge_slots_ignores_an_unknown_slot_name(monkeypatch):
    """Slot keys outside the tracking set never reach the memory (the judge
    prompt only offers configured slots; a stray key cannot plant a field)."""
    monkeypatch.setenv("MINNA_MEMORY_UPDATE", "1")
    state = sm.get_or_create("memory-merge-unknown")
    decision = gr.RouterDecision(
        ok=True, stage=state.stage,
        slots={"invented_slot": {"value": "编造", "evidence": "编造"}},
    )
    assert gr.merge_slots(state, decision) is False
    assert state.memory.slots == {}
    assert state.memory.key_facts == []


def test_stage_0_memory_block_keeps_the_zero_presumption_principle():
    """The natural-opening turn injects NO soft-guidance direction and the
    light-chat principle instead of the react-then-ask contract; a stated
    concern flips both in the same turn the machine promotes."""
    from minna.brain.prompts import build_memory_guidance_block

    state = sm.get_or_create("memory-block-open")
    sm.record_user_turn(state, "你好呀，今天天气不错")
    block = build_memory_guidance_block(state)
    assert "先听对方讲" in block
    assert "绝不预设对方有孩子" in block
    assert "先真诚回应" not in block

    sm.record_user_turn(state, "最近有点烦，睡不好")
    block2 = build_memory_guidance_block(state)
    assert "先真诚回应、接住对方刚说出口的具体内容" in block2
    assert "绝不预设对方有孩子" not in block2
    assert "对方更多的感受和细节" in block2


# ---------------------------------------------------------------------------
# 9. child-age containment: a relationship duration is never a child age
# ---------------------------------------------------------------------------


def test_family_duration_is_never_mined_as_a_child_age():
    """「冷战快两个月了」 used to plant 「孩子年龄:两个月」 into the slot, the
    key facts and the profile — the advice then invented a baby the caller
    never mentioned. On the family/self paths the age rule stays silent, the
    child path keeps mining normally, and the merge boundary refuses a
    hallucinated child age as well."""
    state = sm.get_or_create("memory-family-age")
    sm.record_user_turn(state, "最近和老公冷战快两个月了")
    sm.record_user_turn(state, "试过好好聊，结果越聊越僵")
    sm.record_user_turn(state, "完全没辙了")
    assert state.child_age == ""
    assert state.memory.slots.get(mem.SLOT_CHILD_AGE, "") == ""
    assert all(not f.startswith(mem.CHILD_AGE_FACT_PREFIX) for f in state.memory.key_facts)
    assert "孩子年龄" not in sm.render_profile_block(state)
    query, _ = build_retrieval_query(
        [{"role": "user", "content": "那你说我该怎么办"}], memory=state.memory
    )
    assert "孩子年龄" not in query

    # The child path still mines the age from the very same regex.
    child = sm.get_or_create("memory-child-age")
    sm.record_user_turn(child, "我家小孩比较厌食")
    sm.record_user_turn(child, "今年6岁")
    assert child.child_age == "6岁"
    assert "孩子年龄:6岁" in child.memory.key_facts

    # Belt-and-braces: an extractor delta that hallucinates a child age is
    # refused once the mirrored subject says the session is not about a child.
    state.memory.slots[mem.SLOT_TOPIC_SUBJECT] = "family_relation"
    frozen = state.memory.snapshot()
    assert state.memory.merge_llm({"key_facts": ["孩子年龄:两个月"]}) is False
    assert state.memory.snapshot() == frozen

    # The rule pass keeps working for family sessions (methods / readiness).
    assert "家长状态:觉得束手无策" in state.memory.key_facts


def test_child_age_rule_facts_respect_the_child_context_flag():
    """``extract_rule_facts`` / ``observe_user_turn`` carry the same switch so
    any future caller (not just the state machine) stays safe."""
    assert any(f.startswith(mem.CHILD_AGE_FACT_PREFIX)
               for f in mem.extract_rule_facts("冷战快两个月了，孩子6岁"))
    assert all(not f.startswith(mem.CHILD_AGE_FACT_PREFIX)
               for f in mem.extract_rule_facts("冷战快两个月了", child_context=False))
    m = mem.WorkingMemory()
    assert mem.observe_user_turn(m, "和婆婆冷战三个月了", child_context=False) is True
    assert m.slots == {} and m.key_facts == []
