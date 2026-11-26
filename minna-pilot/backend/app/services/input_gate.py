from __future__ import annotations

import re
from collections import deque
from dataclasses import dataclass
from hashlib import sha256
from threading import Lock

CONTROL_MESSAGE_PATTERNS = (
    r"^\*{0,2}\s*user has been silent for \d+(?:\.\d+)? seconds?\.?\s*\*{0,2}$",
    r"^\[?\s*user (?:is|was) silent(?: for \d+(?:\.\d+)? seconds?)?\.?\s*\]?$",
    r"^\*{0,2}\s*(?:silence|no speech detected)\s*\*{0,2}$",
)

PERSONA_ECHO_PATTERNS = (
    r"\bwhat would you like help with today\b",
    r"\bi['’]?m dr\.?\s*chau\b",
    r"\bit sounds as though\b",
)


@dataclass(frozen=True, slots=True)
class InputGateDecision:
    should_ignore: bool
    reason: str | None = None


class InputGate:
    def __init__(self) -> None:
        self._ignored_order: deque[str] = deque(maxlen=512)
        self._ignored_hashes: set[str] = set()
        self._lock = Lock()

    def inspect(self, text: str) -> InputGateDecision:
        normalised = " ".join(text.split()).strip()
        if not normalised:
            return InputGateDecision(True, "empty")
        lower = normalised.lower()
        if any(re.fullmatch(pattern, lower) for pattern in CONTROL_MESSAGE_PATTERNS):
            return InputGateDecision(True, "provider_control_message")
        if any(re.search(pattern, lower) for pattern in PERSONA_ECHO_PATTERNS):
            return InputGateDecision(True, "persona_echo")
        with self._lock:
            if self._hash(normalised) in self._ignored_hashes:
                return InputGateDecision(True, "previously_ignored")
        return InputGateDecision(False)

    def mark_ignored(self, text: str) -> None:
        fingerprint = self._hash(" ".join(text.split()).strip())
        with self._lock:
            if fingerprint in self._ignored_hashes:
                return
            if len(self._ignored_order) == self._ignored_order.maxlen:
                expired = self._ignored_order.popleft()
                self._ignored_hashes.discard(expired)
            self._ignored_order.append(fingerprint)
            self._ignored_hashes.add(fingerprint)

    def valid_history(self, history: list[dict[str, str]]) -> list[dict[str, str]]:
        valid: list[dict[str, str]] = []
        for message in history:
            role = message.get("role", "")
            content = message.get("content", "").strip()
            if role not in {"user", "assistant"} or not content:
                continue
            if role == "user" and self.inspect(content).should_ignore:
                continue
            valid.append({"role": role, "content": content})
        return valid

    @staticmethod
    def _hash(text: str) -> str:
        return sha256(text.lower().encode()).hexdigest()
