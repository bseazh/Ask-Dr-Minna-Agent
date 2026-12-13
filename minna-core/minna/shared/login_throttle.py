"""In-process login failure counter (WP2 step 4 / A9-3).

Spec A9-3: 10-minute window, lock after the 5th failure, ``429
TOO_MANY_ATTEMPTS`` from the 6th attempt on. Password login, registration and
OTP login share the same counter so switching account shapes cannot dodge it:
whenever the submitted account resolves to a user row, the caller keys the
counter by ``user_id`` (phone and username collapse onto the same bucket);
otherwise the normalised account string itself is the key.

State is in-process by design: multi-worker deployments each keep their own
counter, which caps the lockout's strength but keeps the hot path free of
database writes. Only hashed account keys ever reach the logs — never the
raw phone, username or password.

The clock is injectable (``login_throttle._now``) so tests shift the window
without sleeping.
"""
from __future__ import annotations

import logging
import time
from typing import Callable

from minna.shared.contracts import hash_text

logger = logging.getLogger("minna.login_throttle")

WINDOW_SECONDS = 600  # 10 minutes
MAX_FAILURES = 5  # the 5th failure locks; the 6th attempt gets 429

# Injectable monotonic clock; tests monkeypatch this attribute.
_now: Callable[[], float] = time.monotonic

# canonical account key -> failure timestamps inside the rolling window
_attempts: dict[str, list[float]] = {}


def _prune(stamps: list[float], now: float) -> list[float]:
    return [t for t in stamps if now - t < WINDOW_SECONDS]


def failure_count(account_key: str) -> int:
    """Failures inside the current window for a canonical account key."""
    now = _now()
    stamps = _prune(_attempts.get(account_key, []), now)
    if stamps:
        _attempts[account_key] = stamps
    else:
        _attempts.pop(account_key, None)
    return len(stamps)


def is_locked(account_key: str) -> bool:
    """True when another attempt must be answered with 429 without checking."""
    return failure_count(account_key) >= MAX_FAILURES


def record_failure(account_key: str) -> int:
    """Record one failed attempt; returns the window count (and logs a hash)."""
    now = _now()
    stamps = _prune(_attempts.get(account_key, []), now)
    stamps.append(now)
    _attempts[account_key] = stamps
    logger.info(
        "login_failure account_hash=%s window_failures=%d",
        hash_text(account_key),
        len(stamps),
    )
    return len(stamps)


def reset_attempts(account_key: str | None = None) -> None:
    """Clear one account's counter, or every counter when no key is given.

    Success logins and password resets (parent self-service and the ops
    reset both land in ``set_user_password``, G-4) call this.
    """
    if account_key is None:
        _attempts.clear()
    else:
        _attempts.pop(account_key, None)
