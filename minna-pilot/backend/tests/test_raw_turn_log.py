from __future__ import annotations

import json
from pathlib import Path

from app.core.raw_turn_log import RawTurnLog


def test_raw_turn_log_is_opt_in(tmp_path: Path) -> None:
    path = tmp_path / "raw-turns.jsonl"
    disabled = RawTurnLog(enabled=False, path=str(path), max_bytes=65_536, backup_count=2)
    disabled.write(trace_id="trace-1", channel="test", role="user", content="private text")
    assert not path.exists()

    enabled = RawTurnLog(enabled=True, path=str(path), max_bytes=65_536, backup_count=2)
    enabled.write(trace_id="trace-2", channel="test", role="user", content="exact question")
    payload = json.loads(path.read_text(encoding="utf-8"))
    assert payload["trace_id"] == "trace-2"
    assert payload["role"] == "user"
    assert payload["content"] == "exact question"


def test_raw_turn_log_rotates_before_exceeding_limit(tmp_path: Path) -> None:
    path = tmp_path / "raw-turns.jsonl"
    log = RawTurnLog(enabled=True, path=str(path), max_bytes=65_536, backup_count=2)
    content = "x" * 40_000
    log.write(trace_id="trace-1", channel="test", role="user", content=content)
    log.write(trace_id="trace-2", channel="test", role="assistant", content=content)

    assert path.exists()
    assert path.with_name("raw-turns.jsonl.1").exists()
