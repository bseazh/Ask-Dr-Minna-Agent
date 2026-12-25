"""CSV formula-injection escape helper shared by export paths (F25/F26)."""
from __future__ import annotations

from typing import Any

_RISKY_FIRST_CHARS = frozenset({"=", "+", "-", "@", "\t", "\r"})


def escape_csv_cell(value: Any) -> str:
    """Return a spreadsheet-safe CSV cell string.

    ``str(value)`` 后，首字符属于 ``= + - @ \\t \\r`` 时加 ``'`` 前缀，
    否则原样返回；``None`` → ``""``。
    """
    if value is None:
        return ""
    text = str(value)
    if text and text[0] in _RISKY_FIRST_CHARS:
        return "'" + text
    return text
