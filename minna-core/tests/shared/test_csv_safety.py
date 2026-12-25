"""CSV formula-injection escape helper — unit tests (no DB)."""
from __future__ import annotations

import pytest

from minna.shared.csv_safety import escape_csv_cell


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ('=HYPERLINK("x")', "'=HYPERLINK(\"x\")"),
        ("+86", "'+86"),
        ("-3", "'-3"),
        ("@cmd", "'@cmd"),
        ("深圳试点学校", "深圳试点学校"),
        (123, "123"),
        (None, ""),
        ("", ""),
    ],
    ids=[
        "hyperlink_formula",
        "plus_phone",
        "minus_number",
        "at_command",
        "chinese_text_unchanged",
        "int_no_prefix",
        "none_to_empty",
        "empty_to_empty",
    ],
)
def test_escape_csv_cell(raw: object, expected: str) -> None:
    assert escape_csv_cell(raw) == expected


def test_escape_csv_cell_tab_and_cr_prefix() -> None:
    assert escape_csv_cell("\tsum") == "'\tsum"
    assert escape_csv_cell("\rsum") == "'\rsum"
