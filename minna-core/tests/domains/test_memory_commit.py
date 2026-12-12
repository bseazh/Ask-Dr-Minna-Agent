"""Phase 2 long-term-memory commit pipeline (Spec D-6 / D-7 / N-6).

One test per contract:
- master switch OFF ⇒ zero rows, zero upstream calls, unchanged behaviour;
- the four triggers (explicit finish ×2 via the ledger endpoints, idle window,
  ended-session backfill, stuck patrol);
- idempotent enqueue + the synced-turn watermark (a re-commit syncs only NEW
  turns);
- cancel when the parent switches memory off;
- the two-phase commit driven to ``completed`` / ``skipped`` through the real
  gateway, including the six-slot fixed-format backfill with the child real
  name removed and assistant suggestions NOT counted as 试过的方法;
- archive failure → exactly one retry → failed + reason code (never content);
- consent withdrawal → deferred purge jobs, retried until upstream answers;
- retention sweep built but disabled by default;
- the redline as a test: logs and the diff summary carry ids/counts/reason
  codes only.

Nothing here asserts on conversation or memory text except to prove it does
NOT appear in logs or in the reduced diff summary.
"""
from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from urllib.parse import unquote

from minna.domains.memory_commit import service as mcs
from minna.domains.session_center import service as center
from minna.worker import memory_commit as worker

from tests.conftest import login_and_consent

INTERNAL_TOKEN = "test-internal-token"


def _enable(monkeypatch):
    monkeypatch.setenv("MINNA_LONGTERM_MEMORY_ENABLED", "1")


def _disable(monkeypatch):
    monkeypatch.delenv("MINNA_LONGTERM_MEMORY_ENABLED", raising=False)


def _internal_headers() -> dict[str, str]:
    return {"X-Internal-Token": INTERNAL_TOKEN}


def _seed_conversation(client, phone="+8613900001001", turns: int = 2) -> tuple[str, str, dict]:
    """One consented parent + one center conversation with archived turns."""
    user_id, headers = login_and_consent(client, phone=phone)
    session_id = client.post(
        "/api/v1/sessions/admit", json={"mode": "text"}, headers=headers
    ).json()["session_id"]
    for turn in range(turns):
        center.append_archive_message(
            session_id=session_id, role="parent", content=f"孩子{turn}岁，不肯睡觉")
        center.append_archive_message(
            session_id=session_id, role="minna", turn_no=turn + 1,
            content="辛苦了，先试一个睡前小动作。")
    center.put_memory(
        session_id=session_id, stage="stage_4_advice",
        facts={"slots": {"child_age": "3岁", "topic_subject": "不肯睡觉"}},
        summary="聊睡眠",
    )
    return user_id, session_id, headers


def _job_row(session_id: str, columns: str = "status, reason_code") -> tuple:
    """The LATEST commit job of the conversation (a re-commit adds a row)."""
    with mcs.get_engine().connect() as conn:
        return conn.execute(
            mcs.text(f"SELECT {columns} FROM memory_commit_jobs "
                     f"WHERE session_id = :sid AND kind='commit' "
                     f"ORDER BY created_at DESC LIMIT 1"), {"sid": session_id},
        ).first()


def _sql_exec(statement: str) -> None:
    with mcs.get_engine().begin() as conn:
        conn.exec_driver_sql(statement)


# ---------------------------------------------------------------------------
# master switch off: zero rows, zero upstream calls
# ---------------------------------------------------------------------------

def test_master_switch_off_means_no_rows_and_no_calls(client, monkeypatch, fake_ov_seen):
    _disable(monkeypatch)
    _, session_id, headers = _seed_conversation(client)
    assert mcs.enqueue_commit(session_id, reason_code=mcs.REASON_EXPLICIT_FINISH) is None
    assert mcs.pending_count() == 0
    summary = worker.process_pending_once()
    assert summary["enabled"] is False
    assert mcs.enqueue_idle_sessions() == 0 and mcs.enqueue_ended_sessions() == 0
    # The explicit-finish endpoint stays silent about memory too (best effort).
    res = client.post(f"/api/v1/sessions/{session_id}/finish", json={}, headers=headers)
    assert res.status_code == 200
    assert mcs.pending_count() == 0
    # And no OpenViking session call ever left the gateway.
    assert not [e for e in fake_ov_seen["all"] if "/api/v1/sessions" in e["path"]]


# ---------------------------------------------------------------------------
# triggers 1+2: explicit finish (parent + engine hook)
# ---------------------------------------------------------------------------

def test_explicit_finish_enqueues_once(client, monkeypatch):
    _enable(monkeypatch)
    _, session_id, headers = _seed_conversation(client)
    res = client.post(f"/api/v1/sessions/{session_id}/finish", json={}, headers=headers)
    assert res.status_code == 200
    assert mcs.pending_count() == 1
    job = mcs.enqueue_commit(session_id, reason_code=mcs.REASON_EXPLICIT_FINISH)
    assert job is not None and job["existing"] is True, "a second trigger reuses the live job"
    assert mcs.pending_count() == 1


def test_internal_engine_finish_enqueues(client, monkeypatch):
    _enable(monkeypatch)
    monkeypatch.setenv("MINNA_CORE_INTERNAL_TOKEN", INTERNAL_TOKEN)
    user_id, session_id, _headers = _seed_conversation(client)
    res = client.post(
        f"/api/v1/internal/sessions/{session_id}/finish",
        json={"session_id": session_id, "user_id": user_id,
              "billable_seconds": 0, "end_reason": "engine_teardown"},
        headers=_internal_headers(),
    )
    assert res.status_code == 200
    assert mcs.pending_count() == 1
    assert _job_row(session_id, "reason_code")[0] == mcs.REASON_EXPLICIT_FINISH


# ---------------------------------------------------------------------------
# triggers 3+4: idle window + ended-session backfill
# ---------------------------------------------------------------------------

def test_idle_trigger_picks_up_stale_conversation(client, monkeypatch):
    _enable(monkeypatch)
    _, session_id, _ = _seed_conversation(client)
    stale = datetime.now(timezone.utc) - timedelta(seconds=mcs.config.commit_idle_seconds() + 5)
    _sql_exec(
        f"UPDATE chat_sessions SET last_active_at = '{stale.isoformat()}' "
        f"WHERE id = '{session_id}'")
    assert mcs.enqueue_idle_sessions() == 1
    assert mcs.enqueue_idle_sessions() == 0, "the live job makes the sweep idempotent"


def test_ended_backfill_catches_a_missed_commit(client, monkeypatch):
    _enable(monkeypatch)
    _, session_id, headers = _seed_conversation(client)
    client.post(f"/api/v1/sessions/{session_id}/finish", json={}, headers=headers)
    _sql_exec(f"DELETE FROM memory_commit_jobs WHERE session_id = '{session_id}'")
    assert mcs.pending_count() == 0
    assert mcs.enqueue_ended_sessions() == 1, "an ended conversation with no job is re-queued"
    assert mcs.pending_count() == 1
    assert _job_row(session_id, "reason_code")[0] == mcs.REASON_ENDED_BACKFILL


# ---------------------------------------------------------------------------
# idempotency + watermark
# ---------------------------------------------------------------------------

def test_recommit_carries_the_turn_watermark(client, monkeypatch):
    _enable(monkeypatch)
    _, session_id, _ = _seed_conversation(client, turns=2)
    first = mcs.enqueue_commit(session_id, reason_code=mcs.REASON_EXPLICIT_FINISH)
    _sql_exec(
        f"UPDATE memory_commit_jobs SET status='completed', synced_turns=4, total_turns=4, "
        f"finished_at=now() WHERE id='{first['id']}'")
    center.append_archive_message(session_id=session_id, role="parent", content="还是不肯睡")
    center.append_archive_message(session_id=session_id, role="minna", turn_no=3,
                                  content="再试一个小动作。")
    second = mcs.enqueue_commit(session_id, reason_code=mcs.REASON_IDLE)
    assert second["existing"] is False
    row = _job_row(session_id, "synced_turns, total_turns")
    assert row[0] == 4, "watermark carried over from the previous commit"
    assert row[1] == 6


def test_concurrent_enqueue_queues_exactly_one_active_job(client, monkeypatch):
    """Two enqueuers racing the same conversation can slip past the
    SELECT-then-INSERT window; the partial unique index on
    (session_id) WHERE kind='commit' AND status IN ('pending','accepted') is
    what actually forbids the double queue."""
    _enable(monkeypatch)
    _, session_id, _ = _seed_conversation(client, turns=1)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(
            lambda _: mcs.enqueue_commit(session_id, reason_code=mcs.REASON_IDLE),
            range(2),
        ))
    assert all(r is not None for r in results)
    with mcs.get_engine().connect() as conn:
        active = conn.execute(mcs.text(
            "SELECT COUNT(*) FROM memory_commit_jobs "
            "WHERE session_id = :sid AND kind='commit' "
            "AND status IN ('pending','accepted')"), {"sid": session_id},
        ).scalar()
    assert active == 1, "the race produced a second active job"
    assert any(r["existing"] for r in results), "the loser rides the winner's job"


# ---------------------------------------------------------------------------
# cancel: parent switches memory off
# ---------------------------------------------------------------------------

def test_parent_memory_off_cancels_pending_jobs(client, monkeypatch):
    _enable(monkeypatch)
    user_id, session_id, _ = _seed_conversation(client)
    mcs.enqueue_commit(session_id, reason_code=mcs.REASON_EXPLICIT_FINISH)
    assert mcs.pending_count() == 1
    mcs.set_memory_enabled(user_id, "sz_pilot", enabled=False)
    assert mcs.pending_count() == 0
    assert mcs.memory_enabled_for_user(user_id) is False
    assert mcs.enqueue_commit(session_id, reason_code=mcs.REASON_IDLE) is None
    assert _job_row(session_id)[0] == mcs.STATUS_CANCELLED
    assert _job_row(session_id)[1] == mcs.REASON_PARENT_DISABLED
    mcs.set_memory_enabled(user_id, "sz_pilot", enabled=True)
    assert mcs.memory_enabled_for_user(user_id) is True


# ---------------------------------------------------------------------------
# the beat: claim → sync → commit → poll → reconcile
# ---------------------------------------------------------------------------

def test_worker_beat_commits_and_backfills_slots(client, monkeypatch, fake_ov_gateway, fake_ov_seen):
    _enable(monkeypatch)
    user_id, session_id, _ = _seed_conversation(client, turns=2)
    mcs.enqueue_commit(session_id, reason_code=mcs.REASON_EXPLICIT_FINISH)

    summary = worker.process_pending_once()
    assert summary["enabled"] is True
    assert summary["tick"]["claimed"] == 1 and summary["tick"]["committed"] == 1
    assert summary["tick"]["polled"] == 1, "the fake task is already terminal inside this beat"
    assert fake_ov_seen["handler"].created_sessions == {session_id}
    batch = [e for e in fake_ov_seen["all"] if e["path"].endswith("/messages/batch")]
    assert batch, "the new turns were synced upstream"
    assert batch[0]["user"] == user_id, "the gateway acts AS the owning parent"
    body = json.loads(batch[0]["body"].decode("utf-8"))
    assert [m["role"] for m in body["messages"]] == ["user", "assistant", "user", "assistant"]
    assert all("/api/v1/internal" not in e["path"] for e in fake_ov_seen["all"])

    row = _job_row(session_id)
    assert row[0] == mcs.STATUS_COMPLETED and row[1] is None
    assert fake_ov_seen["written"], "the six-slot backfill went through memory/write"


def test_worker_beat_handles_skipped_empty_commit(client, monkeypatch, fake_ov_gateway, fake_ov_seen):
    _enable(monkeypatch)
    _, session_id, _ = _seed_conversation(client, turns=0)
    fake_ov_seen["handler"].task_status = "skipped"
    mcs.enqueue_commit(session_id, reason_code=mcs.REASON_IDLE)
    summary = worker.process_pending_once()
    assert summary["tick"]["polled"] == 1
    assert _job_row(session_id)[0] == mcs.STATUS_SKIPPED, "empty session commit is terminal, not an error"
    assert not fake_ov_seen["written"], "a skipped commit backfills nothing"


def test_archive_failure_retries_once_then_fails_with_reason_code(
    client, monkeypatch, fake_ov_gateway, fake_ov_seen, caplog
):
    _enable(monkeypatch)
    _, session_id, _ = _seed_conversation(client, turns=1)
    fake_ov_seen["handler"].task_status = "failed"
    mcs.enqueue_commit(session_id, reason_code=mcs.REASON_EXPLICIT_FINISH)

    first = worker.process_pending_once()
    assert first["tick"]["committed"] == 1 and first["tick"]["polled"] == 0
    row = _job_row(session_id, "status, archive_retry_used")
    assert row[0] == mcs.STATUS_ACCEPTED and row[1] is True, "the first failure burns the single retry"
    assert any(e["path"].endswith("/retry") for e in fake_ov_seen["all"])

    second = worker.process_pending_once()
    assert second["tick"]["polled"] == 1, "the retried task failed too → terminal"
    row = _job_row(session_id)
    assert row[0] == mcs.STATUS_FAILED and row[1] == mcs.REASON_ARCHIVE_FAILED
    alert_lines = [r.getMessage() for r in caplog.records if "memory_commit alert" in r.getMessage()]
    assert alert_lines, "the failure raised the alert"
    assert "不肯睡觉" not in " ".join(alert_lines)


def test_archive_retry_task_id_is_followed_to_completion(
    client, monkeypatch, fake_ov_gateway, fake_ov_seen
):
    """A retry starts a NEW upstream task: the job row must move to the new
    task id, or every later poll still reads the dead task and judges a
    successful retry failed."""
    _enable(monkeypatch)
    handler = fake_ov_seen["handler"]
    _, session_id, _ = _seed_conversation(client, turns=1)
    handler.task_status = "failed"
    mcs.enqueue_commit(session_id, reason_code=mcs.REASON_EXPLICIT_FINISH)

    worker.process_pending_once()
    row = _job_row(session_id, "status, upstream_task_id, archive_retry_used")
    assert row[0] == mcs.STATUS_ACCEPTED and row[2] is True
    assert row[1] == handler.retry_task_id, "the job follows the retry's new task id"

    handler.task_status = "completed"
    summary = worker.process_pending_once()
    assert summary["tick"]["polled"] == 1
    row = _job_row(session_id)
    assert row[0] == mcs.STATUS_COMPLETED and row[1] is None, "a successful retry settles completed"
    assert fake_ov_seen["written"], "the retried commit still runs the six-slot reconcile"


def test_commit_failure_after_sync_resends_only_the_increment(
    client, monkeypatch, fake_ov_gateway, fake_ov_seen
):
    """add_messages succeeded and the commit refused: the watermark is pinned
    BEFORE the commit call, so the retry resends only the turns that arrived
    after the failure — never the batch the upstream already accepted."""
    _enable(monkeypatch)
    _, session_id, _ = _seed_conversation(client, turns=1)

    def commit_refused(*args, **kwargs):  # noqa: ANN002, ANN003 - client signature
        raise mcs.gateway.GatewayUnavailable(
            "gateway POST .../commit -> 502", status=502, reason="gateway_502")

    original_commit = mcs.gateway.commit_session
    mcs.gateway.commit_session = commit_refused
    try:
        mcs.enqueue_commit(session_id, reason_code=mcs.REASON_EXPLICIT_FINISH)
        first = worker.process_pending_once()
    finally:
        mcs.gateway.commit_session = original_commit
    assert first["tick"]["claimed"] == 1 and first["tick"]["committed"] == 0
    row = _job_row(session_id, "status, synced_turns, not_before")
    assert row[0] == mcs.STATUS_PENDING and row[1] == 2, "the synced batch is pinned before the commit"
    assert row[2] is not None, "the failure deferred the job"

    center.append_archive_message(session_id=session_id, role="parent", content="还是不肯睡")
    _sql_exec(f"UPDATE memory_commit_jobs SET not_before = NULL WHERE session_id='{session_id}'")
    second = worker.process_pending_once()
    assert second["tick"]["committed"] == 1
    batches = [e for e in fake_ov_seen["all"] if e["path"].endswith("/messages/batch")]
    assert len(batches) == 2, "one sync per beat, no resend of the accepted batch"
    retry_body = json.loads(batches[-1]["body"].decode("utf-8"))
    assert [m["role"] for m in retry_body["messages"]] == ["user"], "only the new turn went upstream"


# ---------------------------------------------------------------------------
# six-slot check: suggestion filter + child real-name scrub
# ---------------------------------------------------------------------------

def test_suggestion_only_tried_methods_is_not_backfilled(client, monkeypatch, fake_ov_gateway, fake_ov_seen):
    _enable(monkeypatch)
    user_id, session_id, _ = _seed_conversation(client, turns=1)
    center.put_memory(
        session_id=session_id, stage="stage_4_advice",
        # Only the assistant proposed this — the parent never said they tried it.
        facts={"slots": {"tried_methods": "睡前把灯光调暗"}},
        summary="",
    )
    backfilled, _ = mcs.reconcile_six_slots(session_id, user_id)
    assert backfilled == 0
    assert not fake_ov_seen["written"]


def test_enum_topic_subject_backfills_the_parent_words_instead(client, monkeypatch, fake_ov_gateway, fake_ov_seen):
    """OV-P2 (Design 3.2): the internal topic-subject enum never reaches the
    profile — the 「核心困扰」 line falls back to the durable core-issue
    fragment, which the parent literally said (backfill_unsupported == 0)."""
    _enable(monkeypatch)
    user_id, session_id, _ = _seed_conversation(client, turns=1)
    center.put_memory(
        session_id=session_id, stage="stage_4_advice",
        facts={"slots": {"topic_subject": "child"}, "core_issue": "不肯睡觉"},
        summary="",
    )
    backfilled, _ = mcs.reconcile_six_slots(session_id, user_id)
    assert backfilled == 1
    write_calls = [e for e in fake_ov_seen["all"] if e["path"] == "/api/v1/content/write"]
    assert write_calls
    content = json.loads(write_calls[0]["body"].decode("utf-8"))["content"]
    assert "【补充】核心困扰：不肯睡觉" in content
    assert "核心困扰：child" not in content
    assert "child" not in content, "the routing enum never reaches the document"


def test_unverifiable_topic_subject_is_skipped_with_reason(client, monkeypatch, fake_ov_gateway, fake_ov_seen, caplog):
    """No core-issue fragment either -> the slot is skipped outright with
    reason=topic_subject_unverified; nothing unverifiable is ever written."""
    _enable(monkeypatch)
    user_id, session_id, _ = _seed_conversation(client, turns=1)
    center.put_memory(
        session_id=session_id, stage="stage_4_advice",
        facts={"slots": {"topic_subject": "family_relation"}},
        summary="",
    )
    with caplog.at_level("INFO", logger="minna.memory_commit"):
        backfilled, _ = mcs.reconcile_six_slots(session_id, user_id)
    assert backfilled == 0
    assert not [e for e in fake_ov_seen["all"] if e["path"] == "/api/v1/content/write"]
    reasons = [r.getMessage() for r in caplog.records if "topic_subject_unverified" in r.getMessage()]
    assert reasons, "the skip carries its reason code"


def test_human_topic_subject_with_parent_evidence_still_backfills(client, monkeypatch, fake_ov_gateway, fake_ov_seen):
    """A slot value the parent literally said keeps the old behaviour (the
    seeded conversation's 「不肯睡觉」 appears in the parent lines)."""
    _enable(monkeypatch)
    user_id, session_id, _ = _seed_conversation(client, turns=1)
    center.put_memory(
        session_id=session_id, stage="stage_4_advice",
        facts={"slots": {"topic_subject": "不肯睡觉"}, "core_issue": "不肯睡觉"},
        summary="",
    )
    backfilled, _ = mcs.reconcile_six_slots(session_id, user_id)
    assert backfilled == 1
    write_calls = [e for e in fake_ov_seen["all"] if e["path"] == "/api/v1/content/write"]
    content = json.loads(write_calls[0]["body"].decode("utf-8"))["content"]
    assert "【补充】核心困扰：不肯睡觉" in content


def test_child_real_name_is_scrubbed_from_backfill(client, monkeypatch, fake_ov_gateway, fake_ov_seen):
    _enable(monkeypatch)
    user_id, session_id, _ = _seed_conversation(client, turns=1)
    center.append_archive_message(session_id=session_id, role="parent", content="我们家孩子叫王小明，今年3岁")
    center.put_memory(
        session_id=session_id, stage="stage_4_advice",
        facts={"slots": {"child_age": "王小明3岁"}},
        summary="",
    )
    backfilled, scrubbed = mcs.reconcile_six_slots(session_id, user_id)
    assert backfilled == 1 and scrubbed == 1
    write_calls = [e for e in fake_ov_seen["all"] if e["path"] == "/api/v1/content/write"]
    assert write_calls
    body = json.loads(write_calls[0]["body"].decode("utf-8"))
    assert "王小明" not in body["content"]
    assert "孩子" in body["content"]


def test_reconcile_scrubs_child_name_out_of_committed_documents(
    client, monkeypatch, fake_ov_gateway, fake_ov_seen
):
    """The extraction can lift the child's real name out of the parent's words
    into the committed memories — the six-slot backfill only cleans what WE
    write, so the reconcile re-reads the documents the diff touched (ids via
    the gateway route, contents never logged) and rewrites the dirty ones."""
    _enable(monkeypatch)
    user_id, session_id, _ = _seed_conversation(client, turns=1)
    center.append_archive_message(
        session_id=session_id, role="parent", content="我们家孩子叫王小明")
    handler = fake_ov_seen["handler"]
    handler.memory_diff_doc = json.dumps({
        "operations": {"adds": [{"memory_type": "profile",
                                 "uri": f"viking://user/{user_id}/memories/profile.md"}]},
    }, ensure_ascii=False)
    handler.bodies = {"read": "王小明不肯睡觉，妈妈很疲惫。", "overview": "略"}
    mcs.enqueue_commit(session_id, reason_code=mcs.REASON_EXPLICIT_FINISH)
    worker.process_pending_once()

    writes = [json.loads(e["body"].decode("utf-8"))["content"]
              for e in fake_ov_seen["all"] if e["path"] == "/api/v1/content/write"]
    assert writes, "the diff-touched document was rewritten"
    assert all("王小明" not in content for content in writes), "no write ever carries the real name"
    assert "孩子不肯睡觉，妈妈很疲惫。" in writes, "the committed document came back scrubbed"


# ---------------------------------------------------------------------------
# stuck patrol
# ---------------------------------------------------------------------------

def test_patrol_redrives_stale_pending_and_gives_up_after_max_attempts(client, monkeypatch):
    _enable(monkeypatch)
    _, session_id, _ = _seed_conversation(client)
    mcs.enqueue_commit(session_id, reason_code=mcs.REASON_IDLE)
    old = datetime.now(timezone.utc) - timedelta(seconds=mcs.STUCK_AFTER_SECONDS + 30)
    _sql_exec(
        f"UPDATE memory_commit_jobs SET attempts=1, updated_at='{old.isoformat()}' "
        f"WHERE session_id='{session_id}'")
    result = mcs.patrol_stuck_jobs()
    assert result["pending_redriven"] == 1
    assert _job_row(session_id, "attempts")[0] == 1

    _sql_exec(
        f"UPDATE memory_commit_jobs SET attempts={mcs.MAX_ATTEMPTS}, status='pending', "
        f"updated_at='{old.isoformat()}' WHERE session_id='{session_id}'")
    result = mcs.patrol_stuck_jobs()
    assert result["failed"] == 1
    row = _job_row(session_id)
    assert row[0] == mcs.STATUS_FAILED and row[1] == mcs.REASON_STUCK


def test_patrol_checks_the_task_before_retrying_or_killing_it(
    client, monkeypatch, fake_ov_gateway, fake_ov_seen
):
    """A poll-deadline overrun is NOT evidence the task died: the patrol asks
    the upstream once. A still-running task gets its deadline extended (and
    keeps its single retry), a finished task is settled, and only a terminal
    failure goes to the retry path."""
    _enable(monkeypatch)
    handler = fake_ov_seen["handler"]
    user_id, session_id, _ = _seed_conversation(client)
    mcs.enqueue_commit(session_id, reason_code=mcs.REASON_EXPLICIT_FINISH)
    archive_uri = f"viking://user/{user_id}/sessions/{session_id}/archives/archive_1"
    overdue = (datetime.now(timezone.utc)
               - timedelta(seconds=mcs.TASK_TIMEOUT_SECONDS + 60)).isoformat()

    def _overdue_accepted():
        _sql_exec(
            f"UPDATE memory_commit_jobs SET status='accepted', upstream_task_id='{handler.commit_task_id}', "
            f"archive_uri='{archive_uri}', updated_at='{overdue}' WHERE session_id='{session_id}'")

    handler.task_status = "running"
    _overdue_accepted()
    result = mcs.patrol_stuck_jobs()
    assert result["deadline_extended"] == 1
    row = _job_row(session_id, "status, archive_retry_used")
    assert row[0] == mcs.STATUS_ACCEPTED and row[1] is False
    assert not any(e["path"].endswith("/retry") for e in fake_ov_seen["all"]), \
        "a healthy slow task never burns its retry"

    handler.task_status = "failed"
    _overdue_accepted()
    result = mcs.patrol_stuck_jobs()
    assert result["task_timed_out"] == 1
    row = _job_row(session_id, "status, upstream_task_id, archive_retry_used")
    assert row[0] == mcs.STATUS_ACCEPTED and row[2] is True
    assert row[1] == handler.retry_task_id, "only a terminal upstream failure starts the retry"

    handler.task_status = "completed"
    _overdue_accepted()
    mcs.patrol_stuck_jobs()
    row = _job_row(session_id)
    assert row[0] == mcs.STATUS_COMPLETED and row[1] is None, "a finished task is settled, not failed"


def test_tick_budget_zero_drives_at_most_one_job(client, monkeypatch, fake_ov_gateway, fake_ov_seen):
    """``TICK_BUDGET_SECONDS`` is a live ceiling: with the budget spent before
    the claim, the beat stops driving jobs instead of queueing work into a
    slow tick."""
    _enable(monkeypatch)
    monkeypatch.setattr(worker, "TICK_BUDGET_SECONDS", 0.0)
    _user_a, session_a, _ = _seed_conversation(client, phone="+8613900001001")
    _user_b, session_b, _ = _seed_conversation(client, phone="+8613900001002")
    mcs.enqueue_commit(session_a, reason_code=mcs.REASON_EXPLICIT_FINISH)
    mcs.enqueue_commit(session_b, reason_code=mcs.REASON_EXPLICIT_FINISH)

    summary = worker.process_pending_once()
    assert summary["tick"]["claimed"] <= 1
    assert summary["tick"]["committed"] <= 1
    with mcs.get_engine().connect() as conn:
        still_pending = conn.execute(mcs.text(
            "SELECT COUNT(*) FROM memory_commit_jobs "
            "WHERE kind='commit' AND status='pending'")).scalar()
    assert still_pending >= 1, "the budget stop left work for the next beat"


def test_budget_stop_hands_back_unspent_claim_attempts(client, monkeypatch):
    """Claiming bumps ``attempts``; a job the budget never let us drive must
    get that attempt back, or five slow ticks would fail it as stuck without a
    single upstream try."""
    _enable(monkeypatch)
    _user_a, session_a, _ = _seed_conversation(client, phone="+8613900001001")
    _user_b, session_b, _ = _seed_conversation(client, phone="+8613900001002")
    mcs.enqueue_commit(session_a, reason_code=mcs.REASON_IDLE)
    mcs.enqueue_commit(session_b, reason_code=mcs.REASON_IDLE)
    claimed = mcs.claim_pending_jobs(limit=2)
    assert len(claimed) == 2
    mcs._release_unprocessed_jobs([job["id"] for job in claimed])
    with mcs.get_engine().connect() as conn:
        attempts = dict(conn.execute(mcs.text(
            "SELECT session_id, attempts FROM memory_commit_jobs "
            "WHERE kind='commit' AND status='pending'")).all())
    assert attempts and all(value == 0 for value in attempts.values()), \
        "no attempt is burned without work"


# ---------------------------------------------------------------------------
# consent withdrawal: deferred purge jobs (Spec N-6)
# ---------------------------------------------------------------------------

def test_withdrawal_queues_purge_jobs_and_purge_beat_executes_them(
    client, monkeypatch, fake_ov_gateway, fake_ov_seen
):
    _enable(monkeypatch)
    user_id, session_id, headers = _seed_conversation(client, turns=1)
    mcs.enqueue_commit(session_id, reason_code=mcs.REASON_EXPLICIT_FINISH)

    res = client.post("/api/v1/consent/withdraw", json={}, headers=headers)
    assert res.status_code == 200
    with mcs.get_engine().connect() as conn:
        rows = conn.execute(mcs.text(
            "SELECT kind, status, reason_code FROM memory_commit_jobs WHERE user_id = :uid"
        ), {"uid": user_id}).all()
    commits = [r for r in rows if r[0] == "commit"]
    purges = [r for r in rows if r[0] == "purge"]
    assert commits and all(r[1] == mcs.STATUS_CANCELLED for r in commits)
    assert purges and all(r[1] == mcs.STATUS_PENDING for r in purges)
    assert any(r[2] == mcs.REASON_WITHDRAWN for r in purges)

    summary = worker.process_pending_once()
    assert summary["purge"]["purge_done"] == 2, "session copy + memory subtree both deleted"
    assert fake_ov_seen["handler"].deleted_sessions == [session_id]
    assert fake_ov_seen["fs"] == [f"viking://user/{user_id}/memories/"]
    with mcs.get_engine().connect() as conn:
        pending = conn.execute(mcs.text(
            "SELECT COUNT(*) FROM memory_commit_jobs "
            "WHERE user_id = :uid AND kind='purge' AND status='pending'"), {"uid": user_id},
        ).scalar()
    assert pending == 0


def test_purge_session_job_survives_a_deleted_local_row(
    client, monkeypatch, fake_ov_gateway, fake_ov_seen
):
    """Withdrawal runs before the local purge, but the upstream deletion often
    runs AFTER the local rows are gone: the stored owner must still drive the
    delete, and a mismatched owner claim must be refused."""
    _enable(monkeypatch)
    user_id, session_id, headers = _seed_conversation(client, turns=1)
    client.post("/api/v1/consent/withdraw", json={}, headers=headers)
    # Simulate what the local purge leaves behind: the whole user's rows go,
    # including session_memory (which holds the FK to chat_sessions).
    _sql_exec(f"DELETE FROM session_memory WHERE session_id = '{session_id}'")
    _sql_exec(f"DELETE FROM chat_sessions WHERE id = '{session_id}'")

    result = mcs.process_pending_purge_jobs()
    assert result["purge_done"] >= 1
    # The delete succeeded even though the local row was already gone: the
    # stored owner rode along on the internal route (the query param is
    # consumed by our gateway, never forwarded upstream, so it cannot be
    # observed in the recorded OV call; the mismatch refusal has its own
    # test above).
    assert fake_ov_seen["handler"].deleted_sessions == [session_id]
    delete_calls = [e for e in fake_ov_seen["all"]
                    if e["method"] == "DELETE" and "/api/v1/sessions/" in e["path"]]
    assert delete_calls and delete_calls[0]["user"] == user_id
    with mcs.get_engine().connect() as conn:
        pending = conn.execute(mcs.text(
            "SELECT COUNT(*) FROM memory_commit_jobs "
            "WHERE session_id = :sid AND kind='purge' AND status='pending'"),
            {"sid": session_id}).scalar()
    assert pending == 0


def test_gateway_refuses_a_mismatched_purge_owner(client, monkeypatch, fake_ov_gateway, fake_ov_seen):
    _enable(monkeypatch)
    monkeypatch.setenv("MINNA_CORE_INTERNAL_TOKEN", INTERNAL_TOKEN)
    user_id, session_id, headers = _seed_conversation(client, turns=1)
    res = client.delete(
        f"/api/v1/internal/ov/sessions/{session_id}",
        params={"user_id": "usr_someone_else"},
        headers=_internal_headers(),
    )
    assert res.status_code == 403
    assert res.json()["detail"]["code"] == "OV_SESSION_OWNER_MISMATCH"
    assert not fake_ov_seen["handler"].deleted_sessions, "nothing was deleted upstream"


def test_purge_completes_when_the_upstream_session_is_already_gone(
    client, monkeypatch, fake_ov_gateway, fake_ov_seen
):
    """The upstream answers 404 for a session that does not exist (never
    created, or already deleted after a lost reply). That is success for a
    purge — the job must complete instead of retrying the same 404 forever."""
    _enable(monkeypatch)
    user_id, session_id, headers = _seed_conversation(client, turns=1)
    client.post("/api/v1/consent/withdraw", json={}, headers=headers)

    handler_cls = fake_ov_seen["handler"]
    original_delete = handler_cls.__dict__["do_DELETE"]

    def gone_session_delete(self):  # noqa: N802 - http.server API
        self._record("DELETE", self.path, b"")
        if self.path.startswith("/api/v1/sessions/"):
            from urllib.parse import urlparse

            self.deleted_sessions.append(urlparse(self.path).path.rsplit("/", 1)[-1])
            self._json(404, {"status": "error", "error": {"code": "NOT_FOUND",
                                                          "message": "Session not found"}})
            return
        original_delete(self)

    handler_cls.do_DELETE = gone_session_delete
    try:
        result = mcs.process_pending_purge_jobs()
    finally:
        handler_cls.do_DELETE = original_delete
    assert result["purge_done"] == 2, "session copy (404) + memory subtree both settled"
    assert fake_ov_seen["handler"].deleted_sessions == [session_id]
    with mcs.get_engine().connect() as conn:
        row = conn.execute(mcs.text(
            "SELECT status FROM memory_commit_jobs "
            "WHERE session_id = :sid AND kind='purge'"), {"sid": session_id}).scalar()
    assert row == mcs.STATUS_COMPLETED


def test_purge_job_survives_unreachable_gateway_and_stays_pending(
    client, monkeypatch, fake_ov_gateway
):
    _enable(monkeypatch)
    user_id, _session_id, headers = _seed_conversation(client, turns=1)
    client.post("/api/v1/consent/withdraw", json={}, headers=headers)
    # Point the gateway base at a dead port: the deletion must be DEFERRED with
    # a reason code — never dropped, never silently marked done.
    monkeypatch.setenv("MINNA_OV_GATEWAY_BASE", "http://127.0.0.1:9")
    summary = worker.process_pending_once()
    assert summary["purge"]["purge_deferred"] == 2
    with mcs.get_engine().connect() as conn:
        row = conn.execute(mcs.text(
            "SELECT status, reason_code FROM memory_commit_jobs "
            "WHERE user_id = :uid AND kind='purge' ORDER BY created_at LIMIT 1"),
            {"uid": user_id}).first()
    assert row[0] == mcs.STATUS_PENDING
    assert row[1] == mcs.REASON_PURGE_UPSTREAM_UNREACHABLE
    with mcs.get_engine().connect() as conn:
        pending_purges = conn.execute(mcs.text(
            "SELECT COUNT(*) FROM memory_commit_jobs "
            "WHERE user_id = :uid AND kind='purge' AND status='pending'"), {"uid": user_id},
        ).scalar()
    assert pending_purges == 2, "still registered and queryable as pending work"


def test_purge_drain_runs_with_master_switch_off(client, monkeypatch, fake_ov_gateway, fake_ov_seen):
    """The master switch gates the commit pipeline and the read side, never
    the withdrawal cleanup: with it OFF, pending purge jobs still drain and
    still dial the upstream deletes (Spec N-6 — never stalled by a switch)."""
    _enable(monkeypatch)
    user_id, session_id, headers = _seed_conversation(client, turns=1)
    client.post("/api/v1/consent/withdraw", json={}, headers=headers)
    _disable(monkeypatch)

    summary = worker.process_pending_once()
    assert summary["enabled"] is False, "the commit pipeline is off"
    assert summary["purge"]["purge_done"] == 2, "the withdrawal drain is not"
    assert fake_ov_seen["handler"].deleted_sessions == [session_id]
    assert fake_ov_seen["fs"] == [f"viking://user/{user_id}/memories/"]


def test_purge_defers_when_upstream_404_carries_no_not_found_code(
    client, monkeypatch, fake_ov_gateway, fake_ov_seen
):
    """A route-level 404 with no ``error.code`` is an unknown upstream
    failure, not proof the session is gone: the job stays pending with its
    reason code instead of being settled as 'already gone'."""
    _enable(monkeypatch)
    user_id, session_id, headers = _seed_conversation(client, turns=1)
    client.post("/api/v1/consent/withdraw", json={}, headers=headers)

    handler_cls = fake_ov_seen["handler"]
    original_delete = handler_cls.__dict__["do_DELETE"]

    def bare_404_delete(self):  # noqa: N802 - http.server API
        self._record("DELETE", self.path, b"")
        if self.path.startswith("/api/v1/sessions/"):
            from urllib.parse import urlparse

            self.deleted_sessions.append(urlparse(self.path).path.rsplit("/", 1)[-1])
            self._json(404, {"detail": "no such route"})
            return
        original_delete(self)

    handler_cls.do_DELETE = bare_404_delete
    try:
        result = mcs.process_pending_purge_jobs()
    finally:
        handler_cls.do_DELETE = original_delete
    assert result["purge_done"] == 1, "only the memory subtree settled"
    assert result["purge_deferred"] == 1, "the bare 404 stays retryable"
    with mcs.get_engine().connect() as conn:
        row = conn.execute(mcs.text(
            "SELECT status, reason_code FROM memory_commit_jobs "
            "WHERE session_id = :sid AND kind='purge'"), {"sid": session_id},
        ).first()
    assert row[0] == mcs.STATUS_PENDING
    assert row[1] == mcs.REASON_PURGE_UPSTREAM_UNREACHABLE


def test_gateway_fallback_delete_needs_a_pending_purge_row(
    client, monkeypatch, fake_ov_gateway, fake_ov_seen
):
    """With the local conversation row gone, a ``user_id`` claim is honoured
    only when a pending withdrawal purge row binds that conversation to that
    parent — anything else is a rename attempt and is refused (403)."""
    _enable(monkeypatch)
    monkeypatch.setenv("MINNA_CORE_INTERNAL_TOKEN", INTERNAL_TOKEN)
    user_id, session_id, _headers = _seed_conversation(client, turns=1)
    _sql_exec(f"DELETE FROM chat_messages WHERE session_id = '{session_id}'")
    _sql_exec(f"DELETE FROM session_memory WHERE session_id = '{session_id}'")
    _sql_exec(f"DELETE FROM chat_sessions WHERE id = '{session_id}'")

    res = client.delete(
        f"/api/v1/internal/ov/sessions/{session_id}",
        params={"user_id": user_id},
        headers=_internal_headers(),
    )
    assert res.status_code == 403
    assert res.json()["detail"]["code"] == "OV_SESSION_OWNER_MISMATCH"
    assert not fake_ov_seen["handler"].deleted_sessions, "nothing was deleted upstream"


def test_gateway_fallback_delete_allowed_with_a_pending_purge_row(
    client, monkeypatch, fake_ov_gateway, fake_ov_seen
):
    _enable(monkeypatch)
    monkeypatch.setenv("MINNA_CORE_INTERNAL_TOKEN", INTERNAL_TOKEN)
    user_id, session_id, headers = _seed_conversation(client, turns=1)
    client.post("/api/v1/consent/withdraw", json={}, headers=headers)
    _sql_exec(f"DELETE FROM session_memory WHERE session_id = '{session_id}'")
    _sql_exec(f"DELETE FROM chat_sessions WHERE id = '{session_id}'")

    res = client.delete(
        f"/api/v1/internal/ov/sessions/{session_id}",
        params={"user_id": user_id},
        headers=_internal_headers(),
    )
    assert res.status_code == 200, "the withdrawal queue's own row vouches for the owner"
    assert fake_ov_seen["handler"].deleted_sessions == [session_id]


def test_purge_enqueue_pages_past_one_page(client, monkeypatch):
    """A withdrawal queues EVERY conversation, not just the first 200: the
    scan pages until the user has no conversations left."""
    user_id, _headers = login_and_consent(client, phone="+8613900001003")
    with mcs.get_engine().begin() as conn:
        for index in range(mcs.PURGE_SESSION_PAGE_SIZE + 50):
            conn.execute(mcs.text(
                "INSERT INTO chat_sessions (id, school_id, user_id, mode, status) "
                "VALUES (:id, 'sz_pilot', :uid, 'text', 'ready')"),
                {"id": f"ses_bulk_{index:04d}", "uid": user_id},
            )
    result = mcs.enqueue_purge_jobs_for_user(user_id, "sz_pilot")
    assert result == {"purge_jobs": mcs.PURGE_SESSION_PAGE_SIZE + 51,
                      "session_jobs": mcs.PURGE_SESSION_PAGE_SIZE + 50}
    with mcs.get_engine().connect() as conn:
        counts = dict(conn.execute(mcs.text(
            "SELECT kind, COUNT(*) FROM memory_commit_jobs "
            "WHERE user_id = :uid GROUP BY kind"), {"uid": user_id}).all())
    assert counts == {"purge": mcs.PURGE_SESSION_PAGE_SIZE + 51}, "no conversation dropped out"


# ---------------------------------------------------------------------------
# retention sweep: built, default off
# ---------------------------------------------------------------------------

def test_retention_sweep_disabled_by_default(monkeypatch):
    monkeypatch.delenv("MINNA_MEMORY_RETENTION_DAYS", raising=False)
    assert mcs.config.memory_retention_days() is None
    assert mcs.retention_sweep() == {"retention_days": None, "purged_parents": 0}


def test_commit_leaves_a_settings_row_for_retention(client, monkeypatch, fake_ov_gateway, fake_ov_seen):
    """FC-15: a parent who never touched the switch has no settings row — the
    commit must leave one behind (enabled, with last_commit_at), or the
    retention sweep misses them forever."""
    _enable(monkeypatch)
    user_id, session_id, _ = _seed_conversation(client)
    with mcs.get_engine().connect() as conn:
        before = conn.execute(mcs.text(
            "SELECT COUNT(*) FROM parent_memory_settings WHERE user_id = :uid"),
            {"uid": user_id},
        ).scalar()
    assert before == 0, "precondition: the parent never wrote the switch themselves"
    mcs.enqueue_commit(session_id, reason_code=mcs.REASON_EXPLICIT_FINISH)
    worker.process_pending_once()

    with mcs.get_engine().connect() as conn:
        row = conn.execute(mcs.text(
            "SELECT memory_enabled, last_commit_at FROM parent_memory_settings "
            "WHERE user_id = :uid"), {"uid": user_id},
        ).first()
    assert row is not None, "the commit upserted the row"
    assert row[0] is True and row[1] is not None
    assert mcs.memory_enabled_for_user(user_id) is True


def test_retention_sweep_purges_stale_memory(client, monkeypatch, fake_ov_gateway, fake_ov_seen):
    monkeypatch.setenv("MINNA_MEMORY_RETENTION_DAYS", "30")
    user_id, _headers = login_and_consent(client, phone="+8613900002002")
    stale = datetime.now(timezone.utc) - timedelta(days=40)
    with mcs.get_session_factory()() as session:
        session.execute(mcs.text(
            "INSERT INTO parent_memory_settings (id, school_id, user_id, memory_enabled, "
            "last_commit_at, updated_at) VALUES ('pms_ret', 'sz_pilot', :uid, true, :old, :old) "
            "ON CONFLICT (user_id) DO UPDATE SET last_commit_at = EXCLUDED.last_commit_at"
        ), {"uid": user_id, "old": stale})
        session.commit()
    result = mcs.retention_sweep()
    assert result == {"retention_days": 30, "purged_parents": 1}
    assert fake_ov_seen["fs"] == [f"viking://user/{user_id}/memories/"]
    with mcs.get_engine().connect() as conn:
        gone = conn.execute(mcs.text(
            "SELECT COUNT(*) FROM parent_memory_settings WHERE user_id = :uid"), {"uid": user_id},
        ).scalar()
    assert gone == 0


# ---------------------------------------------------------------------------
# the redline as tests: content never leaks into logs or into the diff summary
# ---------------------------------------------------------------------------

def test_logs_carry_reason_codes_only(client, monkeypatch, fake_ov_gateway, fake_ov_seen, caplog):
    _enable(monkeypatch)
    _, session_id, _headers = _seed_conversation(client, turns=1)
    with caplog.at_level("INFO"):
        mcs.enqueue_commit(session_id, reason_code=mcs.REASON_EXPLICIT_FINISH)
        worker.process_pending_once()
    joined = " ".join(r.getMessage() for r in caplog.records)
    assert "不肯睡觉" not in joined and "辛苦了" not in joined


def test_memory_diff_route_returns_counts_only(client, monkeypatch, fake_ov_gateway, fake_ov_seen):
    _enable(monkeypatch)
    _, session_id, _ = _seed_conversation(client, turns=1)
    mcs.enqueue_commit(session_id, reason_code=mcs.REASON_EXPLICIT_FINISH)
    worker.process_pending_once()
    with mcs.get_engine().connect() as conn:
        archive_uri = conn.execute(mcs.text(
            "SELECT archive_uri FROM memory_commit_jobs WHERE session_id = :sid"),
            {"sid": session_id}).scalar()
    res = client.get(
        f"/api/v1/internal/ov/sessions/{session_id}/memory_diff",
        params={"archive_uri": archive_uri},
        headers=_internal_headers(),
    )
    assert res.status_code == 200
    summary = res.json()["result"]["summary"]
    assert summary["counts"] == {"adds": 1, "updates": 1}
    assert summary["memory_types"] == ["events", "profile"]
    assert summary["total_operations"] == 2
    # The reduced summary never carries the operation payloads (URIs/text).
    assert "memories/profile.md" not in json.dumps(summary)
    assert "operations" not in summary
