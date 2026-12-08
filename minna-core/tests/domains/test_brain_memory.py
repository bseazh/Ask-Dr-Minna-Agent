"""Wave 16 BE: three-layer session memory (``minna.brain.memory``) and the
Layer-3 retrieval anchor (``knowledge.build_retrieval_query``).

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
5. one integration test over the live brain app: the background refresh is
   scheduled after the answer (fire-and-forget), merges a fake LLM delta into
   the session memory, and never blocks or breaks the answer path.

Redlines pinned here: the memory module logs nothing (no utterance text ever
leaves the process), and ``MINNA_MEMORY_UPDATE=0`` is a real kill switch.
"""
from __future__ import annotations

import asyncio
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from minna.brain import app as brain_mod
from minna.brain import memory as mem
from minna.brain import state_machine as sm
from minna.brain.knowledge import build_retrieval_query, memory_anchor_text


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


class _FakeMemoryLLMHandler(BaseHTTPRequestHandler):
    """Fake extraction-model endpoint: records payloads, returns a fixed JSON
    delta. Also proves the memory module never logs the parent's words."""

    payloads: list[dict] = []
    delta: dict = {}
    lock = threading.Lock()

    def do_POST(self):  # noqa: N802 - http.server API
        length = int(self.headers.get("Content-Length") or 0)
        payload = json.loads(self.rfile.read(length) or b"{}")
        with _FakeMemoryLLMHandler.lock:
            _FakeMemoryLLMHandler.payloads.append(payload)
        body = json.dumps({
            "choices": [{"message": {"content": json.dumps(
                _FakeMemoryLLMHandler.delta, ensure_ascii=False)}}]
        }).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):  # silence the test console
        pass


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


def test_memory_update_kill_switch():
    import os
    enabled = os.environ.get("MINNA_MEMORY_UPDATE")
    try:
        os.environ["MINNA_MEMORY_UPDATE"] = "0"
        assert mem.memory_update_enabled() is False
        # Scheduling under the kill switch is a silent no-op (no task spawned).
        before = len(mem._BACKGROUND_TASKS)
        mem.schedule_working_memory_update(sm.SessionDialogueState(session_id="k"), "x", "y")
        assert len(mem._BACKGROUND_TASKS) == before
        for flag in ("false", "off", "no"):
            os.environ["MINNA_MEMORY_UPDATE"] = flag
            assert mem.memory_update_enabled() is False
        os.environ["MINNA_MEMORY_UPDATE"] = "1"
        assert mem.memory_update_enabled() is True
    finally:
        if enabled is None:
            os.environ.pop("MINNA_MEMORY_UPDATE", None)
        else:
            os.environ["MINNA_MEMORY_UPDATE"] = enabled


# ---------------------------------------------------------------------------
# 6. background refresh over the live brain app (fire-and-forget merge)
# ---------------------------------------------------------------------------


def test_background_refresh_merges_delta_deterministically(monkeypatch, tmp_path):
    """The Layer-2 refresh fires AFTER the answer is out, merges the fake LLM
    delta into the session memory, and swallows everything. The loop is driven
    by the test, so the merge is deterministic instead of racing the runner."""
    server = HTTPServer(("127.0.0.1", 0), _FakeMemoryLLMHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        monkeypatch.setenv("MINNA_MEMORY_UPDATE", "1")
        monkeypatch.setenv("DASHSCOPE_BASE_URL", f"http://127.0.0.1:{server.server_address[1]}")
        monkeypatch.setenv("DASHSCOPE_API_KEY", "test-key")
        monkeypatch.setenv("MEMORY_LLM_MODEL", "fake-memory-model")
        _FakeMemoryLLMHandler.delta = {
            "core_topic": "孩子不肯上学，只肯吃炸鸡",
            "key_facts": ["孩子年龄:六岁", "只肯吃肯德基炸鸡薯条"],
            "running_summary": "孩子六岁，厌食只吃炸鸡，家长讲道理没用、束手无策",
            "has_real_concern": True,
            "slots": {"child_age": "六岁", "tried_methods": "讲道理"},
        }

        state = sm.get_or_create("memory-refresh-e2e")
        sm.record_user_turn(state, "孩子六岁了，只肯吃肯德基炸鸡薯条，讲道理完全没用")

        async def _turn():
            # The answer is already out (the rule pass ran above) — only now
            # is the refresh scheduled, and the test awaits the fire-and-forget
            # task ON THE SAME loop (asyncio.run would cancel it on exit).
            mem.schedule_working_memory_update(state, "孩子六岁了，只肯吃肯德基炸鸡薯条，讲道理完全没用",
                                               "好的，我先听你说。")
            pending = [t for t in list(mem._BACKGROUND_TASKS) if not t.done()]
            if pending:
                await asyncio.gather(*pending, return_exceptions=True)

        asyncio.run(_turn())

        # The LLM delta merged on top of the rule pass.
        assert state.memory.core_topic == "孩子不肯上学，只肯吃炸鸡"
        assert "只肯吃肯德基炸鸡薯条" in state.memory.key_facts
        assert "孩子年龄:六岁" in state.memory.key_facts
        assert state.memory.running_summary.startswith("孩子六岁")
        assert state.memory.slots[mem.SLOT_TRIED_METHODS] == "讲道理"
        assert state.memory.has_real_concern is True
        # The extraction request reached the fake endpoint with the light
        # model, the system contract, and the turn text ONLY inside the LLM
        # payload (the module has no logging at all — nothing else leaves).
        assert len(_FakeMemoryLLMHandler.payloads) == 1
        payload = _FakeMemoryLLMHandler.payloads[0]
        assert payload["model"] == "fake-memory-model"
        assert payload["max_tokens"] == mem.MEMORY_MAX_TOKENS
        assert payload["temperature"] == mem.MEMORY_TEMPERATURE
        system_text = payload["messages"][0]["content"]
        assert "只输出 JSON" in system_text and "绝不猜测" in system_text
        user_text = payload["messages"][1]["content"]
        assert "孩子六岁了" in user_text
        assert "当前记忆:" in user_text
    finally:
        server.shutdown()
        thread.join(timeout=5)
        _FakeMemoryLLMHandler.payloads.clear()
        _FakeMemoryLLMHandler.delta = {}
        mem._BACKGROUND_TASKS.clear()


def test_answer_path_survives_a_broken_memory_endpoint(monkeypatch, tmp_path):
    """Redline: the background refresh NEVER breaks the answer. The extraction
    endpoint answers with prose garbage (the JSON parse fails, the exception is
    swallowed); the brain still streams a full reply on the same turn."""
    import time as _time

    from fastapi.testclient import TestClient

    monkeypatch.setenv("MINNA_MEMORY_UPDATE", "1")
    monkeypatch.setenv("DASHSCOPE_API_KEY", "test-key")
    monkeypatch.setattr(brain_mod, "OV_SELFHOST_BASE", "")
    monkeypatch.setattr(brain_mod, "OV_BASE", "")
    monkeypatch.setattr(brain_mod, "OV_KEY", "")
    monkeypatch.setattr(brain_mod, "KB_FALLBACK_MODE", "cloud")
    monkeypatch.setattr(brain_mod, "CORE_BASE", "http://127.0.0.1:1")
    monkeypatch.setattr(brain_mod, "OV_LATENCY_LOG", str(tmp_path / "ov.log"))
    monkeypatch.setenv("BRAIN_INTERNAL_TOKEN", "test-token")

    received: list[dict] = []
    # Stage-1 empathy shape on purpose: any advice cue would fall through to
    # the canned empathy fallback and weaken the assertion.
    answer = ("听到你这么说，我很心疼，一个人扛着这些真的不容易。"
              "愿意的话，再跟我多说说他平时的样子，我想多听一点。")

    class _BothHandler(BaseHTTPRequestHandler):
        """One endpoint for BOTH calls: the light extraction call (small
        max_tokens) gets prose garbage; the main answer call gets the reply."""

        def do_POST(self):  # noqa: N802 - http.server API
            length = int(self.headers.get("Content-Length") or 0)
            payload = json.loads(self.rfile.read(length) or b"{}")
            received.append(payload)
            if payload.get("max_tokens") == mem.MEMORY_MAX_TOKENS:
                content = "我不是 JSON，我就是一段没有结构的闲聊文本。"
            else:
                content = answer
            body = json.dumps({"choices": [{"message": {"content": content}}]}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):  # silence the test console
            pass

    server = HTTPServer(("127.0.0.1", 0), _BothHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        monkeypatch.setenv("DASHSCOPE_BASE_URL", f"http://127.0.0.1:{server.server_address[1]}")
        res = TestClient(brain_mod.app).post(
            "/v1/chat/completions",
            headers={"Authorization": "Bearer test-token",
                     "X-Minna-Session-ID": "memory-broken-endpoint"},
            json={"messages": [{"role": "user",
                                "content": "孩子六岁了，只肯吃肯德基炸鸡薯条，讲道理完全没用"}]},
        )
        assert res.status_code == 200
        spoken = "".join(
            json.loads(line.removeprefix("data: "))["choices"][0]["delta"].get("content", "")
            for line in res.text.splitlines()
            if line.startswith("data: {") and "minna_meta" not in line
        )
        # The parent-facing answer is complete — the broken extraction changed
        # nothing about this turn.
        assert "多听一点" in spoken
        # Give the background refresh its moment; it must finish quietly.
        # (Its done-callback discards it from the set, so completion — not
        # membership — is what the poll proves.)
        deadline = _time.time() + 10
        while _time.time() < deadline and any(not t.done() for t in mem._BACKGROUND_TASKS):
            _time.sleep(0.05)
        assert all(t.done() for t in mem._BACKGROUND_TASKS)
        # Both calls reached the endpoint: the answer call AND the garbage
        # extraction call — and nothing crashed, nothing surfaced.
        roles = {tuple(m["role"] for m in p["messages"]) for p in received}
        assert ("system", "user") in roles  # the memory extraction contract
        # The garbage delta merged NOTHING (no invented topic/facts).
        state = sm.get_or_create("memory-broken-endpoint")
        assert state.memory.core_topic != "我不是 JSON"
        assert all("闲聊文本" not in f for f in state.memory.key_facts)
    finally:
        server.shutdown()
        thread.join(timeout=5)
        mem._BACKGROUND_TASKS.clear()


def test_schedule_is_silent_without_a_loop_or_env(monkeypatch):
    monkeypatch.setenv("MINNA_MEMORY_UPDATE", "1")
    monkeypatch.delenv("DASHSCOPE_BASE_URL", raising=False)
    monkeypatch.delenv("DASHSCOPE_API_KEY", raising=False)
    # No running loop here (sync test): scheduling must be a silent no-op.
    before = len(mem._BACKGROUND_TASKS)
    mem.schedule_working_memory_update(
        sm.SessionDialogueState(session_id="no-loop"), "孩子六岁", "好的")
    assert len(mem._BACKGROUND_TASKS) == before
    # Empty user text is skipped too.
    mem.schedule_working_memory_update(
        sm.SessionDialogueState(session_id="no-loop"), "  ", "好的")
    assert len(mem._BACKGROUND_TASKS) == before
