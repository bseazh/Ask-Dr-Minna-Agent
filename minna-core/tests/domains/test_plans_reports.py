"""Domain 5 tests (Spec 06): Opt-In Action Plans, Return Greeting, Async
Session Reports and the Dr Minna style gate.

Layout:
- T-06-01..T-06-04 run on the in-memory store first (Wave 0 behaviour kept).
- Every style rule has a positive and a negative case (rule matrix).
- ``pg_*`` cases flip ``MINNA_STORE_BACKEND=postgres`` and exercise the same
  contracts against the real ``minna_dev`` tables (skipped when PostgreSQL is
  unreachable), mirroring the trigger-disable teardown of ``test_auth_consent``.
"""
from __future__ import annotations

import uuid

import pytest
from sqlalchemy import text

from minna.brain import prompts
from minna.db.session import get_engine, get_session_factory
from minna.shared.contracts import RETURN_GREETING_TEMPLATE
from minna.worker import report_gen
from tests.conftest import login_and_consent
from tests.db_helpers import db_rows

FINAL_GREETING_FOR_WAKEUP_GAME = "今天你想接着聊上次的起床小游戏，还是有别的事更想先聊？"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _create_session(client, headers, mode: str = "audio_only") -> str:
    res = client.post("/api/v1/sessions/admit", json={"mode": mode}, headers=headers)
    assert res.status_code == 200, res.text
    return res.json()["session_id"]


def _save_plan(client, headers, title: str = "起床小游戏", detail: str = "猜动物叫声") -> dict:
    res = client.post(
        "/api/v1/plans",
        json={"session_id": "ses_1", "title": title, "detail": detail, "opt_in_confirmed": True},
        headers=headers,
    )
    assert res.status_code == 200, res.text
    assert res.json()["saved"] is True
    return res.json()["plan"]


# ---------------------------------------------------------------------------
# T-06-01: declined opt-in never writes (memory mode)
# ---------------------------------------------------------------------------


def test_t0601_declined_opt_in_returns_saved_false_and_writes_nothing(client):
    _, headers = login_and_consent(client)

    declined = client.post(
        "/api/v1/plans",
        json={"session_id": "ses_1", "title": "起床小游戏", "detail": "猜动物叫声", "opt_in_confirmed": False},
        headers=headers,
    )
    assert declined.status_code == 200
    assert declined.json() == {"saved": False, "reason": "opt_in_not_confirmed"}
    assert client.get("/api/v1/plans", headers=headers).json()["plans"] == []
    # Zero rows in ``action_plans`` as well, not just an empty list body.
    assert db_rows("action_plans") == []


# ---------------------------------------------------------------------------
# T-06-02: confirmed opt-in drives the finalised return greeting
# ---------------------------------------------------------------------------


def test_t0602_opt_in_saves_and_greeting_uses_final_template(client):
    _, headers = login_and_consent(client)

    plan = _save_plan(client, headers)
    assert plan["opt_in_confirmed"] is True
    assert plan["status"] == "active"

    greeting = client.get("/api/v1/plans/return-greeting", headers=headers).json()
    assert greeting["has_saved_plan"] is True
    assert greeting["greeting_zh"] == FINAL_GREETING_FOR_WAKEUP_GAME
    # The template is pinned verbatim by Spec 06 (contract + prompts re-export).
    assert RETURN_GREETING_TEMPLATE == "今天你想接着聊上次的{plan_title}，还是有别的事更想先聊？"
    assert prompts.RETURN_GREETING_TEMPLATE is RETURN_GREETING_TEMPLATE


def test_return_greeting_has_no_plan_for_first_time_parent(client):
    _, headers = login_and_consent(client, phone="+8613800130099")
    greeting = client.get("/api/v1/plans/return-greeting", headers=headers).json()
    assert greeting == {"has_saved_plan": False, "greeting_zh": None}


# ---------------------------------------------------------------------------
# T-06-03: edit then delete -> greeting invalidated immediately
# ---------------------------------------------------------------------------


def test_t0603_patch_then_delete_invalidates_return_greeting(client):
    _, headers = login_and_consent(client)
    plan = _save_plan(client, headers)

    patched = client.patch(
        f"/api/v1/plans/{plan['id']}", json={"title": "睡前讲故事"}, headers=headers
    )
    assert patched.status_code == 200
    assert patched.json()["plan"]["title"] == "睡前讲故事"
    greeting = client.get("/api/v1/plans/return-greeting", headers=headers).json()
    assert greeting["greeting_zh"] == "今天你想接着聊上次的睡前讲故事，还是有别的事更想先聊？"

    deleted = client.delete(f"/api/v1/plans/{plan['id']}", headers=headers)
    assert deleted.status_code == 200
    assert deleted.json()["deleted"] is True
    after = client.get("/api/v1/plans/return-greeting", headers=headers).json()
    assert after["has_saved_plan"] is False
    assert client.get("/api/v1/plans", headers=headers).json()["plans"] == []


def test_plan_endpoints_are_owner_scoped(client):
    _, owner = login_and_consent(client, phone="+8613800130011")
    _, stranger = login_and_consent(client, phone="+8613800130012")
    plan = _save_plan(client, owner)

    assert (
        client.patch(f"/api/v1/plans/{plan['id']}", json={"title": "偷改"}, headers=stranger).status_code
        == 404
    )
    assert (
        client.delete(f"/api/v1/plans/{plan['id']}", headers=stranger).status_code == 404
    )
    # Stranger still sees an empty list; the owner's plan is untouched.
    assert client.get("/api/v1/plans", headers=stranger).json()["plans"] == []
    assert client.get("/api/v1/plans", headers=owner).json()["plans"][0]["id"] == plan["id"]


# ---------------------------------------------------------------------------
# T-06-04 / FR-018: report is generated on the spot at hangup and returned
# ---------------------------------------------------------------------------


def _seed_transcript(client, headers, session_id: str) -> None:
    turns = [
        ("parent", "孩子早上不肯起床，每天都要催好几遍，我的电话是13812345678"),
        ("doctor", "我们先从早晨的第一件事聊起，把选择权交给孩子试试看。"),
    ]
    for role, content in turns:
        res = client.post(
            f"/api/v1/sessions/{session_id}/messages", json={"role": role, "content": content}, headers=headers
        )
        assert res.status_code == 200


def test_t0604_report_is_generated_at_hangup_with_style_verdict(client):
    _, headers = login_and_consent(client)
    sid = _create_session(client, headers)
    _seed_transcript(client, headers, sid)

    trigger = client.post(f"/api/v1/sessions/{sid}/report", headers=headers)
    assert trigger.status_code == 200
    body = trigger.json()
    # FR-018: no queue hop — the summary travels in the hangup response itself.
    assert body["queued"] is False
    assert body["report_status"] == "ready"
    assert body["report_id"]
    assert body["summary_zh"]
    for field in ("core_concern", "empathy_affirmation", "next_step_try"):
        assert body[field], f"{field} must be filled"
    assert "不容易" in body["empathy_affirmation"]
    assert body["next_step_try"].endswith("。")
    assert body["style_check_passed"] is True
    assert body["style_reasons"] == []

    ready = client.get(f"/api/v1/sessions/{sid}/report", headers=headers).json()
    assert ready["status"] == "ready"
    assert ready["report_id"] == body["report_id"]
    assert ready["style_check_passed"] is True
    assert ready["style_reasons"] == []
    for field in ("core_concern", "empathy_affirmation", "next_step_try"):
        assert ready[field], f"{field} must be filled"


def test_report_trigger_is_idempotent_per_session(client):
    _, headers = login_and_consent(client)
    sid = _create_session(client, headers)
    first = client.post(f"/api/v1/sessions/{sid}/report", headers=headers).json()
    second = client.post(f"/api/v1/sessions/{sid}/report", headers=headers).json()
    assert second["report_id"] == first["report_id"]
    assert second["queued"] is False
    # Exactly one report row per session: no duplicate work, no queue row.
    with get_session_factory()() as session:
        rows = session.execute(
            text("SELECT id FROM session_reports WHERE session_id = :sid"), {"sid": sid}
        ).all()
        jobs = session.execute(
            text("SELECT id FROM job_queue WHERE job_type = 'session_report'")
        ).all()
    assert len(rows) == 1
    assert jobs == []


def test_report_requires_an_owned_session(client):
    _, owner = login_and_consent(client, phone="+8613800130021")
    _, stranger = login_and_consent(client, phone="+8613800130022")
    sid = _create_session(client, owner)

    assert client.post(f"/api/v1/sessions/{sid}/report", headers=stranger).status_code == 404
    assert client.get(f"/api/v1/sessions/{sid}/report", headers=stranger).status_code == 404
    assert client.post("/api/v1/sessions/ses_missing/report", headers=owner).status_code == 404
    assert client.get("/api/v1/reports", headers=owner).json()["reports"] == []


def test_report_never_persists_raw_phone_numbers(client):
    _, headers = login_and_consent(client, phone="+8613800130031")
    sid = _create_session(client, headers)
    client.post(
        f"/api/v1/sessions/{sid}/messages",
        json={"role": "parent", "content": "回拨我 13998887777，邮箱 parent@example.com"},
        headers=headers,
    )
    body = client.post(f"/api/v1/sessions/{sid}/report", headers=headers).json()
    assert body["report_status"] == "ready"

    assert "13998887777" not in body["core_concern"]
    assert "parent@example.com" not in body["core_concern"]
    assert "[已脱敏]" in body["core_concern"]

    ready = client.get(f"/api/v1/sessions/{sid}/report", headers=headers).json()
    assert "13998887777" not in ready["core_concern"]
    assert "parent@example.com" not in ready["core_concern"]
    assert "[已脱敏]" in ready["core_concern"]
    # The stored row carries no raw transcript either.
    history = client.get("/api/v1/reports", headers=headers).json()["reports"]
    assert history and history[0]["style_check_passed"] is True


def test_report_generation_failure_marks_row_failed_without_raising(client, monkeypatch):
    _, headers = login_and_consent(client, phone="+8613800130041")
    sid = _create_session(client, headers)
    client.post(
        f"/api/v1/sessions/{sid}/messages",
        json={"role": "parent", "content": "孩子不肯写作业"},
        headers=headers,
    )

    def boom(**_kwargs):
        raise RuntimeError("transcript backend offline")

    monkeypatch.setattr(report_gen, "generate_report", boom)
    # A reporting bug must never fail the hangup: 200 + soft notice instead.
    trigger = client.post(f"/api/v1/sessions/{sid}/report", headers=headers)
    assert trigger.status_code == 200
    result = trigger.json()
    assert result["report_status"] == "failed"
    assert result["style_check_passed"] is False
    assert result["summary_zh"]  # soft notice, never an error surface
    assert result["core_concern"] is None

    failed = client.get(f"/api/v1/sessions/{sid}/report", headers=headers).json()
    assert failed["status"] == "failed"
    assert failed["style_check_passed"] is False

    # A failed report can be re-triggered instead of being stuck forever.
    monkeypatch.undo()
    retried = client.post(f"/api/v1/sessions/{sid}/report", headers=headers).json()
    assert retried["queued"] is False
    assert retried["report_id"] != result["report_id"]
    assert retried["report_status"] == "ready"


def test_manual_report_tick_endpoint_is_gone(client):
    _, headers = login_and_consent(client, phone="+8613800130051")
    sid = _create_session(client, headers)
    _seed_transcript(client, headers, sid)
    body = client.post(f"/api/v1/sessions/{sid}/report", headers=headers).json()
    assert body["report_status"] == "ready"

    # FR-018 removed the operator-triggered queue drain entirely.
    assert client.post("/api/v1/internal/reports/tick").status_code in (404, 405)
    with get_session_factory()() as session:
        jobs = session.execute(
            text("SELECT id FROM job_queue WHERE job_type = 'session_report'")
        ).all()
    assert jobs == []
    assert client.get(f"/api/v1/sessions/{sid}/report", headers=headers).json()["status"] == "ready"


# ---------------------------------------------------------------------------
# Dr Minna style gate: positive + negative matrix (one case per rule)
# ---------------------------------------------------------------------------

STYLE_POSITIVE = (
    "我听得出来这几天你很不容易，也一直在用心想办法。"
    "今晚孩子不肯睡的时候，你开口说的第一句话是什么？"
)

STYLE_MATRIX = (
    ("blacklist_term", "我理解你的心情，别担心。这个问题我可以保证治好，你放心。"),
    ("medical_term", "我理解你的感受。这种情况通常确诊为注意力缺陷，需要药物干预。"),
    ("label_term", "我明白你的着急。孩子这样是不是有点叛逆，你想怎么办？"),
    ("length_over_limit", "我理解你的辛苦。" + "孩子早上不肯起床也很常见。" * 20 + "你今天想先试哪一件小事？"),
    ("opening_empathy_missing", "今天我们来聊聊孩子写作业的事情。你觉得最难的部分是什么？"),
    ("followup_question_missing", "我明白你的感受，这确实不容易。你已经在很认真地想办法了。"),
)


def test_style_check_passes_the_dr_minna_voice():
    verdict = prompts.style_check(STYLE_POSITIVE)
    assert verdict == {"passed": True, "reasons": []}


@pytest.mark.parametrize(("rule", "answer"), STYLE_MATRIX, ids=[r for r, _ in STYLE_MATRIX])
def test_style_check_flags_each_rule(rule: str, answer: str):
    verdict = prompts.style_check(answer)
    assert verdict["passed"] is False
    assert any(reason.startswith(rule) for reason in verdict["reasons"]), verdict


def test_blacklist_pattern_stays_in_sync_with_brain_guard():
    """The copied regex must equal the Wave 0 brain blacklist verbatim."""
    assert prompts.BLACKLIST_PATTERN == (
        r"已报警|已经通知|保证治|一定有效|服用.{0,12}(毫克|mg)|我是周博士"
    )
    for phrase in ("我已报警了", "已经通知学校了", "保证治好", "一定有效", "服用5毫克", "服用12mg", "我是周博士"):
        assert prompts.style_check(phrase)["passed"] is False


def test_return_context_block_and_length_counter():
    block = prompts.build_return_context_block("起床小游戏")
    assert "起床小游戏" in block
    assert FINAL_GREETING_FOR_WAKEUP_GAME in block
    # No plan -> empty block, so first-time prompts stay clean.
    assert prompts.build_return_context_block("") == ""
    assert prompts.build_return_context_block(None) == ""
    assert prompts.build_style_rules_block().startswith("【表达风格】")
    assert prompts.count_han_chars("今天想聊a1?") == 4


# ---------------------------------------------------------------------------
# PostgreSQL dual-mode (Spec 06 Step 2): action_plans / session_reports
# ---------------------------------------------------------------------------

# (table, owner column) pairs enabling a full teardown of self-created rows.
_PG_TABLES_BY_USER: tuple[tuple[str, str], ...] = (
    ("minute_ledger", "user_id"),
    ("chat_messages", "user_id"),
    ("chat_sessions", "user_id"),
    ("session_reports", "user_id"),
    ("action_plans", "user_id"),
    ("consent_records", "user_id"),
    ("deletion_requests", "user_id"),
    ("user_identities", "user_id"),
    ("users", "id"),
)


def _pg_phone() -> str:
    """Unique phone per test so reruns never collide with the UNIQUE key."""
    # E.164 requires digits: a hex suffix would be rejected as an invalid phone.
    return f"+86138{uuid.uuid4().int % 10**8:08d}"


@pytest.fixture()
def pg_backend():
    """Route the app to PostgreSQL for the duration of one test."""
    try:
        with get_session_factory()() as session:
            session.execute(text("SELECT 1"))
    except Exception as exc:  # pragma: no cover - local PG not running
        pytest.skip(f"postgres unavailable: {exc}")
    yield


@pytest.fixture()
def pg_users(pg_backend):
    """Track user ids created by the test and purge every related PG row."""
    created: list[str] = []
    yield created
    if not created:
        return
    ids = list(dict.fromkeys(created))
    with get_engine().begin() as conn:
        # minute_ledger is append-only by trigger; lift the guard only inside
        # this transaction so test rows can be removed, then restore it.
        conn.exec_driver_sql(
            "ALTER TABLE minute_ledger DISABLE TRIGGER trg_minute_ledger_append_only"
        )
        try:
            for table, column in _PG_TABLES_BY_USER:
                conn.execute(
                    text(f"DELETE FROM {table} WHERE {column} = ANY(:ids)"),
                    {"ids": ids},
                )
            # job_queue rows are tenant-owned through their JSON payload.
            conn.execute(
                text("DELETE FROM job_queue WHERE payload->>'user_id' = ANY(:ids)"),
                {"ids": ids},
            )
        finally:
            conn.exec_driver_sql(
                "ALTER TABLE minute_ledger ENABLE TRIGGER trg_minute_ledger_append_only"
            )


def _pg_login_and_consent(client, created: list[str]) -> dict[str, str]:
    body = client.post(
        "/api/v1/auth/sms/verify", json={"phone_e164": _pg_phone(), "otp_code": "123456"}
    ).json()
    created.append(body["user_id"])
    headers = {"Authorization": f"Bearer {body['access_token']}"}
    assert client.post("/api/v1/consent/accept", json={}, headers=headers).status_code == 200
    return headers


def test_pg_declined_opt_in_writes_zero_rows(client, pg_users):
    headers = _pg_login_and_consent(client, pg_users)
    uid = pg_users[0]

    declined = client.post(
        "/api/v1/plans",
        json={"session_id": "ses_pg", "title": "起床小游戏", "detail": "猜动物叫声", "opt_in_confirmed": False},
        headers=headers,
    )
    assert declined.status_code == 200
    assert declined.json()["saved"] is False
    with get_session_factory()() as session:
        rows = session.execute(
            text("SELECT count(*) FROM action_plans WHERE user_id = :uid"), {"uid": uid}
        ).scalar_one()
    assert rows == 0
    assert client.get("/api/v1/plans", headers=headers).json()["plans"] == []


def test_pg_plan_lifecycle_and_async_report_end_to_end(client, pg_users):
    headers = _pg_login_and_consent(client, pg_users)
    uid = pg_users[0]

    # T-06-02 on PostgreSQL: opt-in writes a real action_plans row.
    plan = _save_plan(client, headers)
    with get_session_factory()() as session:
        row = session.execute(
            text(
                "SELECT title, opt_in_confirmed, status FROM action_plans "
                "WHERE id = :pid AND user_id = :uid"
            ),
            {"pid": plan["id"], "uid": uid},
        ).one()
    assert tuple(row) == ("起床小游戏", True, "active")

    greeting = client.get("/api/v1/plans/return-greeting", headers=headers).json()
    assert greeting["greeting_zh"] == FINAL_GREETING_FOR_WAKEUP_GAME

    # T-06-04 on PostgreSQL: real chat_sessions/chat_messages -> report on hangup.
    sid = _create_session(client, headers)
    _seed_transcript(client, headers, sid)
    triggered = client.post(f"/api/v1/sessions/{sid}/report", headers=headers).json()
    assert triggered["queued"] is False
    assert triggered["report_status"] == "ready"
    assert triggered["summary_zh"]

    with get_session_factory()() as session:
        report_row = session.execute(
            text(
                "SELECT report_status, style_check_passed FROM session_reports "
                "WHERE id = :rid AND user_id = :uid"
            ),
            {"rid": triggered["report_id"], "uid": uid},
        ).one()
        # FR-018: the report never enters job_queue any more.
        job_rows = session.execute(
            text("SELECT id FROM job_queue WHERE job_type = 'session_report'")
        ).all()
    assert tuple(report_row) == ("ready", True)
    assert job_rows == []

    ready = client.get(f"/api/v1/sessions/{sid}/report", headers=headers).json()
    assert ready["status"] == "ready"
    assert ready["style_check_passed"] is True
    assert "[已脱敏]" in ready["core_concern"]
    with get_session_factory()() as session:
        stored = session.execute(
            text(
                "SELECT report_status, style_check_passed, content FROM session_reports "
                "WHERE id = :rid"
            ),
            {"rid": triggered["report_id"]},
        ).one()
    assert stored.report_status == "ready"
    assert stored.style_check_passed is True
    assert "13812345678" not in (stored.content or "")

    # T-06-03 on PostgreSQL: PATCH then DELETE kills the greeting.
    patched = client.patch(
        f"/api/v1/plans/{plan['id']}", json={"title": "睡前讲故事"}, headers=headers
    ).json()
    assert patched["plan"]["title"] == "睡前讲故事"
    assert client.get("/api/v1/plans/return-greeting", headers=headers).json()[
        "greeting_zh"
    ] == "今天你想接着聊上次的睡前讲故事，还是有别的事更想先聊？"
    assert client.delete(f"/api/v1/plans/{plan['id']}", headers=headers).json()["deleted"] is True
    assert client.get("/api/v1/plans/return-greeting", headers=headers).json()[
        "has_saved_plan"
    ] is False

    # Report history endpoint serves the parent's record page.
    history = client.get("/api/v1/reports", headers=headers).json()["reports"]
    assert [r["report_id"] for r in history] == [triggered["report_id"]]
