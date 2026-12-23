"""WP6.2c (P5/Q-4 + P10/Q-12): survey participation codes + eval data.

Q-4: the code is random, shown to the parent exactly once at generation
time, only its SHA-256 is stored, and regenerating invalidates the previous
code; issuance only happens inside the pilot window. Q-12: the eval page is
a per-school aggregate of the session流水 (counts/durations only), and the
CSV export is de-identified with an audit line.
"""
from __future__ import annotations

from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from minna.db.session import get_engine
from minna.domains.survey_eval import service
from minna.domains.survey_eval.service import _hash_code
from sqlalchemy import text

from tests.conftest import login_and_consent

SCHOOL = "sz_pilot"


def _utc_today():
    """N4 fix: the survey gate's own date source, read at call time.

    Production ``survey_window`` derives "today" from ``service._utcnow()
    .date()`` (UTC — verified at service.py). The old module constant
    ``TODAY = date.today()`` read the machine-local date instead: on a UTC+8
    host between 16:00–24:00 UTC it runs one day AHEAD of the production
    anchor, so ``test_issue_code_outside_window_403``'s "past" window ended
    exactly on the production today → in-window → 200 instead of 403.
    Computing the windows from production's own anchor (and at call time,
    not import time, so a suite crossing UTC midnight cannot go stale) makes
    them deterministic.
    """
    return service._utcnow().date()


@pytest.fixture(autouse=True)
def reset_pilot_window():
    """The shared fixture truncates business tables but keeps ``schools`` —
    restore the pilot columns every test here touches."""
    yield
    with get_engine().begin() as conn:
        conn.execute(
            text(
                "UPDATE schools SET pilot_started_at = NULL, pilot_ends_at = NULL, "
                "pretest_url = NULL, posttest_url = NULL"
            )
        )


def _set_window(started: str, ends: str) -> None:
    with get_engine().begin() as conn:
        conn.execute(
            text("UPDATE schools SET pilot_started_at = :s, pilot_ends_at = :e WHERE id = :sid"),
            {"s": started, "e": ends, "sid": SCHOOL},
        )


def _issue_headers(client: TestClient, phone: str) -> dict[str, str]:
    _, headers = login_and_consent(client, phone=phone)
    return headers


# ---------------------------------------------------------------------------
# P5: window + codes
# ---------------------------------------------------------------------------

def test_status_and_issue_code_in_window(client: TestClient):
    _set_window(str(_utc_today() - timedelta(days=7)), str(_utc_today() + timedelta(days=7)))
    h = _issue_headers(client, "+861777020001")

    status = client.get("/api/v1/survey/status", headers=h)
    assert status.status_code == 200, status.text
    body = status.json()
    assert body["window"]["in_window"] is True
    assert body["kinds"]["pre"]["issued"] is False
    assert body["kinds"]["post"]["issued"] is False
    # status never carries a plaintext code
    assert "code" not in body

    issued = client.post("/api/v1/survey/code", json={"kind": "pre"}, headers=h)
    assert issued.status_code == 200, issued.text
    code = issued.json()["code"]
    assert len(code) == service.CODE_LENGTH
    assert set(code) <= set(service.CODE_ALPHABET)

    # stored hash matches the plaintext exactly once; raw code never stored
    with get_engine().connect() as conn:
        row = conn.execute(
            text(
                "SELECT code_hash, school_id, kind FROM survey_participations "
                "WHERE user_id = (SELECT id FROM users WHERE phone_e164 = :p)"
            ),
            {"p": "+861777020001"},
        ).mappings().one()
    assert row["code_hash"] == _hash_code(code)
    assert row["school_id"] == SCHOOL
    assert row["kind"] == "pre"

    after = client.get("/api/v1/survey/status", headers=h).json()
    assert after["kinds"]["pre"]["issued"] is True
    assert after["kinds"]["pre"]["issued_at"] is not None
    assert after["kinds"]["post"]["issued"] is False


def test_issue_code_outside_window_403(client: TestClient):
    # window entirely in the past
    _set_window(str(_utc_today() - timedelta(days=30)), str(_utc_today() - timedelta(days=1)))
    h = _issue_headers(client, "+861777020002")
    res = client.post("/api/v1/survey/code", json={"kind": "pre"}, headers=h)
    assert res.status_code == 403, res.text
    assert res.json()["detail"]["code"] == "SURVEY_WINDOW_CLOSED"

    # unconfigured school (NULL window) is equally closed
    with get_engine().begin() as conn:
        conn.execute(
            text("UPDATE schools SET pilot_started_at = NULL, pilot_ends_at = NULL WHERE id = :sid"),
            {"sid": SCHOOL},
        )
    res = client.post("/api/v1/survey/code", json={"kind": "pre"}, headers=h)
    assert res.status_code == 403

    # nothing was written
    with get_engine().connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM survey_participations")).scalar_one() == 0


def test_regenerate_invalidates_previous_code(client: TestClient):
    _set_window(str(_utc_today() - timedelta(days=1)), str(_utc_today() + timedelta(days=1)))
    h = _issue_headers(client, "+861777020003")

    first = client.post("/api/v1/survey/code", json={"kind": "post"}, headers=h).json()["code"]
    second = client.post("/api/v1/survey/code", json={"kind": "post"}, headers=h).json()["code"]
    assert first != second

    with get_engine().connect() as conn:
        rows = conn.execute(
            text(
                "SELECT code_hash FROM survey_participations "
                "WHERE user_id = (SELECT id FROM users WHERE phone_e164 = :p)"
            ),
            {"p": "+861777020003"},
        ).mappings().all()
    # UPSERT on UNIQUE(user_id, kind): one row, holding only the newest hash —
    # the previous code no longer matches anything stored.
    assert len(rows) == 1
    assert rows[0]["code_hash"] == _hash_code(second)
    assert rows[0]["code_hash"] != _hash_code(first)

    # the two kinds stay independent rows
    client.post("/api/v1/survey/code", json={"kind": "pre"}, headers=h)
    with get_engine().connect() as conn:
        assert conn.execute(
            text(
                "SELECT count(*) FROM survey_participations "
                "WHERE user_id = (SELECT id FROM users WHERE phone_e164 = :p)"
            ),
            {"p": "+861777020003"},
        ).scalar_one() == 2


def test_survey_code_kind_validation_and_auth(client: TestClient):
    _set_window(str(_utc_today() - timedelta(days=1)), str(_utc_today() + timedelta(days=1)))
    h = _issue_headers(client, "+861777020004")
    # unknown kind → 422 (Literal)
    assert client.post("/api/v1/survey/code", json={"kind": "mid"}, headers=h).status_code == 422
    # no token → 401
    assert client.post("/api/v1/survey/code", json={"kind": "pre"}).status_code in (401, 403)


# ---------------------------------------------------------------------------
# P10: eval aggregates + export
# ---------------------------------------------------------------------------

def _seed_eval_rows() -> None:
    with get_engine().begin() as conn:
        parent_id = conn.execute(
            text("INSERT INTO users (id, school_id, role) VALUES ('u_eval', :sid, 'parent') RETURNING id"),
            {"sid": SCHOOL},
        ).scalar_one()
        conn.execute(
            text(
                "INSERT INTO chat_sessions (id, school_id, user_id, mode, billable_seconds) "
                "VALUES ('cs_eval_a', :sid, :uid, 'text', 120), "
                "('cs_eval_b', :sid, :uid, 'audio_only', 30)"
            ),
            {"sid": SCHOOL, "uid": parent_id},
        )
        conn.execute(
            text(
                "INSERT INTO safety_alerts (id, school_id, user_id, alert_type) "
                "VALUES ('alt_eval', :sid, :uid, 'other')"
            ),
            {"sid": SCHOOL, "uid": parent_id},
        )
        conn.execute(
            text(
                "INSERT INTO survey_participations (id, school_id, user_id, kind, code_hash) "
                "VALUES ('svy_eval', :sid, :uid, 'pre', :chash)"
            ),
            {"sid": SCHOOL, "uid": parent_id, "chash": "a" * 64},
        )


def test_eval_data_numbers_and_permissions(client: TestClient):
    _seed_eval_rows()
    _, ops_h = login_and_consent(client, phone="+861777010003", role="ops")
    _, parent_h = login_and_consent(client, phone="+861777020005")

    # parents cannot read the eval data (ops-only)
    assert client.get("/api/v1/admin/eval-data", headers=parent_h).status_code == 403
    assert client.get("/api/v1/admin/eval-data/export", headers=parent_h).status_code == 403

    res = client.get("/api/v1/admin/eval-data", headers=ops_h)
    assert res.status_code == 200, res.text
    schools = {row["school_id"]: row for row in res.json()["schools"]}
    row = schools[SCHOOL]
    assert row["session_count"] >= 2
    assert row["billable_seconds"] >= 150
    assert row["alert_count"] >= 1
    assert row["survey_participants"] >= 1
    assert row["parent_count"] >= 1


def test_eval_export_csv_deidentified_and_audited(client: TestClient):
    _seed_eval_rows()
    _, ops_h = login_and_consent(client, phone="+861777010004", role="ops")

    res = client.get("/api/v1/admin/eval-data/export", headers=ops_h)
    assert res.status_code == 200, res.text
    assert res.headers["content-type"].startswith("text/csv")
    header = res.text.splitlines()[0]
    assert header == ",".join(service.EVAL_CSV_COLUMNS)
    # de-identified: no user_id / phone / message columns anywhere in the payload
    for forbidden in ("user_id", "phone", "message", "content", "code_hash"):
        assert forbidden not in res.text
    assert "u_eval" not in res.text

    # export wrote exactly one audit line, counters only
    with get_engine().connect() as conn:
        audits = conn.execute(
            text("SELECT detail FROM audit_logs WHERE action = 'eval_data_export'")
        ).mappings().all()
    assert len(audits) == 1
    assert set(audits[0]["detail"].keys()) == {"school_count"}


def test_survey_code_issue_audited_without_code(client: TestClient):
    _set_window(str(_utc_today() - timedelta(days=1)), str(_utc_today() + timedelta(days=1)))
    h = _issue_headers(client, "+861777020006")
    code = client.post("/api/v1/survey/code", json={"kind": "pre"}, headers=h).json()["code"]

    with get_engine().connect() as conn:
        audits = conn.execute(
            text("SELECT detail FROM audit_logs WHERE action = 'survey_code_issued'")
        ).mappings().all()
    assert len(audits) == 1
    # the plaintext code never reaches the audit trail (log redline)
    assert code not in str(audits[0]["detail"])
