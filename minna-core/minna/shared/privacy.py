"""Personal-information masking for anything about to persist (P9 / Q-8).

One rule set, two consumers:

- conversation transcripts BEFORE they land in ``chat_messages``
  (``session_center.service.append_archive_message`` for the avatar/voice
  archive channel and ``sessions_ledger.persistence.insert_message`` for the
  text-chat channel) — Spec P9: phone numbers, ID numbers, e-mail addresses
  and bank-card-like digit runs never reach the transcript table;
- report generation (``minna.worker.report_gen``), which used to own this
  helper and now imports it from here.

Mobile numbers are masked even when typed with spaces or hyphens inside the
number and with a ``+86`` prefix — the separators and the prefix are replaced
along with the digits (号码内的空格/横线与 +86 前缀一并替换).

There is deliberately NO ``>=7-digit`` catch-all: student ids and order numbers
are not personal data and used to be mangled by it. Instead every sensitive
number has a dedicated rule — mainland mobile/landline, 18-digit id card,
bank card (16–19 digits), Macau mobile (6-prefix) and landline (28/29-prefix),
and +852/+853-prefixed numbers typed with separators. An 8-digit Hong Kong
number WITHOUT the +852 prefix is indistinguishable from a student id and is
therefore NOT masked (known issue, spec D-F22-2).

The replacement token is deliberately the same ``[已脱敏]`` the report path
has always produced, so masked transcripts read consistently everywhere.
"""
from __future__ import annotations

import re

_REDACTED = "[已脱敏]"

# Ordered rules; each match is replaced with _REDACTED. Bank-card, Macau and
# +852/+853-prefixed numbers all have dedicated rules — order matters, keep
# the regional prefixes ahead of the bare-number rules.
_PII_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("mobile", re.compile(r"(?<!\d)(?:\+?86[\s-]?)?1[3-9]\d(?:[\s-]?\d{4}){2}(?!\d)")),
    ("macau_mobile", re.compile(r"(?<!\d)(?:\+?853[\s-]?)?6\d{3}[\s-]?\d{4}(?!\d)")),
    ("macau_landline", re.compile(r"(?<!\d)(?:\+?853[\s-]?)?2[89]\d{2}[\s-]?\d{4}(?!\d)")),
    ("hk_intl", re.compile(r"(?<!\d)\+?852[\s-]?[2-9]\d{3}[\s-]?\d{4}(?!\d)")),
    ("landline", re.compile(r"(?<!\d)0\d{2,4}-?\d{6,8}(?!\d)")),
    ("id_card", re.compile(r"(?<!\d)\d{17}[0-9Xx](?!\d)")),
    ("email", re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")),
    ("bank_card", re.compile(r"(?<!\d)\d{16,19}(?!\d)")),
)


def redact_pii(text: str) -> str:
    """Mask phone numbers, emails, id-like digit runs before anything persists."""
    cleaned = text or ""
    for _name, pattern in _PII_RULES:
        cleaned = pattern.sub(_REDACTED, cleaned)
    return cleaned
