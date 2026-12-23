"""WP6.1 (P4/G-13 — Spec DATA-2): parent-initiated delete/export requests.

The pipeline rides the legacy ``deletion_requests`` table with a new trigger
and a new state leg:

    parent POST /requests  ->  submitted  --ops accept-->  accepted
        (delete)                                 --purge worker-->  purged
        (export)                                 (stays accepted; ops download)

Contracts locked here:
- a freshly submitted request is NEVER drained by the purge worker (ops
  acceptance is the gate);
- a same-type open request blocks a duplicate (409);
- the export payload is structure only — account/consent/ledger/session
  counters, never dialogue text;
- the legacy consent-withdrawal pipeline (``trigger='withdraw_consent'``) is
  untouched by all of this.
"""
from __future__ import annotations

import json
import threading
from concurrent.futures import ThreadPoolExecutor

from sqlalchemy import text

from minna.db.session import get_session_factory
from minna.worker import data_purge

from db_helpers import db_rows
from minna.domains.parent_requests import service as parent_requests_service
from tests.conftest import login_and_consent


def _submit(client, headers, request_type: str):
    return client.post(
        "/api/v1/requests", json={"request_type": request_type}, headers=headers
    )


def _save_one_plan(client, headers) -> None:
    res = client.post(
        "/api/v1/plans",
        json={
            "session_id": "ses_w16_preq",
            "title": "睡前抚触",
            "detail": "三分钟背部抚触",
            "opt_in_confirmed": True,
        },
        headers=headers,
    )
    assert res.status_code == 200 and res.json()["saved"] is True


def _plan_rows_for(user_id: str) -> int:
    with get_session_factory()() as db:
        return int(
            db.execute(
                text("SELECT count(*) FROM action_plans WHERE user_id = :uid"),
                {"uid": user_id},
            ).scalar()
        )


def _request_row(request_id: str) -> dict:
    from db_helpers import db_rows

    return [
        row for row in db_rows("deletion_requests", order_by="requested_at, id")
        if row["id"] == request_id
    ][0]


def test_delete_request_full_pipeline(client):
    uid, headers = login_and_consent(client, phone="+8613800177101")
    _save_one_plan(client, headers)
    assert _plan_rows_for(uid) == 1

    # 1. parent submits -> submitted, and the worker must NOT touch it.
    res = _submit(client, headers, "delete")
    assert res.status_code == 201, res.text
    body = res.json()
    request_id = body["id"]
    assert body["status"] == "submitted"
    assert body["trigger"] == "parent_request"
    assert body["request_type"] == "delete"
    assert body["completed_at"] is None

    summary = data_purge.process_pending_once()
    assert all(row["request_id"] != request_id for row in summary["processed"])
    assert _request_row(request_id)["status"] == "submitted"
    assert _plan_rows_for(uid) == 1  # nothing purged behind the parent's back

    # 2. a same-type open request blocks a duplicate.
    dup = _submit(client, headers, "delete")
    assert dup.status_code == 409
    assert dup.json()["detail"]["code"] == "REQUEST_ALREADY_OPEN"

    # 3. ops acceptance is the only gate into the drain.
    _, ops_headers = login_and_consent(client, phone="+8613800177102", role="ops")
    accepted = client.post(f"/api/v1/admin/requests/{request_id}/accept", headers=ops_headers)
    assert accepted.status_code == 200, accepted.text
    assert accepted.json()["status"] == "accepted"

    # A non-ops caller can never accept; unknown ids are 404.
    denied = client.post(f"/api/v1/admin/requests/{request_id}/accept", headers=headers)
    assert denied.status_code == 403
    missing = client.post("/api/v1/admin/requests/preq_missing/accept", headers=ops_headers)
    assert missing.status_code == 404

    # 4. the worker drains the ACCEPTED request and physically purges.
    summary = data_purge.process_pending_once()
    mine = [row for row in summary["processed"] if row["request_id"] == request_id]
    assert mine, "the accepted parent request must be drained by this tick"

    row = _request_row(request_id)
    assert row["status"] == "purged"
    assert row["completed_at"] is not None
    assert _plan_rows_for(uid) == 0

    # The audit trail carries counts + trigger only, never content.
    with get_session_factory()() as db:
        detail = db.execute(
            text(
                "SELECT detail FROM audit_logs WHERE action = 'data_purge_completed' "
                "AND target_id = :uid ORDER BY created_at DESC LIMIT 1"
            ),
            {"uid": uid},
        ).scalar()
    assert detail["trigger"] == "parent_request"

    # 5. export type stays independent: still submittable after the delete
    #    completed (open-check is per type), and it is never drained.
    exp = _submit(client, headers, "export")
    assert exp.status_code == 201
    exp_id = exp.json()["id"]
    client.post(f"/api/v1/admin/requests/{exp_id}/accept", headers=ops_headers)
    again = data_purge.process_pending_once()
    assert all(row["request_id"] != exp_id for row in again["processed"])
    assert _request_row(exp_id)["status"] == "accepted"  # export never auto-purges


def test_export_payload_is_structure_only_and_gated(client):
    uid, headers = login_and_consent(client, phone="+8613800177103")
    _save_one_plan(client, headers)

    res = _submit(client, headers, "export")
    assert res.status_code == 201
    request_id = res.json()["id"]

    _, ops_headers = login_and_consent(client, phone="+8613800177104", role="ops")

    # Before acceptance the export is refused outright.
    early = client.get(f"/api/v1/admin/requests/{request_id}/export", headers=ops_headers)
    assert early.status_code == 409
    assert early.json()["detail"]["code"] == "REQUEST_NOT_ACCEPTED"

    client.post(f"/api/v1/admin/requests/{request_id}/accept", headers=ops_headers)
    payload = client.get(f"/api/v1/admin/requests/{request_id}/export", headers=ops_headers)
    assert payload.status_code == 200, payload.text
    body = payload.json()
    assert body["request_id"] == request_id
    assert body["account"]["user_id"] == uid
    assert isinstance(body["consent_history"], list) and body["consent_history"]
    assert "minute_ledger" in body and "sessions" in body
    assert "对话正文不出现在导出中" in body["note"]
    # Structure only: no message/content/turn keys anywhere in the payload.
    flat = json.dumps(body, ensure_ascii=False)
    for banned in ("messages", "chat_messages", "transcript", "content_text"):
        assert banned not in flat


def test_parent_lists_own_requests_me(client):
    _, headers = login_and_consent(client, phone="+8613800177105")
    assert client.get("/api/v1/requests/me", headers=headers).json() == {"requests": []}

    first = _submit(client, headers, "delete")
    second = _submit(client, headers, "export")
    assert first.status_code == 201 and second.status_code == 201

    mine = client.get("/api/v1/requests/me", headers=headers).json()["requests"]
    ids = {row["id"] for row in mine}
    assert {first.json()["id"], second.json()["id"]} <= ids
    assert all(row["trigger"] == "parent_request" for row in mine)


def test_ops_worklist_orders_submitted_first(client):
    _, ops_headers = login_and_consent(client, phone="+8613800177106", role="ops")
    _, parent_headers = login_and_consent(client, phone="+8613800177107")

    submitted = _submit(client, parent_headers, "delete").json()

    listing = client.get("/api/v1/admin/requests", headers=ops_headers)
    assert listing.status_code == 200
    rows = listing.json()["requests"]
    assert any(row["id"] == submitted["id"] for row in rows)

    only_open = client.get(
        "/api/v1/admin/requests?status=submitted", headers=ops_headers
    ).json()["requests"]
    assert all(row["status"] == "submitted" for row in only_open)


def test_unauthenticated_submission_rejected(client):
    assert client.post("/api/v1/requests", json={"request_type": "delete"}).status_code in (401, 403)


def test_legacy_withdraw_pipeline_untouched_by_parent_requests(client):
    """The withdraw path keeps its own trigger/status; parent requests never
    appear in the withdrawal queue and vice versa."""
    _, headers = login_and_consent(client, phone="+8613800177108")
    preq = _submit(client, headers, "delete")
    assert preq.status_code == 201

    w = client.post("/api/v1/consent/withdraw", headers=headers)
    assert w.status_code == 200

    withdraw_row = _request_row(w.json()["deletion_request_id"])
    assert withdraw_row["trigger"] == "withdraw_consent"
    assert withdraw_row["status"] == "pending"
    assert withdraw_row["request_type"] == "delete"  # column default, legacy shape

    # The parent-request queue does not see the withdrawal row (and there is
    # no accepted parent-request here for it to carry either).
    queued = parent_requests_service.fetch_accepted_delete_requests(limit=100)
    assert all(row["id"] != withdraw_row["id"] for row in queued)


def test_concurrent_same_type_requests_yield_one_row(client, monkeypatch):
    """D-F14-1: two same-type submissions that both pass the open-check before
    either inserts. The partial unique index is what forbids the second row."""
    _, headers = login_and_consent(client, phone="+8613800177109")
    real_check = parent_requests_service._has_open_request
    both_checked = threading.Barrier(2)

    def checked_together(session, user_id, request_type):
        found = real_check(session, user_id, request_type)
        both_checked.wait(timeout=10)  # neither request inserts before both have looked
        return found

    monkeypatch.setattr(parent_requests_service, "_has_open_request", checked_together)

    def submit() -> int:
        return client.post("/api/v1/requests", json={"request_type": "delete"}, headers=headers).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        statuses = sorted(f.result(timeout=20) for f in [pool.submit(submit) for _ in range(2)])

    assert statuses == [201, 409]
    # deletion_requests has no created_at — order by requested_at like the
    # other helpers in this file.
    rows = db_rows("deletion_requests", order_by="requested_at, id", where="trigger = 'parent_request'")
    assert len(rows) == 1 and rows[0]["status"] == "submitted"
