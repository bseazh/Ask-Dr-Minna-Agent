"""P9 (Q-8) · masking before persistence — transcripts and durable memory.

Spec P9: phone numbers, ID numbers, e-mail addresses and bank-card-like digit
runs must be masked BEFORE a conversation utterance lands in ``chat_messages``.
Both transcript write paths in the codebase are covered here, plus the
durable-memory write (D-F22-3):

- text chat: ``POST /api/v1/sessions/{id}/messages`` →
  ``sessions_ledger.persistence.insert_message``;
- avatar/voice archive: ``POST /api/v1/internal/sessions/{id}/messages`` →
  ``session_center.service.append_archive_message``;
- durable memory: ``session_center.service.put_memory`` masks ``facts``
  (recursively, via ``redact_pii_deep``) and ``summary`` before they reach
  ``session_memory``.

Note the text-chat endpoint echoes the RAW utterance back (response contract
unchanged) — masking applies to what persists, not to the response.

The masking helper itself lives in ``minna.shared.privacy`` (moved there from
the report generator, which keeps using it — the report row must stay clean
even when a masked transcript is replayed).
"""
from __future__ import annotations

import json

import pytest
from sqlalchemy import text

from minna.db.session import get_session_factory
from minna.domains.session_center import service as center
from tests.conftest import login_and_consent

PHONE = "13812345678"
ID_CARD = "440301199001011234"
EMAIL = "parent@example.com"
BANK_CARD = "6222020200112233445"
MessyUtterance = f"孩子不肯起床。回拨我 {PHONE}，证件 {ID_CARD}，邮箱 {EMAIL}，卡号 {BANK_CARD}"
MaskedUtterance = "孩子不肯起床。回拨我 [已脱敏]，证件 [已脱敏]，邮箱 [已脱敏]，卡号 [已脱敏]"


def _create_session(client, headers) -> str:
    res = client.post("/api/v1/sessions/admit", json={"mode": "audio_only"}, headers=headers)
    assert res.status_code == 200, res.text
    return res.json()["session_id"]


def _stored_contents(session_id: str) -> list[str]:
    with get_session_factory()() as db:
        rows = db.execute(
            text(
                "SELECT content FROM chat_messages WHERE session_id = :sid "
                "ORDER BY created_at, id"
            ),
            {"sid": session_id},
        ).all()
    return [row[0] for row in rows]


def test_text_chat_transcript_is_masked_before_persist(client):
    """The text-chat channel masks PII in the DB row; the endpoint itself
    echoes the RAW text back — only the row stored in ``chat_messages`` is
    masked, and the raw numbers never reach it."""
    _, headers = login_and_consent(client, phone="+8617770088001")
    sid = _create_session(client, headers)

    res = client.post(
        f"/api/v1/sessions/{sid}/messages",
        json={"role": "parent", "content": MessyUtterance},
        headers=headers,
    )
    assert res.status_code == 200
    assert res.json()["message_id"]
    # The endpoint echoes what was just said (response contract unchanged);
    # the DB row is the masked one — that is what P9 requires.
    stored = _stored_contents(sid)
    assert stored, "message row must exist"
    assert stored[-1] == MaskedUtterance
    joined = "\n".join(stored)
    for raw in (PHONE, ID_CARD, EMAIL, BANK_CARD):
        assert raw not in joined, f"raw {raw} must not persist"
    assert "[已脱敏]" in joined


def test_avatar_archive_transcript_is_masked_before_persist(client, monkeypatch):
    """The internal archive channel (avatar/voice turns) masks PII too —
    both write paths share one rule set, neither can be forgotten."""
    monkeypatch.setenv("MINNA_CORE_INTERNAL_TOKEN", "core-internal-token")
    _, headers = login_and_consent(client, phone="+8617770088002")
    sid = _create_session(client, headers)

    res = client.post(
        f"/api/v1/internal/sessions/{sid}/messages",
        json={"role": "parent", "content": MessyUtterance},
        headers={"X-Internal-Token": "core-internal-token"},
    )
    assert res.status_code == 200, res.text
    assert res.json()["persisted"] is True

    joined = "\n".join(_stored_contents(sid))
    for raw in (PHONE, ID_CARD, EMAIL, BANK_CARD):
        assert raw not in joined, f"raw {raw} must not persist"
    assert "[已脱敏]" in joined


def test_clean_text_is_stored_verbatim(client):
    """Masking must not mangle ordinary conversation text (no false positives)."""
    _, headers = login_and_consent(client, phone="+8617770088003")
    sid = _create_session(client, headers)
    plain = "孩子早上不肯起床，我们试了图表打卡的办法，这周好了一些。"

    res = client.post(
        f"/api/v1/sessions/{sid}/messages",
        json={"role": "parent", "content": plain},
        headers=headers,
    )
    assert res.status_code == 200
    assert _stored_contents(sid)[-1] == plain


@pytest.mark.parametrize(
    "utterance,expected",
    [
        ("回拨 138-1234-5678", "回拨 [已脱敏]"),
        ("回拨 138 1234 5678", "回拨 [已脱敏]"),
        ("回拨 +86 138 1234 5678", "回拨 [已脱敏]"),
        ("回拨+8613812345678", "回拨[已脱敏]"),
        ("电话 13812345678。", "电话 [已脱敏]。"),  # guard: the plain form keeps working
    ],
    ids=["hyphen", "space", "plus86-space", "plus86-contiguous", "plain"],
)
def test_mask_phone_with_separators(client, utterance, expected):
    """D-F22-1: a mobile number typed with separators must not reach the DB."""
    _, headers = login_and_consent(client, phone="+8617770088010")
    sid = _create_session(client, headers)

    res = client.post(
        f"/api/v1/sessions/{sid}/messages",
        json={"role": "parent", "content": utterance},
        headers=headers,
    )
    assert res.status_code == 200
    assert _stored_contents(sid)[-1] == expected


@pytest.mark.parametrize(
    "utterance",
    [
        "孩子学号 20250101，在三年级。",
        "订单号 123456789012 已付款。",
        "书单编号 860123456789012，下周到。",
    ],
    ids=["student-id-8", "order-12", "order-15"],
)
def test_long_digit_ids_not_false_positive(client, utterance):
    """D-F22-2: long digit runs that are not a phone / ID / card stay verbatim."""
    _, headers = login_and_consent(client, phone="+8617770088011")
    sid = _create_session(client, headers)

    res = client.post(
        f"/api/v1/sessions/{sid}/messages",
        json={"role": "parent", "content": utterance},
        headers=headers,
    )
    assert res.status_code == 200
    assert _stored_contents(sid)[-1] == utterance


@pytest.mark.parametrize(
    "utterance,expected",
    [
        ("卡号 6222020200112233445", "卡号 [已脱敏]"),  # 19 digits — used to rely on long_digits
        ("卡号 6222020200112233", "卡号 [已脱敏]"),    # 16 digits
        ("澳门手机 66123456", "澳门手机 [已脱敏]"),       # 8-digit Macau mobile
        ("澳门固话 28123456", "澳门固话 [已脱敏]"),       # 8-digit Macau landline
        ("+853 6123 4567", "[已脱敏]"),
        ("85361234567", "[已脱敏]"),
        ("香港 +852 9123 4567", "香港 [已脱敏]"),
    ],
    ids=["card-19", "card-16", "mo-mobile", "mo-landline", "mo-plus-space", "mo-contiguous", "hk-plus"],
)
def test_sensitive_numbers_stay_masked_without_long_digits(utterance, expected):
    """The other half of D-F22-2: dropping long_digits must not expose the
    numbers it was catching by accident (bank cards, Macau numbers)."""
    from minna.shared.privacy import redact_pii

    assert redact_pii(utterance) == expected


def test_redact_pii_is_idempotent_and_accepts_fullwidth_space():
    from minna.shared.privacy import redact_pii

    once = redact_pii("回拨 138\u30001234\u30005678")
    assert once == "回拨 [已脱敏]"
    assert redact_pii(once) == once


def test_put_memory_redacts_facts_and_summary(client):
    """D-F22-3: facts are literal parent-word fragments; nothing reaches
    session_memory until it has been through the same rule set as transcripts."""
    _, headers = login_and_consent(client, phone="+8617770088012")
    sid = _create_session(client, headers)

    center.put_memory(
        session_id=sid,
        stage="stage_4_advice",
        facts={
            "core_issue": "回拨 13812345678",
            "key_facts": ["电话 138-1234-5678", "孩子5岁"],
            "slots": {"child_age": "5岁", "relation_context": "妈妈 13912345678"},
            "turn_count": 3,
        },
        summary="家长留下手机号 13812345678",
    )

    memory = center.get_memory(sid)
    flat = json.dumps(memory, ensure_ascii=False)
    for raw in ("13812345678", "138-1234-5678", "13912345678"):
        assert raw not in flat, f"raw {raw} reached session_memory"
    assert memory["facts"]["core_issue"] == "回拨 [已脱敏]"
    assert memory["facts"]["key_facts"] == ["电话 [已脱敏]", "孩子5岁"]   # non-PII values stay verbatim
    assert memory["facts"]["slots"]["relation_context"] == "妈妈 [已脱敏]"
    assert memory["facts"]["turn_count"] == 3                               # non-string values untouched
    assert memory["summary"] == "家长留下手机号 [已脱敏]"


def test_internal_memory_write_endpoint_is_redacted(client, monkeypatch):
    """The brain reaches put_memory over the internal route; it gets the same treatment."""
    monkeypatch.setenv("MINNA_CORE_INTERNAL_TOKEN", "core-internal-token")
    _, headers = login_and_consent(client, phone="+8617770088013")
    sid = _create_session(client, headers)

    res = client.put(
        f"/api/v1/internal/sessions/{sid}/memory",
        json={"stage": "stage_4_advice", "facts": {"core_issue": "回拨 13812345678"}, "summary": "留 13812345678"},
        headers={"X-Internal-Token": "core-internal-token"},
    )
    assert res.status_code == 200, res.text
    assert "13812345678" not in json.dumps(center.get_memory(sid), ensure_ascii=False)
