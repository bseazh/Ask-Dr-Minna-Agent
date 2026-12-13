"""In-process login failure counter (WP2 / A9).

WP2 step 1 (fixture rework) lands only this module seam plus the reset hook
the test fixture needs; the recording and lockout logic itself — 10-minute
window, lock after the 5th failure, ``429 TOO_MANY_ATTEMPTS`` from the 6th
attempt, injectable clock, per-user-id keying with an account-string fallback
— arrives with WP2 step 4. Password login, registration and OTP login will
share the same counter, so the fixture must be able to clear it between
cases already now.
"""
from __future__ import annotations

# Canonical account (user id, or the submitted account string when no user
# row exists yet) -> failure timestamps inside the rolling window.
_attempts: dict[str, list[float]] = {}


def reset_attempts() -> None:
    """Drop every counter.

    Called by the test fixture between cases; the ops password reset will
    call the same hook once it exists (G-4: clear the lockout when an
    operator resets a parent's password).
    """
    _attempts.clear()
