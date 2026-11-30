"""Domain 5 standalone tests: Opt-In Action Plans, Return Greeting & Session Reports.

Covers the Spec 06 mandatory test plan (T-06-01 ~ T-06-04) plus the shared
test disciplines from Spec 00: 403 consent redline, zero-raw-transcript
privacy redline, dual-mode local adapter, and Dr Minna style validation.
"""
from __future__ import annotations

import pytest

from minna.brain.prompts import (
    RETURN_GREETING_TEMPLATE,
    build_return_visit_system_context,
    validate_style,
)
from minna.shared.store import default_store
from minna.worker.report_gen import (
    LocalReportBackend,
    ReportJob,
    compose_report,
    job_queue,
    reset_worker_state,
    run_pending_jobs,
)
from tests.conftest import login_and_consent


@pytest.fixture(autouse=True)
def reset_report_queue():
    reset_worker_state()
    yield
    reset_worker_state()


def _save_plan(client, headers, session_id="ses_1", title="起床小游戏", opt_in=True):
    return client.post(
        "/api/v1/plans",
        json={
            "session_id": session_id,
            "title": title,
            "detail": "猜动物叫声",
            "opt_in_confirmed": opt_in,
        },
        headers=headers,
    )


def _admit_text_session(client, headers) -> str:
    res = client.post(
        "/api/v1/sessions/admit",
        json={"mode": "text"},
        headers=headers,
    )
    assert res.status_code == 200
    return res.json()["session_id"]


def test_declined_opt_in_writes_nothing(client):
    """T-06-01: a declined opt-in must leave zero rows behind."""
    _, headers = login_and_consent(client)

    declined = _save_plan(client, headers, opt_in=False)
    assert declined.status_code == 200
    assert declined.json()["saved"] is False
    assert declined.json()["reason"] == "opt_in_not_confirmed"
    # Redline: store is untouched.
    assert default_store.action_plans == {}
    assert client.get("/api/v1/plans", headers=headers).json()["plans"] == []
    greeting = client.get("/api/v1/plans/return-greeting", headers=headers).json()
    assert greeting["has_saved_plan"] is False
    assert greeting["greeting_zh"] is None


def test_confirmed_opt_in_drives_return_greeting(client):
    """T-06-02: a confirmed plan powers the next-visit opening line."""
    _, headers = login_and_consent(client)

    saved = _save_plan(client, headers, opt_in=True)
    assert saved.status_code == 200
    body = saved.json()
    assert body["saved"] is True
    assert body["plan"]["opt_in_confirmed"] is True

    plans = client.get("/api/v1/plans", headers=headers).json()["plans"]
    assert len(plans) == 1

    greeting = client.get("/api/v1/plans/return-greeting", headers=headers).json()
    assert greeting["has_saved_plan"] is True
    assert "起床小游戏" in greeting["greeting_zh"]
    assert greeting["greeting_zh"] == RETURN_GREETING_TEMPLATE.format(plan_title="起床小游戏")
    # Brain injection context travels with the greeting for the orchestrator.
    assert "起床小游戏" in greeting["brain_context"]
    assert "回访接续" in greeting["brain_context"]


def test_edit_and_delete_plan_clears_greeting(client):
    """T-06-03: PATCH then DELETE; afterwards no greeting is offered."""
    _, headers = login_and_consent(client)

    plan_id = _save_plan(client, headers, opt_in=True).json()["plan"]["id"]

    patched = client.patch(
        f"/api/v1/plans/{plan_id}",
        json={"title": "睡前深呼吸"},
        headers=headers,
    )
    assert patched.status_code == 200
    assert patched.json()["plan"]["title"] == "睡前深呼吸"

    greeting_mid = client.get("/api/v1/plans/return-greeting", headers=headers).json()
    assert "睡前深呼吸" in greeting_mid["greeting_zh"]

    deleted = client.delete(f"/api/v1/plans/{plan_id}", headers=headers)
    assert deleted.status_code == 200
    assert deleted.json()["deleted"] is True

    # Soft delete: hidden from the list, gone from the greeting, still auditable.
    assert client.get("/api/v1/plans", headers=headers).json()["plans"] == []
    greeting = client.get("/api/v1/plans/return-greeting", headers=headers).json()
    assert greeting["has_saved_plan"] is False
    assert default_store.action_plans[plan_id]["status"] == "deleted"

    # Editing a deleted plan must 404 instead of resurrecting it.
    assert (
        client.patch(f"/api/v1/plans/{plan_id}", json={"title": "x"}, headers=headers).status_code
        == 404
    )


def test_session_report_with_style_check(client):
    """T-06-04: post-session report returns structured summary + style check."""
    _, headers = login_and_consent(client)
    session_id = _admit_text_session(client, headers)

    created = client.post(f"/api/v1/sessions/{session_id}/report", headers=headers)
    assert created.status_code == 200
    report = created.json()
    assert report["status"] == "ready"
    assert report["style_check_passed"] is True
    assert report["summary"]["core_concern_zh"]
    assert report["summary"]["empathy_affirmation_zh"]
    assert report["summary"]["next_step_zh"]

    # GET returns the same stored report (idempotent query path).
    fetched = client.get(f"/api/v1/sessions/{session_id}/report", headers=headers)
    assert fetched.status_code == 200
    assert fetched.json()["report_id"] == report["report_id"]

    # POST again is idempotent — no duplicate report rows.
    again = client.post(f"/api/v1/sessions/{session_id}/report", headers=headers).json()
    assert again["already_generated"] is True
    assert again["report_id"] == report["report_id"]

    # History listing exposes the report for MyPlanPage.
    history = client.get("/api/v1/reports", headers=headers).json()["reports"]
    assert [r["report_id"] for r in history] == [report["report_id"]]


def test_report_requires_own_session(client):
    _, headers = login_and_consent(client)
    missing = client.post("/api/v1/sessions/ses_never_admitted/report", headers=headers)
    assert missing.status_code == 404
    assert missing.json()["detail"]["code"] == "SESSION_NOT_FOUND"

    fetched_missing = client.get("/api/v1/sessions/ses_never_admitted/report", headers=headers)
    assert fetched_missing.status_code == 404


def test_report_job_payload_never_carries_raw_transcript(client):
    """Privacy redline: queue payloads and reports contain no raw utterance text."""
    _, headers = login_and_consent(client)
    session_id = _admit_text_session(client, headers)

    secret = "我儿子小明昨晚发脾气摔东西还骂人"
    default_store.chat_messages.append(
        {"session_id": session_id, "role": "user", "content": secret}
    )

    report = client.post(f"/api/v1/sessions/{session_id}/report", headers=headers).json()
    report_blob = str(report)
    assert secret not in report_blob
    for job in job_queue.jobs():
        assert secret not in str(job.payload())


def test_plans_endpoints_require_consent(client):
    """Redline: plan endpoints stay 403 until the consent gate is accepted."""
    _, headers = login_and_consent(client, accept_consent=False)
    res = _save_plan(client, headers, opt_in=True)
    assert res.status_code == 403
    assert res.json()["detail"]["code"] == "CONSENT_REQUIRED"
    assert default_store.action_plans == {}
    assert client.get("/api/v1/plans/return-greeting", headers=headers).status_code == 403


def test_report_with_plan_links_return_greeting(client):
    """Report + confirmed plan -> report carries the continuation greeting."""
    _, headers = login_and_consent(client)
    session_id = _admit_text_session(client, headers)
    _save_plan(client, headers, session_id=session_id, opt_in=True)

    report = client.post(f"/api/v1/sessions/{session_id}/report", headers=headers).json()
    assert report["return_greeting_zh"] is not None
    assert "起床小游戏" in report["return_greeting_zh"]


# --- Dr Minna style validator (brain/prompts.py) ---


def test_style_validator_passes_empathy_first_spoken_answer():
    answer = (
        "听起来这几天你真的很辛苦，愿意先聊孩子的睡眠已经很不容易了。"
        "昨晚睡前他大概花了多久才安静下来？"
    )
    result = validate_style(answer)
    assert result["passed"] is True, result
    assert result["details"]["question_count"] == 1
    assert result["details"]["empathy_in_first_sentence"] is True


def test_style_validator_blocks_blacklist_claims():
    for text in (
        "听起来很不容易。我已经报警处理了。",  # variant: 已经报警
        "你放心，这个方法保证治好。",
        "每天服用5毫克就可以。",
        "听起来辛苦了，我是周博士，听我的。",
        "放心，肯定治好，包治百病。",  # variant: 包治/肯定治好
    ):
        result = validate_style(text)
        assert result["passed"] is False
        assert "blacklisted_claim" in result["violations"]


def test_style_validator_blocks_diagnosis_and_labels():
    diagnosis = validate_style("孩子这种情况就是多动，吃点药就能控制。")
    assert diagnosis["passed"] is False
    assert "medical_diagnosis" in diagnosis["violations"]

    labeling = validate_style("听起来辛苦了。他就是个玻璃心的熊孩子。")
    assert labeling["passed"] is False
    assert "labeling_child" in labeling["violations"]


def test_style_validator_blocks_empathy_late_and_extra_questions():
    late_empathy = validate_style("他晚上几点睡的？听起来你挺辛苦的。")
    assert late_empathy["passed"] is False
    assert "empathy_not_first" in late_empathy["violations"]

    two_questions = validate_style("听起来辛苦了。他几点睡？早上几点起？")
    assert two_questions["passed"] is False
    assert "too_many_questions" in two_questions["violations"]


def test_style_validator_blocks_overlong_answer():
    filler = "听起来真的很辛苦，你已经做得很好了。" + "我们慢慢来一起想办法。" * 20
    assert len(filler) > 200
    result = validate_style(filler)
    assert result["passed"] is False
    assert "too_long" in result["violations"]


def test_return_visit_system_context_injection():
    context = build_return_visit_system_context("起床小游戏", "猜动物叫声")
    assert "起床小游戏" in context
    assert "猜动物叫声" in context
    assert RETURN_GREETING_TEMPLATE.format(plan_title="起床小游戏") in context


# --- Worker dual-mode behaviour ---


def _make_job(**overrides) -> ReportJob:
    base = dict(
        job_id="job_test_1",
        session_id="ses_r1",
        user_id="usr_1",
        school_id="sz_pilot",
        duration_seconds=180,
        message_count=8,
        topic_hints=["起床小游戏"],
        plan_title="起床小游戏",
    )
    base.update(overrides)
    return ReportJob(**base)


def test_local_backend_composes_style_checked_report():
    report = compose_report(_make_job(), backend=LocalReportBackend())
    assert report["status"] == "ready"
    assert report["style_check_passed"] is True
    assert "起床小游戏" in report["return_greeting_zh"]
    assert report["generated_by"] == "local_template"


def test_queue_drains_jobs_in_order_and_marks_done():
    job_queue.enqueue(_make_job(job_id="job_a", session_id="ses_a"))
    job_queue.enqueue(_make_job(job_id="job_b", session_id="ses_b", plan_title=None))
    assert job_queue.pending_count() == 2

    processed = run_pending_jobs()
    assert processed == ["job_a", "job_b"]
    assert job_queue.pending_count() == 0
    assert all(j.status == "done" for j in job_queue.jobs())
    assert all(j.report and j.report["status"] == "ready" for j in job_queue.jobs())


def test_llm_backend_failure_falls_back_to_local(monkeypatch):
    """Dual-mode discipline: external LLM unavailable -> deterministic local copy."""

    class ExplodingBackend:
        def generate(self, job):
            raise RuntimeError("dashscope_down")

    report = compose_report(_make_job(), backend=ExplodingBackend())
    assert report["generated_by"] == "local_template"
    assert report["style_check_passed"] is True
    assert report["summary"]["core_concern_zh"]
