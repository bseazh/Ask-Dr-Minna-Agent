"""WP6.2c (P5/Q-4 + P10/Q-12): survey participation codes + eval data.

Q-4: the code is random, shown to the parent exactly once at generation
time, only its SHA-256 is stored, and regenerating invalidates the previous
code; issuance only happens inside the pilot window. Q-12: the eval page is
a per-school aggregate of the session流水 (counts/durations only), and the
CSV export is de-identified with an audit line.
"""
from __future__ import annotations

import csv
import io
from datetime import date, datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from minna.db.session import get_engine
from minna.domains.survey_eval import service
from minna.domains.survey_eval.service import _hash_code
from sqlalchemy import text

from tests.conftest import login_and_consent

SCHOOL = "sz_pilot"


def _survey_today():
    """RF2/KI-23: the survey gate's own date source, read at call time.

    Production ``survey_window`` derives "today" from ``service
    ._survey_today()`` — UTC+8, the same school-calendar anchor as the pilot
    gate's ``_pilot_today`` (D-F19-2). The previous helper (``_utc_today``)
    read the raw UTC date instead: between UTC 16:00–24:00 it ran one day
    BEHIND the production anchor, so windows computed from it straddled the
    real boundary and the suite wobbled (KI-23). Reading production's own
    anchor (at call time, not import time, so a suite crossing midnight
    cannot go stale) makes them deterministic again.
    """
    return service._survey_today()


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
    _set_window(str(_survey_today() - timedelta(days=7)), str(_survey_today() + timedelta(days=7)))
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
    _set_window(str(_survey_today() - timedelta(days=30)), str(_survey_today() - timedelta(days=1)))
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


def test_regenerate_invalidates_previous_code(client: TestClient, monkeypatch: pytest.MonkeyPatch):
    # RF5: the two issues must sit outside the 30s regenerate cooldown, so
    # the clock is frozen at t0 for the first and advanced past it for the
    # second (the cooldown itself is
    # test_regenerate_rate_limited_and_audited_truthfully's subject). The
    # window is anchored to the frozen instant's +8 date so the gate reads
    # it as open under the frozen clock.
    t0 = datetime(2026, 6, 16, 9, 0, 0, tzinfo=timezone.utc)
    school_today = (t0 + timedelta(hours=8)).date()
    _set_window(str(school_today - timedelta(days=1)), str(school_today + timedelta(days=1)))
    h = _issue_headers(client, "+861777020003")

    monkeypatch.setattr(service, "_utcnow", lambda: t0)
    first = client.post("/api/v1/survey/code", json={"kind": "post"}, headers=h).json()["code"]
    monkeypatch.setattr(service, "_utcnow", lambda: t0 + timedelta(seconds=31))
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
    _set_window(str(_survey_today() - timedelta(days=1)), str(_survey_today() + timedelta(days=1)))
    h = _issue_headers(client, "+861777020004")
    # unknown kind → 422 (Literal)
    assert client.post("/api/v1/survey/code", json={"kind": "mid"}, headers=h).status_code == 422
    # no token → 401
    assert client.post("/api/v1/survey/code", json={"kind": "pre"}).status_code in (401, 403)


def test_survey_window_day_boundaries(client: TestClient, monkeypatch: pytest.MonkeyPatch):
    """Window boundary semantics (RF2/KI-23), pinned anchor-independently.

    The service-level half goes through the ``today=`` injection seam, so the
    four day-boundary asserts hold whichever "today" production derives. The
    HTTP half proves the KI-23 fix: production must derive "today" at UTC+8
    (same anchor as the pilot gate), demonstrated against a frozen 17:00-UTC
    instant — at that instant the +8 calendar has already rolled over, while
    the old raw-UTC anchor was still on "yesterday" and mis-closed a window
    that had started today.
    """
    # -- service level, via the today= seam (anchor-agnostic) --
    _set_window("2026-06-16", "2026-06-30")
    assert service.survey_window(SCHOOL, today=date(2026, 6, 16))["in_window"] is True
    assert service.survey_window(SCHOOL, today=date(2026, 6, 30))["in_window"] is True
    assert service.survey_window(SCHOOL, today=date(2026, 6, 15))["in_window"] is False
    assert service.survey_window(SCHOOL, today=date(2026, 7, 1))["in_window"] is False

    # -- HTTP issue path --
    h = _issue_headers(client, "+861777020008")

    # window strictly in the +8 future → closed for the parent (403)
    future = service._utcnow().date() + timedelta(days=8)
    _set_window(str(future), str(future + timedelta(days=1)))
    res = client.post("/api/v1/survey/code", json={"kind": "pre"}, headers=h)
    assert res.status_code == 403, res.text
    assert res.json()["detail"]["code"] == "SURVEY_WINDOW_CLOSED"

    # KI-23: a window that STARTED today (+8 calendar) must be open at
    # 17:00 UTC — the +8 date has rolled over; raw UTC would still be on
    # "yesterday" and wrongly 403. Frozen clock keeps the case deterministic.
    frozen = datetime(2026, 6, 16, 17, 0, 0, tzinfo=timezone.utc)
    monkeypatch.setattr(service, "_utcnow", lambda: frozen)
    school_today = (frozen + timedelta(hours=8)).date()  # 2026-06-17
    _set_window(str(school_today), str(school_today + timedelta(days=7)))
    res = client.post("/api/v1/survey/code", json={"kind": "pre"}, headers=h)
    assert res.status_code == 200, res.text
    assert len(res.json()["code"]) == service.CODE_LENGTH


def test_regenerate_rate_limited_and_audited_truthfully(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
):
    """RF5: 30s regenerate cooldown + truthful ``regenerated`` audit.

    First issuance is exempt (no row yet → no cooldown); a repeat inside the
    cooldown is 429 ``REGEN_RATE_LIMITED``; after it elapses the regenerate
    succeeds and the audit line flips to ``regenerated: true``. The clock is
    frozen via the ``_utcnow`` seam so the 5s/31s spacing is exact.
    """
    t0 = datetime(2026, 6, 16, 9, 0, 0, tzinfo=timezone.utc)
    monkeypatch.setattr(service, "_utcnow", lambda: t0)
    school_today = (t0 + timedelta(hours=8)).date()
    _set_window(str(school_today - timedelta(days=1)), str(school_today + timedelta(days=1)))
    h = _issue_headers(client, "+861777020009")

    def _audits() -> list[dict]:
        with get_engine().connect() as conn:
            return [
                dict(r)
                for r in conn.execute(
                    text(
                        "SELECT detail FROM audit_logs "
                        "WHERE action = 'survey_code_issued' ORDER BY created_at"
                    )
                ).mappings()
            ]

    # first issuance: exempt from the cooldown, audited as NOT regenerated
    first = client.post("/api/v1/survey/code", json={"kind": "pre"}, headers=h)
    assert first.status_code == 200, first.text
    audits = _audits()
    assert len(audits) == 1
    assert audits[0]["detail"]["regenerated"] is False

    # t0+5s: same (parent, kind) inside the cooldown → 429
    monkeypatch.setattr(service, "_utcnow", lambda: t0 + timedelta(seconds=5))
    again = client.post("/api/v1/survey/code", json={"kind": "pre"}, headers=h)
    assert again.status_code == 429, again.text
    assert again.json()["detail"]["code"] == "REGEN_RATE_LIMITED"
    # the rate-limited attempt wrote no audit line
    assert len(_audits()) == 1

    # the OTHER kind stays independent: no cooldown across kinds
    other = client.post("/api/v1/survey/code", json={"kind": "post"}, headers=h)
    assert other.status_code == 200, other.text

    # t0+31s: cooldown elapsed → regenerate succeeds, audited truthfully
    monkeypatch.setattr(service, "_utcnow", lambda: t0 + timedelta(seconds=31))
    later = client.post("/api/v1/survey/code", json={"kind": "pre"}, headers=h)
    assert later.status_code == 200, later.text
    assert later.json()["code"] != first.json()["code"]
    audits = _audits()
    assert len(audits) == 3  # first + post-kind + post-cooldown; the 429 wrote none
    assert audits[-1]["detail"]["regenerated"] is True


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


def test_reviewer_can_read_eval_summary_and_export(client: TestClient):
    """RF1: the eval surfaces follow the house OPS+REVIEWER dual-role rule.

    The reviewer gains read access; the two existing contracts are pinned
    unchanged: parents stay 403, ops stays 200.
    """
    _seed_eval_rows()
    _, ops_h = login_and_consent(client, phone="+861777010013", role="ops")
    _, reviewer_h = login_and_consent(client, phone="+861777010014", role="reviewer")
    _, parent_h = login_and_consent(client, phone="+861777020007")

    # parents cannot read the eval data (unchanged)
    assert client.get("/api/v1/admin/eval-data", headers=parent_h).status_code == 403
    assert client.get("/api/v1/admin/eval-data/export", headers=parent_h).status_code == 403

    # ops keeps access (unchanged)
    assert client.get("/api/v1/admin/eval-data", headers=ops_h).status_code == 200
    assert client.get("/api/v1/admin/eval-data/export", headers=ops_h).status_code == 200

    # RF1: reviewer reads both
    res = client.get("/api/v1/admin/eval-data", headers=reviewer_h)
    assert res.status_code == 200, res.text
    assert res.json()["schools"][0]["school_id"]

    res = client.get("/api/v1/admin/eval-data/export", headers=reviewer_h)
    assert res.status_code == 200, res.text
    assert res.headers["content-type"].startswith("text/csv")


def test_csv_escapes_formula_leading_chars(client: TestClient):
    """F25: every exported eval cell passes the formula-injection escape.

    A school whose NAME carries a spreadsheet formula (ops-controlled field,
    but the export leaves the machine) must land with a ``'`` prefix; the
    same for any other risky leading char (``-``), matching the Task 0
    helper contract.
    """
    _seed_eval_rows()
    with get_engine().begin() as conn:
        conn.execute(
            text("UPDATE schools SET name = :n WHERE id = :sid"),
            {"n": '=HYPERLINK("http://evil.example")', "sid": SCHOOL},
        )
        conn.execute(
            text("UPDATE schools SET name = :n WHERE id = :sid"),
            {"n": "-负数开头也要转义", "sid": "mo_pilot"},
        )
    _, ops_h = login_and_consent(client, phone="+861777010015", role="ops")

    res = client.get("/api/v1/admin/eval-data/export", headers=ops_h)
    assert res.status_code == 200, res.text
    rows = {r[0]: r for r in csv.reader(io.StringIO(res.text))}
    assert rows[SCHOOL][1] == "'=HYPERLINK(\"http://evil.example\")"
    assert rows["mo_pilot"][1] == "'-负数开头也要转义"


def test_export_empty_school_list(client: TestClient):
    """Zero schools vs zero activity — the export must tell them apart.

    Schools present but no activity → one all-zero row per school. Schools
    table emptied in-body (``DELETE FROM schools``) → header-only body with
    ``school_count == 0`` in the audit line.
    """
    _, ops_h = login_and_consent(client, phone="+861777010016", role="ops")

    # schools exist, zero activity: one all-zero row per seeded school
    res = client.get("/api/v1/admin/eval-data/export", headers=ops_h)
    assert res.status_code == 200, res.text
    rows = list(csv.reader(io.StringIO(res.text)))
    assert rows[0] == list(service.EVAL_CSV_COLUMNS)
    assert len(rows) == 3  # header + sz_pilot + mo_pilot
    for row in rows[1:]:
        assert row[2:] == ["0", "0", "0", "0", "0"]

    # in-body DELETE FROM schools: header-only body, audit school_count == 0.
    # users/user_identities/consent_records still reference their school, and
    # the ops user must stay alive to authenticate the export — bypass the FK
    # for this one statement (test DB only; the connection is session-local
    # and the setting is reset before commit).
    with get_engine().connect() as conn:
        conn.execute(text("SET session_replication_role = replica"))
        conn.execute(text("DELETE FROM schools"))
        conn.execute(text("SET session_replication_role = DEFAULT"))
        conn.commit()

    res = client.get("/api/v1/admin/eval-data/export", headers=ops_h)
    assert res.status_code == 200, res.text
    assert res.text.splitlines() == [",".join(service.EVAL_CSV_COLUMNS)]

    with get_engine().connect() as conn:
        audits = conn.execute(
            text(
                "SELECT detail FROM audit_logs WHERE action = 'eval_data_export' "
                "ORDER BY created_at"
            )
        ).mappings().all()
    assert len(audits) == 2  # the first (2 schools) + the empty export
    assert audits[-1]["detail"] == {"school_count": 0}


def test_survey_code_issue_audited_without_code(client: TestClient):
    _set_window(str(_survey_today() - timedelta(days=1)), str(_survey_today() + timedelta(days=1)))
    h = _issue_headers(client, "+861777020006")
    code = client.post("/api/v1/survey/code", json={"kind": "pre"}, headers=h).json()["code"]

    with get_engine().connect() as conn:
        audits = conn.execute(
            text("SELECT detail FROM audit_logs WHERE action = 'survey_code_issued'")
        ).mappings().all()
    assert len(audits) == 1
    # the plaintext code never reaches the audit trail (log redline)
    assert code not in str(audits[0]["detail"])
