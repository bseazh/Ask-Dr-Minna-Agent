from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from threading import Lock


class RawTurnLog:
    def __init__(
        self,
        *,
        enabled: bool,
        path: str,
        max_bytes: int,
        backup_count: int,
    ) -> None:
        self.enabled = enabled
        self.path = Path(path)
        self.max_bytes = max_bytes
        self.backup_count = backup_count
        self._lock = Lock()
        if enabled:
            self.path.parent.mkdir(parents=True, exist_ok=True)

    def write(self, *, trace_id: str, channel: str, role: str, content: str) -> None:
        if not self.enabled:
            return
        payload = {
            "timestamp": datetime.now(UTC).isoformat(),
            "trace_id": trace_id,
            "channel": channel,
            "role": role,
            "content": content,
        }
        line = json.dumps(payload, ensure_ascii=False, default=str) + "\n"
        with self._lock:
            self._rotate_if_needed(len(line.encode("utf-8")))
            with self.path.open("a", encoding="utf-8") as handle:
                handle.write(line)

    def _rotate_if_needed(self, incoming_bytes: int) -> None:
        if not self.path.exists() or self.path.stat().st_size + incoming_bytes <= self.max_bytes:
            return
        oldest = self.path.with_name(f"{self.path.name}.{self.backup_count}")
        oldest.unlink(missing_ok=True)
        for index in range(self.backup_count - 1, 0, -1):
            source = self.path.with_name(f"{self.path.name}.{index}")
            if source.exists():
                source.replace(self.path.with_name(f"{self.path.name}.{index + 1}"))
        self.path.replace(self.path.with_name(f"{self.path.name}.1"))
