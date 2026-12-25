"""Persistence + rules for survey entry and eval data (WP6.2c P5/P10).

P5/Q-4 — pre/post survey participation codes:

- The code is a random 12-char string (alphabet skips look-alike characters).
- Only the SHA-256 of the code is stored (``survey_participations.code_hash``);
  the plaintext is returned once, by the generation endpoint, and never again.
- Regenerating (same parent, same kind) replaces the hash, so the previous
  code stops working — one live code per (parent, kind).
- The questionnaire links (``schools.pretest_url`` / ``posttest_url``) are an
  ops configuration item; NULL simply hides the link on the parent card.

P10/Q-12 — evaluation data for ops:

- Aggregates from the session流水 summaries: session count, billable seconds,
  alert count and survey participants per school. No conversation content,
  no parent identifiers.
- The CSV export is de-identified and writes an ``eval_data_export`` audit
  line (same ``audit_logs`` trail as the other domains).
"""
from __future__ import annotations

import csv
import hashlib
import io
import secrets
from datetime import date, datetime, timedelta, timezone
from typing import Any

from sqlalchemy import text

from minna.db.session import get_engine, get_session_factory
from minna.shared.csv_safety import escape_csv_cell
from minna.shared.store import new_id

KINDS = ("pre", "post")

# 12-char random code; the alphabet drops 0/O, 1/I/L and other look-alikes.
CODE_ALPHABET = "23456789ABCDEFGHJKMNPQRSTUVWXYZ"
CODE_LENGTH = 12

# RF5: re-issuing the same (parent, kind) code inside this window is a 429
# (REGEN_RATE_LIMITED) — protects the plaintext-code surface from double-taps
# and accidental hammering. First issuance is exempt (no row yet).
REGEN_COOLDOWN_SECONDS = 30


class SurveyError(Exception):
    """Domain error translated to an HTTP status/detail payload by the router."""

    def __init__(self, status_code: int, code: str, **extra: Any) -> None:
        super().__init__(code)
        self.status_code = status_code
        self.payload: dict[str, Any] = {"code": code, **extra}


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _survey_today() -> date:
    """The survey gate's "today" — the school calendar date, fixed UTC+8.

    RF2/KI-23: same anchor and rationale as the pilot gate's ``_pilot_today``
    (D-F19-2): both pilot schools live at +8, so between UTC 16:00–24:00 the
    plain UTC date is still "yesterday" in school terms and windows were
    mis-dated by a full day. Deliberately NOT imported from
    ``safety_admin`` — the two modules are deployed artefacts of their own
    domains and keep their own anchors (same computation, no coupling).
    """
    return (_utcnow() + timedelta(hours=8)).date()


def _hash_code(code: str) -> str:
    return hashlib.sha256(code.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------
# P5: window + participation codes
# ---------------------------------------------------------------------------

def survey_window(school_id: str, *, today: date | None = None) -> dict[str, Any] | None:
    """The school's pilot window for the survey card, or None when unconfigured.

    Window semantics match the pilot gate (WP6.2b): ``started <= today <= ends``.
    ``today`` defaults to the school calendar date at UTC+8 (RF2/KI-23, via
    ``_survey_today`` — same anchor as the pilot gate's ``_pilot_today``).
    Paused only blocks NEW conversations (P6) — it does not close the survey
    window, so it is reported but never gates code issuance.
    """
    if today is None:
        today = _survey_today()
    with get_engine().connect() as conn:
        row = conn.execute(
            text(
                "SELECT pilot_started_at, pilot_ends_at, pretest_url, posttest_url "
                "FROM schools WHERE id = :sid"
            ),
            {"sid": school_id},
        ).mappings().first()
    if row is None:
        return None
    started = row["pilot_started_at"]
    ends = row["pilot_ends_at"]
    if started is None or ends is None:
        return None
    return {
        "pilot_started_at": started.isoformat(),
        "pilot_ends_at": ends.isoformat(),
        "pretest_url": row["pretest_url"],
        "posttest_url": row["posttest_url"],
        "in_window": bool(started <= today <= ends),
    }


def _ensure_window_open(school_id: str, *, today: date | None = None) -> None:
    window = survey_window(school_id, today=today)
    if window is None or not window["in_window"]:
        raise SurveyError(403, "SURVEY_WINDOW_CLOSED")


def code_status(school_id: str, user_id: str, *, today: date | None = None) -> dict[str, Any]:
    """Window + per-kind issue status for the parent card. Never a plaintext code."""
    window = survey_window(school_id, today=today)
    with get_engine().connect() as conn:
        rows = conn.execute(
            text(
                "SELECT kind, created_at FROM survey_participations WHERE user_id = :uid"
            ),
            {"uid": user_id},
        ).mappings().all()
    issued = {str(row["kind"]): row["created_at"] for row in rows}
    kinds: dict[str, Any] = {}
    for kind in KINDS:
        created = issued.get(kind)
        kinds[kind] = {
            "issued": created is not None,
            "issued_at": created.isoformat() if created is not None else None,
        }
    return {
        "school_id": school_id,
        "window": window,
        "kinds": kinds,
    }


def issue_code(
    school_id: str,
    user_id: str,
    kind: str,
    *,
    today: date | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Generate (or regenerate) the participation code for (parent, kind).

    Outside the pilot window (or unconfigured school) this is refused — the
    survey is a pilot-window activity. The plaintext code is returned exactly
    here; every later read only sees the stored SHA-256.

    RF5: a regenerate (row already exists for this (user, kind)) inside
    ``REGEN_COOLDOWN_SECONDS`` is refused with 429 ``REGEN_RATE_LIMITED``;
    the first issuance is exempt. The returned dict carries
    ``regenerated`` (insert vs update, via ``RETURNING (xmax = 0)``) so the
    router can audit it truthfully.
    """
    if kind not in KINDS:
        raise SurveyError(422, "INVALID_SURVEY_KIND")
    _ensure_window_open(school_id, today=today)
    if now is None:
        now = _utcnow()

    code = "".join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_LENGTH))
    code_hash = _hash_code(code)
    with get_session_factory()() as session:
        # Cooldown check + UPSERT on the same locked row (FOR UPDATE keeps a
        # concurrent double-tap from slipping past the check).
        existing = session.execute(
            text(
                "SELECT updated_at FROM survey_participations "
                "WHERE user_id = :uid AND kind = :kind FOR UPDATE"
            ),
            {"uid": user_id, "kind": kind},
        ).mappings().first()
        if existing is not None and (
            (now - existing["updated_at"]).total_seconds() < REGEN_COOLDOWN_SECONDS
        ):
            raise SurveyError(429, "REGEN_RATE_LIMITED")
        # UPSERT on the UNIQUE(user_id, kind): the new hash invalidates the
        # previous code for this kind. xmax is 0 only for a fresh INSERT —
        # an ON CONFLICT UPDATE row carries the locking xid.
        inserted = session.execute(
            text(
                "INSERT INTO survey_participations "
                "(id, school_id, user_id, kind, code_hash, updated_at) "
                "VALUES (:id, :sid, :uid, :kind, :chash, :now) "
                "ON CONFLICT (user_id, kind) DO UPDATE SET "
                "code_hash = EXCLUDED.code_hash, school_id = EXCLUDED.school_id, "
                "updated_at = :now "
                "RETURNING (xmax = 0) AS inserted"
            ),
            {
                "id": new_id("svy"),
                "sid": school_id,
                "uid": user_id,
                "kind": kind,
                "chash": code_hash,
                "now": now,
            },
        ).scalar_one()
        session.commit()
    return {"kind": kind, "code": code, "regenerated": not bool(inserted)}


# ---------------------------------------------------------------------------
# P10: eval aggregates + de-identified export
# ---------------------------------------------------------------------------

def eval_summary(school_id: str | None = None) -> list[dict[str, Any]]:
    """Per-school evaluation aggregates (Q-12: 会话流水汇总，不含原话).

    Buckets: parent count, session count, billable seconds, total alert
    count, distinct survey participants. Display/export only — nothing in
    the engine gates on these numbers.
    """
    with get_engine().connect() as conn:
        schools = conn.execute(
            text("SELECT id, name FROM schools ORDER BY id")
        ).mappings().all()
        parents = {
            str(row["school_id"]): int(row["n"])
            for row in conn.execute(
                text("SELECT school_id, count(*) AS n FROM users WHERE role = 'parent' GROUP BY school_id")
            ).mappings()
        }
        sessions = {
            str(row["school_id"]): (int(row["n"]), int(row["secs"]))
            for row in conn.execute(
                text(
                    "SELECT school_id, count(*) AS n, COALESCE(SUM(billable_seconds), 0) AS secs "
                    "FROM chat_sessions GROUP BY school_id"
                )
            ).mappings()
        }
        alerts = {
            str(row["school_id"]): int(row["n"])
            for row in conn.execute(
                text("SELECT school_id, count(*) AS n FROM safety_alerts GROUP BY school_id")
            ).mappings()
        }
        participants = {
            str(row["school_id"]): int(row["n"])
            for row in conn.execute(
                text(
                    "SELECT school_id, count(DISTINCT user_id) AS n "
                    "FROM survey_participations GROUP BY school_id"
                )
            ).mappings()
        }

    rows: list[dict[str, Any]] = []
    for school in schools:
        sid = str(school["id"])
        if school_id is not None and sid != school_id:
            continue
        n_sessions, secs = sessions.get(sid, (0, 0))
        rows.append(
            {
                "school_id": sid,
                "school_name": str(school["name"] or ""),
                "parent_count": parents.get(sid, 0),
                "session_count": n_sessions,
                "billable_seconds": secs,
                "alert_count": alerts.get(sid, 0),
                "survey_participants": participants.get(sid, 0),
            }
        )
    return rows


# The CSV carries school identity and counters only — no user_id, no phone,
# no conversation content (the same de-identification contract as the school
# summary export).
EVAL_CSV_COLUMNS = (
    "school_id",
    "school_name",
    "parent_count",
    "session_count",
    "billable_seconds",
    "alert_count",
    "survey_participants",
)


def export_eval_csv() -> tuple[str, int]:
    """De-identified CSV of :func:`eval_summary`. Returns (content, school_count).

    F25: every cell (header literals included — identity there, but the
    contract is "every cell") passes the shared formula-injection escape
    before it is written.
    """
    rows = eval_summary()
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow([escape_csv_cell(col) for col in EVAL_CSV_COLUMNS])
    for row in rows:
        writer.writerow([escape_csv_cell(row[col]) for col in EVAL_CSV_COLUMNS])
    return buf.getvalue(), len(rows)
