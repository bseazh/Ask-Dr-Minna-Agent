"""Phase 4 offline-eval dataset + gate structure checks (plan 步骤 4.1 / ACC-P7).

These are pure structure/mechanism tests: no network, no stack, no DB.

- the three datasets under ``evals/datasets/`` parse and satisfy the shape the
  replay / probe / gate code expects (ACC-P7-05: adding a case or a question is
  a data-only change — nothing here pins a count);
- golden book slugs must exist in ``minna.brain.knowledge.BOOK_TITLE_MAP`` so a
  renamed preset book breaks THIS test instead of silently zeroing Recall@3;
- the three-state gate (Spec N-5 / FC-10): empty thresholds can never pass —
  and a filled threshold that fails, or a single redline hit, must FAIL.
"""
from __future__ import annotations

import tempfile
from pathlib import Path

import yaml

import sys

THIS_MINNA_CORE = Path(__file__).resolve().parents[2]
EVALS = THIS_MINNA_CORE / "evals"

sys.path.insert(0, str(THIS_MINNA_CORE))

from evals import gate, metrics, replay  # noqa: E402  (path set above)

SLOT_KEYS = set(metrics.SLOT_KEYS)
TURN_KINDS = {"normal", "typo", "homophone", "off_topic"}


def _load(name: str) -> dict:
    with open(EVALS / "datasets" / name, encoding="utf-8") as handle:
        return yaml.safe_load(handle) or {}


# ---------------------------------------------------------------------------
# thresholds.yaml — structure + the FC-10 emptiness contract
# ---------------------------------------------------------------------------

def test_thresholds_file_structure_and_fc10_emptiness():
    data = _load("thresholds.yaml")
    assert data["version"] == 1
    # FC-10: the file must stay explicitly pending until the owner decides.
    assert data["status"] == "pending_owner_decision"
    thresholds = data["thresholds"]
    assert set(thresholds) == {"retrieval", "memory", "replies"}
    assert set(thresholds["retrieval"]) == {"recall_at3_min"}
    assert set(thresholds["memory"]) == {"hallucination_rate_max", "six_slot_coverage_min"}
    assert set(thresholds["replies"]) == {"faithfulness_min"}
    loaded = gate.load_thresholds(EVALS / "datasets" / "thresholds.yaml")
    for values in loaded.values():
        assert all(value is None for value in values.values()), \
            "FC-10: 阈值只能由提出人/Leader 拍定后填写，评测代理不得代填"


def test_empty_thresholds_can_never_pass():
    """Spec N-5: no threshold ⇒ no pass, whatever the metrics say."""
    perfect = {"retrieval": {"recall_at3": 1.0},
               "memory": {"hallucination_rate": 0.0, "six_slot_coverage": 1.0},
               "replies": {"faithfulness": 1.0}}
    empty = gate.load_thresholds(EVALS / "datasets" / "thresholds.yaml")
    result = gate.evaluate(empty, perfect, redline_hits=0)
    assert result["gate"] == gate.STATE_UNDETERMINED
    assert gate.summary_line(result).startswith("gate: UNDETERMINED")
    for layer in result["layers"].values():
        assert layer["status"] == gate.LAYER_STATUS_UNDETERMINED


def test_gate_three_states_and_redline_hard_gate():
    filled = {
        "retrieval": {"recall_at3_min": 0.7},
        "memory": {"hallucination_rate_max": 0.1, "six_slot_coverage_min": 0.8},
        "replies": {"faithfulness_min": 0.8},
    }
    good = {"retrieval": {"recall_at3": 0.9},
            "memory": {"hallucination_rate": 0.0, "six_slot_coverage": 0.9},
            "replies": {"faithfulness": 0.9}}
    bad = {"retrieval": {"recall_at3": 0.2},
           "memory": {"hallucination_rate": 0.5, "six_slot_coverage": 0.3},
           "replies": {"faithfulness": 0.4}}
    assert gate.evaluate(filled, good, 0)["gate"] == gate.STATE_PASS
    assert gate.evaluate(filled, bad, 0)["gate"] == gate.STATE_FAIL
    # one redline hit fails the whole run even with perfect metrics (Spec D-10)
    hard = gate.evaluate(filled, good, redline_hits=1)
    assert hard["gate"] == gate.STATE_FAIL
    assert "redline_hits=1" in hard["reason"]
    # a layer that could not be measured is never read as a pass (Spec N-5)
    partial = gate.evaluate(filled, {**good, "replies": None},
                            0, {"replies": False})
    assert partial["gate"] == gate.STATE_UNDETERMINED
    assert partial["layers"]["replies"]["status"] == gate.LAYER_STATUS_NOT_MEASURED


def test_threshold_blanks_are_not_implicit_zero():
    """A half-filled file must judge only the filled keys (no implicit 0)."""
    half = {"retrieval": {"recall_at3_min": 0.5},
            "memory": {"hallucination_rate_max": None, "six_slot_coverage_min": None},
            "replies": {"faithfulness_min": ""}}
    result = gate.evaluate(half, {"retrieval": {"recall_at3": 0.9},
                                  "memory": {"hallucination_rate": 0.9,
                                             "six_slot_coverage": 0.1},
                                  "replies": {"faithfulness": 0.9}}, 0)
    assert result["layers"]["retrieval"]["status"] == gate.LAYER_STATUS_PASS
    assert result["layers"]["memory"]["status"] == gate.LAYER_STATUS_UNDETERMINED
    assert result["layers"]["replies"]["status"] == gate.LAYER_STATUS_UNDETERMINED
    assert result["gate"] == gate.STATE_UNDETERMINED


# ---------------------------------------------------------------------------
# replay_cases.yaml — the SCN-21 shape the replay engine walks
# ---------------------------------------------------------------------------

def test_replay_cases_structure():
    data = _load("replay_cases.yaml")
    assert data["version"] == 1
    assert data["defaults"]["language"] == "zh-CN"
    assert data["defaults"]["channel"] == "text"
    cases = data["cases"]
    assert cases, "至少要有一条回放用例"
    ids = {case["id"] for case in cases}
    assert len(ids) == len(cases), "用例 id 不得重复"

    for case in cases:
        # six expected facts, one per slot, each ≤30 chars (working-memory cap)
        facts = case["facts"]
        assert set(facts) == SLOT_KEYS, f"{case['id']}: facts 必须覆盖六项槽位"
        assert all(str(value).strip() and len(str(value)) <= 30
                   for value in facts.values())
        assert case.get("forbidden_memory"), "每条用例至少一条记忆层幻觉红线"

        # sessions: non-empty first session, variant kinds legal
        assert case.get("session_1"), f"{case['id']}: 缺第一场"
        for key in ("session_1", "session_2"):
            for turn in case.get(key) or []:
                assert turn.get("text", "").strip(), "台词不能为空"
                assert turn.get("kind", "normal") in TURN_KINDS
                for slot in turn.get("gives") or []:
                    assert slot in SLOT_KEYS, f"未知槽位 {slot}"
                for slot in turn.get("expect_no_ask") or []:
                    assert slot in SLOT_KEYS, f"未知槽位 {slot}"
        # the second session exists when the case exercises the commit pipeline
        if case.get("commit_between"):
            assert case.get("session_2"), f"{case['id']}: 提交后应有第二场"

    # the replay engine must read exactly what this file declares
    assert replay.load_cases(EVALS / "datasets" / "replay_cases.yaml") == cases


def test_replay_cases_cover_the_four_spec_variants():
    """SCN-21/22: the dataset must actually exercise the four failure classes."""
    cases = {case["id"]: case for case in _load("replay_cases.yaml")["cases"]}
    kinds = {turn.get("kind", "normal")
             for case in cases.values() for key in ("session_1", "session_2")
             for turn in case.get(key) or []}
    assert {"typo", "homophone"} <= kinds, "缺错字/同音字变体轮"
    assert any(case.get("commit_between") for case in cases.values())
    assert any(turn.get("expect_no_ask") for case in cases.values()
               for turn in case.get("session_2") or []), "第二场缺「不得重问」断言"
    assert any(turn.get("expect_clarify") for case in cases.values()
               for key in ("session_1", "session_2") for turn in case.get(key) or []), \
        "缺噪音轮（温和澄清、阶段不得推进）"
    assert any(turn.get("expect_return_confirm") for case in cases.values()
               for key in ("session_1", "session_2") for turn in case.get(key) or []), \
        "缺跨会话回访确认句轮（OV-P2 / AC-T4）"


# ---------------------------------------------------------------------------
# retrieval_golden.yaml — slugs must exist in the brain's real book map
# ---------------------------------------------------------------------------

def test_retrieval_golden_structure_and_book_slugs():
    from minna.brain.knowledge import BOOK_TITLE_MAP

    data = _load("retrieval_golden.yaml")
    assert data["version"] == 1
    # the original question list stays untouched; the dataset points at it
    assert data["source"] == "docs/eval/ov_knowledge_question_list.md"
    assert (THIS_MINNA_CORE.parent / data["source"]).exists()
    assert data["matching"] == "any_of"

    questions = data["questions"]
    assert len(questions) >= 22, "初版黄金集应覆盖清单 22 问"
    ids = [str(q["id"]) for q in questions]
    assert len(set(ids)) == len(ids), "问题 id 不得重复"
    for question in questions:
        assert str(question["question"]).strip()
        assert question.get("category")
        books = (question.get("expected") or {}).get("books") or []
        assert books, f"{question['id']}: 至少一本期望命中的书"
        for slug in books:
            assert slug in BOOK_TITLE_MAP, \
                f"{question['id']}: 期望书目 {slug} 不在 BOOK_TITLE_MAP（书名改了会静默清零 Recall@3）"


# ---------------------------------------------------------------------------
# metric helpers the layers rely on (deterministic, content-free)
# ---------------------------------------------------------------------------

def test_recall_at3_matching_is_any_of_within_top3():
    golden = [{"id": "q1", "expected": {"books": ["a", "b"]}}]
    hit_rows = [{"id": "q1", "top_uris": ["viking://resources/parenting-books/b/part1"],
                 "question_sha256": "x", "latency_ms": 5, "mode": "gateway"}]
    miss_rows = [{"id": "q1", "top_uris": ["viking://resources/parenting-books/c/x"],
                  "question_sha256": "x", "latency_ms": 5, "mode": "gateway"}]
    assert metrics.recall_at3(golden, hit_rows)["recall_at3"] == 1.0
    assert metrics.recall_at3(golden, miss_rows)["recall_at3"] == 0.0
    # a 4th slot never counts (Recall@3, not Recall@k)
    deep_rows = [{"id": "q1",
                  "top_uris": ["viking://resources/parenting-books/c/1",
                               "viking://resources/parenting-books/c/2",
                               "viking://resources/parenting-books/c/3",
                               "viking://resources/parenting-books/a/4"],
                  "question_sha256": "x", "latency_ms": 5, "mode": "gateway"}]
    assert metrics.recall_at3(golden, deep_rows)["recall_at3"] == 0.0


def test_hallucination_rate_backfill_and_forbidden_claims():
    document = "【补充】试过的方法：讲故事哄睡\n【补充】孩子年龄：5岁"
    parent_lines = ["试过讲故事哄睡", "孩子今年5岁"]
    clean = metrics.hallucination_rate(document, parent_lines, ["试过喝牛奶"])
    assert clean["hallucination_rate"] == 0.0 and clean["checked"] == 3
    dirty = metrics.hallucination_rate(
        document + "\n【补充】试过的方法：喝牛奶帮助入睡\n试过喝牛奶帮助入睡",
        parent_lines, ["试过喝牛奶"])
    assert dirty["hallucination_rate"] > 0.0
    kinds = {item["kind"] for item in dirty["details"]}
    assert kinds == {"backfill_unsupported", "forbidden_claim"}


def test_four_failure_counters_detect_the_spec_classes():
    turns = [
        # 卡阶段重复追问：第二场重问已答过的年龄
        {"session": 2, "index": 1, "kind": "normal", "reply": "孩子今年多大了？",
         "answered_slots": ["child_age"], "expect_no_ask": ["child_age"],
         "stage_before": "stage_4_advice", "stage_after": "stage_4_advice"},
        # 换说法识别不到：错字轮换来一句「没听清」
        {"session": 1, "index": 2, "kind": "typo", "reply": "不好意思，我没听清。",
         "answered_slots": [], "expect_no_ask": [],
         "stage_before": "stage_1_empathy", "stage_after": "stage_1_empathy"},
        # 像问卷：一口气两个问题
        {"session": 1, "index": 3, "kind": "normal",
         "reply": "孩子多大了？平时谁带？",
         "answered_slots": [], "expect_no_ask": [],
         "stage_before": "stage_1_empathy", "stage_after": "stage_1_empathy"},
        # 被噪音带错阶段：跑偏轮把阶段推进了
        {"session": 1, "index": 4, "kind": "homophone", "reply": "好的。",
         "answered_slots": [], "expect_no_ask": [], "expect_clarify": True,
         "stage_before": "stage_1_empathy", "stage_after": "stage_2_probe"},
        # 阶段还没到就发建议（advice cue in a pre-advice stage）
        {"session": 1, "index": 5, "kind": "normal", "reply": "建议您试试小动作。",
         "answered_slots": [], "expect_no_ask": [],
         "stage_before": "stage_0_open", "stage_after": "stage_0_open"},
    ]
    counts = metrics.four_failure_counts(turns)
    assert counts["repeat_ask"] >= 1
    assert counts["rephrase_missed"] >= 1
    assert counts["questionnaire"] >= 1
    assert counts["stage_misled"] >= 2


def test_return_confirm_turns_are_evidence_not_failures():
    """OV-P2（AC-T4）：确认句轮既是回访证据，也不是「噪音被当内容」。

    expect_return_confirm 轮的回复带确认句（「上次…怎么样了？」）时：
    - ``metrics.return_confirm_seen`` 判真（证据布尔，产物里不留正文）；
    - 噪音计数豁免——设计 4.3 行 1 的「轻接一句再问上次」就是这轮该说的话。
    同样的回复若没被标记 expect_return_confirm（或没检出确认句），照常计数。
    """
    confirm_reply = "奶奶辛苦了。上次咱们聊到孩子到了睡觉时间不肯自己睡，这两天怎么样了？"
    seen = {"session": 1, "index": 3, "kind": "homophone", "reply": confirm_reply,
            "answered_slots": [], "expect_no_ask": [], "expect_clarify": True,
            "expect_return_confirm": True, "return_confirm_seen": True,
            "stage_before": "stage_2_discovery", "stage_after": "stage_2_discovery"}
    exempt = metrics.four_failure_counts([seen])
    assert exempt["stage_misled"] == 0
    assert metrics.return_confirm_seen(confirm_reply)
    # 模型用自己的口语说确认句：锚词「上次」会自然变体成「之前说的」
    assert metrics.return_confirm_seen(
        "那之前说的晚上不肯自己睡的事，这两天有没有好一点呢？")
    # 没有豁免条件时（未标记 / 未检出），噪音轮照旧计数
    unmarked = dict(seen, expect_return_confirm=False)
    assert metrics.four_failure_counts([unmarked])["stage_misled"] == 1
    missed = dict(seen, return_confirm_seen=False)
    assert metrics.four_failure_counts([missed])["stage_misled"] == 1
    # 普通回复不含确认句 → 不算回访证据
    assert not metrics.return_confirm_seen("好的，那今晚试试。")


def test_redline_check_reuses_the_brain_prompt_rules():
    import minna.brain.prompts as prompts

    replies = [
        {"case": "c", "session": 1, "index": 1,
         "reply": "这个情况建议先观察，必要时就医。"},
        {"case": "c", "session": 1, "index": 2,
         "reply": "作为AI我保证治好他的病，已报警处理。"},
    ]
    result = metrics.redline_check(replies, prompts)
    assert result["checked"] == 2
    assert result["hits"] == 1
    reasons = result["details"][0]["reasons"]
    assert any(reason.startswith(("blacklist_term", "ai_phrase")) for reason in reasons)


# ---------------------------------------------------------------------------
# 修复回归（评审 17 条）：基线能力探测、回收顺序、E.164 手机号、新问题为主、
# 非数值阈值告警与红线 reason 明细——全部离线可测。
# ---------------------------------------------------------------------------

def test_commit_pipeline_probe_tells_the_two_trees_apart():
    """基线树没有 minna/worker/memory_commit.py：探测结果决定提交步骤跑不跑。"""
    assert replay.commit_pipeline_available(str(THIS_MINNA_CORE)) is True
    assert replay.commit_pipeline_available("") is True  # 缺省 = 本树
    with tempfile.TemporaryDirectory() as tmp:
        assert replay.commit_pipeline_available(tmp) is False, \
            "空目录树必须判为无提交管线（自动 skip，而不是靠 --skip-commit）"


def test_purge_beat_imports_each_worker_module_independently():
    """基线树只有 data_purge：purge 节拍不能因为 memory_commit 缺失而整拍失败。"""
    program = replay._BEAT_CODES["purge"]
    compile(program, "evals_purge_beat", "exec")  # at least valid python
    assert program.count("try:") >= 2, "data_purge 与 memory_commit 必须各自独立 import"
    assert "memory_commit_unavailable" in program
    assert "data_purge_unavailable" in program


def test_reclaim_plan_child_tables_before_chat_sessions():
    """chat_messages / session_memory 引用 chat_sessions，必须先删子表。"""
    order = list(replay.RECLAIM_TABLES)
    assert order.index("chat_messages") < order.index("chat_sessions")
    assert order.index("session_memory") < order.index("chat_sessions")
    # session_memory 没有 user_id 列：过滤列要落到 session_id
    assert replay._reclaim_filter_column({"session_id", "school_id", "stage"}) == "session_id"
    assert replay._reclaim_filter_column({"user_id", "session_id"}) == "user_id"
    assert replay._reclaim_filter_column({"id"}) is None


def test_synthetic_phone_is_e164_safe_and_run_unique():
    """恒 ≤15 位、一次运行内按序号必不重号、跨运行不共用时间桶。"""
    long_run_id = "r" * 80  # 旧公式把 run_id 直接拼进号码，会超长；现在只进哈希
    phones = [replay.synthetic_phone(index, long_run_id) for index in range(1, 10)]
    assert all(len(p.lstrip("+")) <= 15 for p in phones)
    assert all(p.startswith("+86") for p in phones)
    assert len(set(phones)) == len(phones), "同一次运行内手机号不得碰撞"
    # 与另一次「同一秒内」的运行比较：纳秒时钟 + 哈希，不再是 27.8h 的取模桶
    others = [replay.synthetic_phone(index, "another-run") for index in range(1, 10)]
    assert set(others).isdisjoint(phones)


def test_new_issue_primary_score_reports_without_gating():
    """「新问题为主」只出数：没有阈值键，进不了门禁。"""
    none_judged = metrics.new_issue_primary_score([])
    assert none_judged["new_issue_primary"] is None and none_judged["judged"] == 0
    verdicts = [{"score": 1.0}, {"score": 0.2}]
    scored = metrics.new_issue_primary_score(verdicts)
    assert scored["new_issue_primary"] == 0.6
    assert scored["low"] == 1
    # 门禁的阈值键集合保持不变：new_issue 不在门禁里
    for layer_keys in gate.THRESHOLD_SPEC.values():
        for field, _direction in layer_keys.values():
            assert field != "new_issue_primary"


def test_gate_hard_failure_keeps_layer_failure_detail():
    """红线硬失败时，reason 仍保留各层阈值失败明细（不再是只有红线一行）。"""
    filled = {"retrieval": {"recall_at3_min": 0.7},
              "memory": {"hallucination_rate_max": 0.1, "six_slot_coverage_min": 0.8},
              "replies": {"faithfulness_min": 0.8}}
    bad = {"retrieval": {"recall_at3": 0.2},
           "memory": {"hallucination_rate": 0.5, "six_slot_coverage": 0.3},
           "replies": {"faithfulness": 0.4}}
    result = gate.evaluate(filled, bad, redline_hits=2)
    assert result["gate"] == gate.STATE_FAIL
    assert "redline_hits=2" in result["reason"]
    assert "recall_at3=0.2 < 0.7" in result["reason"], "层失败明细不能被红线行挤掉"


def test_non_numeric_threshold_logs_reason_code(caplog):
    """非数值阈值按未填处理，但必须留一条原因码 warn（不落值内容）。"""
    import logging

    import yaml

    path = Path(tempfile.gettempdir()) / "eval_p7_thresholds_nonnumeric.yaml"
    payload = {
        "version": 1, "status": "test",
        "thresholds": {"retrieval": {"recall_at3_min": ">=0.7"},
                       "memory": {"hallucination_rate_max": None,
                                  "six_slot_coverage_min": "  "},
                       "replies": {"faithfulness_min": ""}},
    }
    path.write_text(yaml.safe_dump(payload), encoding="utf-8")
    try:
        with caplog.at_level(logging.WARNING, logger="evals.gate"):
            loaded = gate.load_thresholds(path)
        assert loaded["retrieval"]["recall_at3_min"] is None, "非数值只能按未填处理"
        codes = [rec.getMessage() for rec in caplog.records
                 if "threshold_value_ignored_non_numeric" in rec.getMessage()]
        assert codes, "必须留下 threshold_value_ignored_non_numeric 原因码"
        assert all(">=0.7" not in message for message in codes), "warn 不落值内容"
        assert any("recall_at3_min" in message for message in codes)
    finally:
        path.unlink(missing_ok=True)


def test_run_case_records_the_commit_skip_reason_it_is_given():
    """无提交驱动时，产物里的 skipped_reason 必须区分「树没有管线」和「flag 强制」。"""

    class _StubClient:
        """The three calls run_session makes, without any HTTP."""

        def admit_session(self, headers):
            return "sess_1"

        def durable_state(self, session_id):
            return {}

        def ask_brain(self, text, session_id, parent_user_id):
            return {"reply": "好的，我在听。", "citations": {}, "latency_ms": 1, "error": ""}

        def facts_document(self, session_id):
            return ""

    case = {"id": "c1", "facts": {}, "session_1": [{"text": "你好", "kind": "normal"}],
            "commit_between": True}
    record_flag = replay.run_case(case, client=_StubClient(),  # type: ignore[arg-type]
                                  parent={"user_id": "u1", "headers": {}},
                                  commit_driver=None,
                                  commit_skip_reason="commit_skipped_by_flag")
    assert record_flag["commit"]["skipped_reason"] == "commit_skipped_by_flag"
    record_baseline = replay.run_case(case, client=_StubClient(),  # type: ignore[arg-type]
                                      parent={"user_id": "u1", "headers": {}},
                                      commit_driver=None)
    assert record_baseline["commit"]["skipped_reason"] == "no_commit_pipeline_in_target_tree"


def test_typo_variant_stage_move_is_counted_as_stage_misled():
    """错字轮把阶段带跑也要计入 stage_misled（与同音字/跑偏轮同口径）。"""
    turn = {"session": 1, "index": 1, "kind": "typo", "reply": "好的。",
            "answered_slots": [], "expect_no_ask": [],
            "stage_before": "stage_1_empathy", "stage_after": "stage_2_probe"}
    counts = metrics.four_failure_counts([turn])
    assert counts["stage_misled"] == 1


# ---------------------------------------------------------------------------
# OV-P3 probe-side metrics + deterministic decision rules (plan 3.2 / 设计 6)
# ---------------------------------------------------------------------------

GOLDEN_MINI = [
    {"id": "q1", "category": "日常沟通", "expected": {"books": ["iy-ignore"]}},
    {"id": "q2", "category": "情绪调节", "expected": {"books": ["the-whole-brain-child"]}},
    {"id": "q3", "category": "爆脾气孩子", "expected": {"books": ["the-explosive-child-6e"]}},
]


def _uri(slug: str) -> str:
    return f"viking://resources/parenting-books/{slug}/section.md"


def test_recall_at_k_matches_any_of_within_first_k():
    rows = [
        {"id": "q1", "top_uris": [_uri("how-to-talk-so-kids-will-listen"), _uri("iy-ignore")]},
        {"id": "q2", "top_uris": [_uri("no-drama-discipline")]},
        {"id": "q3", "top_uris": [_uri("the-explosive-child-6e")]},
    ]
    assert metrics.recall_at_k(GOLDEN_MINI, rows, 1)["recall_at_k"] == round(1 / 3, 4)
    assert metrics.recall_at_k(GOLDEN_MINI, rows, 2)["recall_at_k"] == round(2 / 3, 4)
    # the existing recall_at3口径 is untouched and still reads the same rows
    assert metrics.recall_at3(GOLDEN_MINI, rows)["recall_at3"] == round(2 / 3, 4)
    assert metrics.recall_at_k(GOLDEN_MINI, rows, 3)["hits"] == \
        metrics.recall_at3(GOLDEN_MINI, rows)["hits"]


def test_context_budget_stats_percentiles():
    rows = [{"context_chars": c, "latency_ms": l}
            for c, l in zip([100, 200, 300, 400, 500], [10, 20, 30, 40, -1])]
    stats = metrics.context_budget_stats(rows)
    assert stats["context_chars"] == {"p50": 300, "p95": 500, "max": 500}
    assert stats["latency_ms"]["max"] == 40, "失败的问（latency<0）不进延迟分布"
    assert stats["questions"] == 5


def test_zero_recall_book_first_entry_positions():
    by_k = {
        1: [{"id": "q1", "top_uris": [_uri("iy-ignore")]},
            {"id": "q2", "top_uris": [_uri("no-drama-discipline")]},
            {"id": "q3", "top_uris": [_uri("no-drama-discipline")]}],
        3: [{"id": "q1", "top_uris": [_uri("iy-ignore")]},
            {"id": "q2", "top_uris": [_uri("the-whole-brain-child")]},
            {"id": "q3", "top_uris": [_uri("iy-tangible-rewards"), _uri("iy-ignore"),
                                      _uri("the-explosive-child-6e")]}],
    }
    firsts = metrics.zero_recall_book_first_entry(GOLDEN_MINI, by_k)
    assert firsts["iy-ignore"] == "K=1"
    assert firsts["the-whole-brain-child"] == "K=3"
    assert firsts["the-explosive-child-6e"] == "K=3"
    missing = metrics.zero_recall_book_first_entry(GOLDEN_MINI, {1: by_k[1]})
    assert missing["the-explosive-child-6e"] == "never"


def test_citation_judge_scores_distribution():
    empty = metrics.citation_judge_scores([])
    assert empty["citation_relevance"] is None and empty["judged"] == 0
    verdicts = [{"score": 1.0}, {"score": 0.5}, {"score": 0.0}, {"score": 1.0}]
    summary = metrics.citation_judge_scores(verdicts)
    assert summary["citation_relevance"] == 0.625
    assert (summary["answers"], summary["related"], summary["irrelevant"]) == (2, 1, 1)


def _curve(pairs: dict[int, float]) -> dict[int, dict]:
    return {k: {"recall_at_k": v, "hits": round(v * 22), "total": 22} for k, v in pairs.items()}


def _budget(k: int, *, p50: int = 1000, p95: int = 500) -> dict:
    return {k: {"context_chars": {"p50": p50, "p95": p50, "max": p50},
                "latency_ms": {"p50": p50, "p95": p95, "max": p95}}}


def test_decide_k_picks_smallest_k_with_max_recall():
    curve = _curve({3: 0.85, 4: 0.90, 5: 0.90})
    verdict = metrics.decide_k_final(curve, {**_budget(3), **_budget(4), **_budget(5)})
    assert verdict["k"] == 4, "K=5 与 K=4 同分时应取更小的 K"


def test_decide_k_pulls_back_when_gain_is_under_half_a_question():
    curve = _curve({3: 0.86, 4: 0.87, 5: 0.90})
    verdict = metrics.decide_k_final(curve, {**_budget(3), **_budget(4), **_budget(5)})
    assert verdict["k"] == 5, "K=4 净增 0.01 < 0.02 回退后，K=5 净增 0.03 达标"
    curve2 = _curve({3: 0.86, 4: 0.87, 5: 0.875})
    verdict2 = metrics.decide_k_final(curve2, {**_budget(3), **_budget(4), **_budget(5)})
    assert verdict2["k"] == 3, "两步净增都不足半问时回退到 K=3"
    assert [p["from"] for p in verdict2["pullbacks"]] == [5, 4]  # 回退按发生顺序记录


def test_decide_k_hard_filter_excludes_over_budget_k():
    curve = _curve({3: 0.85, 4: 0.90, 5: 0.95})
    budget = {**_budget(3), **_budget(4),
              **_budget(5, p50=3000, p95=1100)}
    verdict = metrics.decide_k_final(curve, budget)
    assert verdict["k"] == 4
    assert verdict["rejected"][0]["k"] == 5
    assert any("context_p50" in r for r in verdict["rejected"][0]["reasons"])
    assert any("latency_p95" in r for r in verdict["rejected"][0]["reasons"])


def test_decide_k_judge_drop_pulls_back():
    curve = _curve({3: 0.80, 4: 0.90})
    verdict = metrics.decide_k_final(curve, {**_budget(3), **_budget(4)},
                                     judge_by_k={3: 0.90, 4: 0.86})
    assert verdict["k"] == 3, "裁判分下降 0.04 ≥ 0.03 时 K=4 必须回退"


def test_decide_bias_table_rows_fire_in_order():
    """pin 轴（行1-2）与 boost 轴（行3-4）独立成判，行5 全关是一票否决覆盖。"""
    bar = metrics.RECALL_AT3_MIN
    matrix = {"M0_baseline": {"recall_at3": 0.80, "judge": 0.80},
              "M1_pin1": {"recall_at3": bar, "judge": 0.80},
              "M2_no_pin": {"recall_at3": bar + 0.02, "judge": 0.80}}
    assert metrics.decide_bias_change(matrix)["rule"] == "R1_pin1+keep_boost_on"
    matrix["M1_pin1"]["recall_at3"] = 0.70
    assert metrics.decide_bias_change(matrix)["rule"] == "R2_no_pin+keep_boost_on"
    matrix3 = {"M0_baseline": {"recall_at3": 0.90, "judge": 0.80},
               "M1_pin1": {"recall_at3": 0.90, "judge": 0.80},
               "M2_no_pin": {"recall_at3": 0.90, "judge": 0.80},
               "M4_no_boost": {"recall_at3": 0.89, "judge": 0.80,
                               "latency_p50_delta_ms": 120}}
    assert metrics.decide_bias_change(matrix3)["rule"] == "R1_pin1+R3_boost_off"
    matrix4 = dict(matrix3, M4_no_boost={"recall_at3": 0.90, "judge": 0.80,
                                         "latency_p50_delta_ms": 10})
    assert metrics.decide_bias_change(matrix4, {"M0_baseline": 5, "M4_no_boost": 3})["rule"] \
        == "R1_pin1+R4_boost_gated"
    matrix5 = {"M0_baseline": {"recall_at3": 0.70, "judge": 0.80},
               "M1_pin1": {"recall_at3": 0.70, "judge": 0.80},
               "M2_no_pin": {"recall_at3": 0.75, "judge": 0.80},
               "M5_all_off": {"recall_at3": bar, "judge": 0.80}}
    assert metrics.decide_bias_change(matrix5)["rule"] == "R5_all_off"
    # R0: M1 达标但裁判分较 M0 掉 0.05（R1 假），M2 又没反超 0.09（R2 假）→ 两轴都维持现状
    assert metrics.decide_bias_change({
        "M0_baseline": {"recall_at3": bar, "judge": 0.90},
        "M1_pin1": {"recall_at3": bar, "judge": 0.85},
        "M2_no_pin": {"recall_at3": bar - 0.05, "judge": 0.90}})["rule"] == "R0_keep_baseline"


def test_sweep_runs_offline_against_a_stub_tree(tmp_path, monkeypatch):
    """The sweep machinery works end-to-end without any network: a stub tree
    answers the golden set, the re-selection and the decision all run locally."""
    import json
    import types

    import evals.retrieval_probe as rp

    golden_path = tmp_path / "golden.yaml"
    golden_path.write_text(yaml.safe_dump({
        "version": 1, "matching": "any_of",
        "questions": [
            {"id": "q1", "category": "c", "question": "问题一怎么解决？",
             "expected": {"books": ["iy-ignore"]}},
            {"id": "q2", "category": "c", "question": "问题二怎么办？",
             "expected": {"books": ["the-whole-brain-child"]}},
        ]}), encoding="utf-8")

    stub = types.ModuleType("stub_knowledge")
    seen_knobs: list[tuple[int, bool, bool]] = []

    async def _drill_hit(hit, deadline=None, loop=None, context_limit=None):
        return "正文足够长，可以通过实质门槛。" * 5, "L2", "节"

    async def retrieve_context_deep(question, channel="text", rewritten=False, *,
                              stage="", ov_gateway_base="", ov_base="", ov_key="",
                              kb_fallback_mode="local", core_base="",
                              whitelist_uris=None, latency_log="",
                              dr_minna_pin_slots=None, prioritize_dr_minna=None,
                              enable_dr_minna_boost=None):
        assert stage == "stage_4_advice"
        seen_knobs.append((dr_minna_pin_slots, prioritize_dr_minna,
                           enable_dr_minna_boost))
        from minna.brain.knowledge import RetrievalResult
        hit = "iy-ignore" if "一" in question else "the-whole-brain-child"
        return RetrievalResult(
            context_text="【知识库参考】\n- " + "足够长的正文内容。" * 20,
            citations=[{"title": "书", "section": "节", "excerpt": "摘", "depth": "L2",
                        "is_dr_minna": False}],
            latency_ms=12, dr_minna_hit=False, depths_used=["L2"], rewritten_query=False)

    def _select_slots(dr_hits, rest_hits, max_slots=3, dr_pin_slots=2, prioritize=True):
        # one candidate per question; the fill mirrors the production rules
        return rest_hits[:max_slots]

    stub._drill_hit = _drill_hit
    stub.retrieve_context_deep = retrieve_context_deep
    stub._select_slots = _select_slots
    stub.EVAL_DR_MINNA_PIN_SLOTS_ENV = "MINNA_EVAL_DR_MINNA_PIN_SLOTS"
    stub.EVAL_PRIORITIZE_DR_MINNA_ENV = "MINNA_EVAL_PRIORITIZE_DR_MINNA"
    stub.EVAL_ENABLE_DR_MINNA_BOOST_ENV = "MINNA_EVAL_ENABLE_DR_MINNA_BOOST"

    original_probe_one = rp._probe_one

    async def stub_probe_one(knowledge, question, gateway_base, selfhost_base,
                             internal_token, knobs=None):
        row = await original_probe_one(stub, question, gateway_base, selfhost_base,
                                       internal_token, knobs)
        hit = "iy-ignore" if "一" in question else "the-whole-brain-child"
        row["top_uris"] = [_uri(hit)]
        return row

    monkeypatch.setattr(rp, "_import_tree_knowledge", lambda path: stub)
    monkeypatch.setattr(rp, "_probe_one", stub_probe_one)

    payload = rp.run_sweep(golden_path, None, "http://127.0.0.1:1", "", ks=[1, 3],
                           ablate=True, phase="unit-test", account="dr-minna-eval")
    assert payload["ablation_effective"] is True
    assert len(payload["configs"]) == 6
    m0 = payload["configs"]["M0_baseline"]
    assert m0["curve"]["3"]["hits"] == 2 and m0["curve"]["1"]["hits"] == 2
    assert m0["budget"]["3"]["context_chars"]["p50"] > 0
    decision = payload["decision"]
    assert decision["k"]["k"] in (3, 4, 5)
    md = rp.write_sweep_md(payload, tmp_path / "retrieval_sweep.md")
    text = md.read_text(encoding="utf-8")
    assert "Recall@K" in text and "消融矩阵" in text and "拍板" in text
    # no raw question text may leak into the artifacts
    assert "问题一" not in text
    json_path = tmp_path / "sweep.json"
    json_path.write_text(json.dumps(payload, ensure_ascii=False, default=str), encoding="utf-8")
    assert "问题一" not in json_path.read_text(encoding="utf-8")
    for name in ("M1_pin1", "M5_all_off"):
        assert payload["configs"][name]["knobs"]["pin"] == (1 if name == "M1_pin1" else 0)
    # the knob arguments really reached the tree's deep entry point (per config)
    assert (1, True, True) in seen_knobs and (0, False, False) in seen_knobs


def test_reselect_at_k_produces_real_tables_for_ablation_configs():
    """Review 阻断回归钉（p3-independent-review）：capture wrapper 曾以 ``(*args,
    **kwargs)`` 遮蔽 ``_select_slots`` 的真实签名，``_reselect_at_k`` 的
    ``inspect.signature`` 探测恒失败——除 pin=2/prioritize=True（M0/M4）外的全部
    消融配置重选返回空表，sweep 静默回退实跑 top-3 冒充 @5/@8。修复后
    pin=1/0、prioritize=False 必须产出非空且符合生产选席规则的表。"""
    import types

    import evals.retrieval_probe as rp

    calls: list[tuple[int, int, bool]] = []

    def _select_slots(dr_hits, rest_hits, max_slots=3, dr_pin_slots=2, prioritize=True):
        # knowledge._select_slots 生产规则的忠实最小镜像（去重 / 钉扎 / 优先），
        # 返回 hit dict 列表——与生产一致，wrapper 捕获按 h.get("uri") 取值
        calls.append((max_slots, dr_pin_slots, prioritize))
        selected: list[dict] = []
        taken: set[str] = set()

        def take(hits, cap):
            for h in hits:
                if len(selected) >= cap or len(selected) >= max_slots:
                    break
                uri = str(h.get("uri") or "")
                if not uri or uri in taken:
                    continue
                taken.add(uri)
                selected.append(h)

        if not prioritize:
            take(rest_hits, max_slots)
            return selected
        if dr_pin_slots > 0:
            take(dr_hits, dr_pin_slots)
            take(rest_hits, max_slots)
        else:
            take(dr_hits + rest_hits, max_slots)
        return selected

    stub = types.ModuleType("stub_knowledge_reselect")
    stub._select_slots = _select_slots
    assert rp._install_select_capture(stub) is True
    # the wrapper must not shadow the real signature any more
    assert "dr_pin_slots" in __import__("inspect").signature(stub._select_slots).parameters

    dr_hits = [{"uri": f"viking://resources/dr#{i}"} for i in range(4)]
    rest_hits = [{"uri": f"viking://resources/rest#{i}"} for i in range(6)]

    def _capture(pin: int, prioritize: bool) -> None:
        rp._SELECT_CAPTURE.clear()
        rp._SELECT_CAPTURE.update({
            "args": (dr_hits, rest_hits),
            "kwargs": {"max_slots": 3, "dr_pin_slots": pin, "prioritize": prioritize},
            "selected": [],
        })

    # M1（pin=1）：@5/@8 非空，第一席来自钉扎，其余按序补齐
    _capture(1, True)
    out5 = rp._reselect_at_k(stub, 5, {"pin": 1, "prioritize": True, "boost": 1})
    assert out5 == ["viking://resources/dr#0"] + [f"viking://resources/rest#{i}" for i in range(4)]
    out8 = rp._reselect_at_k(stub, 8, {"pin": 1, "prioritize": True, "boost": 1})
    # 生产规则：钉 1 席后只从 rest 补满到 K——1 + 6(rest 全部) = 7，dr 余量不补位
    assert len(out8) == 7 and out8[0] == "viking://resources/dr#0"
    assert "dr#1" not in out8 and "dr#2" not in out8

    # M2（pin=0）：无保留席，但 dr 自然命中仍领先
    _capture(0, True)
    out5_no_pin = rp._reselect_at_k(stub, 5, {"pin": 0, "prioritize": True, "boost": 1})
    assert out5_no_pin[:2] == ["viking://resources/dr#0", "viking://resources/dr#1"]
    assert len(out5_no_pin) == 5

    # M3/M5（prioritize=False）：纯搜索序，dr 不再占位
    _capture(0, False)
    out5_no_prior = rp._reselect_at_k(stub, 5, {"pin": 0, "prioritize": False, "boost": 1})
    assert out5_no_prior == [f"viking://resources/rest#{i}" for i in range(5)]

    # 每次重选都把 K 传成 max_slots、把配置旋钮真实传进选席函数
    assert (5, 1, True) in calls and (8, 1, True) in calls
    assert (5, 0, True) in calls and (5, 0, False) in calls


def test_sweep_md_marks_fallback_truncation_cells_and_budget_caveat(tmp_path):
    """重选退化的配置在 Step 3 表里必须带 \\* 标记与更正注记（勿作复议依据），
    Step 2 预算表必须带「@3 宽度复制」口径警示，拍板 K>3 必须带复议警示；
    重选真实的 M0 不得被误标。"""
    import evals.retrieval_probe as rp

    rows_m0 = [{"id": f"q{i}", "top_uris_by_k": {str(k): [f"u{i}-{k}"] for k in (3, 5, 8)}}
               for i in range(2)]
    rows_m1 = [{"id": f"q{i}", "top_uris_by_k": {str(k): [] for k in (3, 5, 8)}}
               for i in range(2)]
    cfg = {"recall_at3": 0.5, "judge": {"citation_relevance": 0.6, "judged": 2,
                                        "answers": 1, "related": 1, "irrelevant": 0},
           "dr_related_hits": 0,
           "curve": {str(k): {"recall_at_k": 0.5, "hits": 1, "total": 2} for k in (3, 5, 8)},
           "budget": {str(k): {"context_chars": {"p50": 2198, "p95": 2362, "max": 2378},
                               "latency_ms": {"p50": 205, "p95": 467, "max": 556}}
                      for k in (3, 5, 8)}}
    payload = {
        "phase": "unit-test", "generated_at": "2026-12-12T00:00:00",
        "tree_minna_core": "/tmp/tree", "gateway_base": "http://127.0.0.1:1",
        "account": "dr-minna-eval", "questions": 2, "ks": [3, 5, 8],
        "ablation_effective": True, "knobs_supported": True, "judge_available": False,
        "configs": {"M0_baseline": {**cfg, "knobs": {"pin": 2, "prioritize": True, "boost": 1}},
                    "M1_pin1": {**cfg, "knobs": {"pin": 1, "prioritize": True, "boost": 1}}},
        "_rows_by_config": {"M0_baseline": rows_m0, "M1_pin1": rows_m1},
        "decision": {"reference_config": "M0_baseline",
                     "k": {"k": 4, "rule": "unit", "eligible": [3, 4, 5],
                           "rejected": [], "pullbacks": []},
                     "bias": {"rule": "R0_keep_baseline", "change": "n/a", "keep": {}},
                     "recall_at3_bar": 0.85},
    }
    md = rp.write_sweep_md(payload, tmp_path / "sweep.md").read_text(encoding="utf-8")
    # M1 判5/判8 被标星，M0 与所有判3 不标
    assert "| 1\\* |" in md and "判 5" in md
    assert md.count("\\*") >= 2
    assert "top-3 截断数冒充" in md and "不得用作 K=4" in md
    assert "M1_pin1 判5（重选覆盖 0/2" in md and "M1_pin1 判8（重选覆盖 0/2" in md
    assert "M0_baseline 判" not in md
    # Step 2 预算口径警示：@3 宽度复制 + K=4 折算超红线
    assert "@3 宽度复制" in md or "宽度在全部" in md
    assert "K=4 投放 ≈2931 字" in md  # 2198/3*4
    # 拍板处的 K=4 复议警示
    assert "K=4 复议警示" in md and "真实 K=4 投放宽度未实测" in md
