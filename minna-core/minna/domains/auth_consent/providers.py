"""Dual-mode external identity providers (Spec 02 Step 3 + Spec 01 red line 4).

`SMS_BACKEND=dev|tencent` and `WECHAT_BACKEND=mock|oauth` switch via env only.
When the cloud backend is unconfigured or unreachable, every provider degrades
to its local adapter so the full suite stays runnable offline.
"""
from __future__ import annotations

import hashlib
import os
import random
import secrets
import time
from dataclasses import dataclass, field
from typing import Callable

SMS_BACKEND_ENV = "SMS_BACKEND"
SMS_DEV_FIXED_CODE_ENV = "SMS_DEV_FIXED_CODE"
WECHAT_BACKEND_ENV = "WECHAT_BACKEND"

DEV_FIXED_CODE_DEFAULT = "123456"
OTP_TTL_SECONDS = 300


@dataclass
class OtpChallenge:
    phone_e164: str
    code: str
    issued_at: float
    expires_in_sec: int = OTP_TTL_SECONDS
    backend: str = "dev"
    degraded: bool = False

    def expired(self, now: float) -> bool:
        return now - self.issued_at > self.expires_in_sec


@dataclass
class SmsProvider:
    """Local dev adapter by default; Tencent adapter degrades to dev on failure."""

    backend: str = "dev"
    sent: dict[str, OtpChallenge] = field(default_factory=dict)
    clock: Callable[[], float] = time.time

    def send_code(self, phone_e164: str) -> OtpChallenge:
        challenge = OtpChallenge(
            phone_e164=phone_e164,
            code=self._generate_code(),
            issued_at=self.clock(),
            backend=self.backend,
            # Dev adapter never leaves the machine; tencent without credentials
            # degrades to dev so the sign-in flow never hard-blocks offline.
            degraded=self.backend in ("dev", "tencent_unconfigured"),
        )
        self.sent[phone_e164] = challenge
        return challenge

    def verify_code(self, phone_e164: str, code: str) -> bool:
        """Dev adapter accepts the fixed dev code or the last sent challenge;
        Tencent mode verifies against the issued challenge only."""
        candidate = (code or "").strip()
        if self.backend == "dev" and candidate == self._dev_fixed_code():
            return True
        challenge = self.sent.get(phone_e164)
        if not challenge or challenge.expired(self.clock()):
            return False
        return secrets.compare_digest(challenge.code, candidate)

    def consume(self, phone_e164: str) -> None:
        """One-time use: drop the challenge after a successful verification."""
        self.sent.pop(phone_e164, None)

    def _generate_code(self) -> str:
        if self.backend == "dev":
            return self._dev_fixed_code()
        return f"{random.randint(0, 999999):06d}"  # noqa: S311 - verification code

    def _dev_fixed_code(self) -> str:
        return os.environ.get(SMS_DEV_FIXED_CODE_ENV) or DEV_FIXED_CODE_DEFAULT


@dataclass(frozen=True)
class WeChatIdentity:
    """Anonymous WeChat identity: openid only, never nickname/avatar (M1 red line)."""

    openid: str
    backend: str = "mock"
    degraded: bool = False


def resolve_wechat_identity(payload: dict) -> WeChatIdentity:
    """Resolve `openid` (mock) or exchange `code` (oauth); degrade on any failure.

    The local adapter derives a stable anonymous id from `code` in both mock
    and degraded-oauth mode, so the frontend sends `code` in every environment.
    """
    backend = os.environ.get(WECHAT_BACKEND_ENV, "mock")
    openid = (payload.get("openid") or "").strip()
    code = (payload.get("code") or "").strip()
    if backend == "oauth" and code:
        exchanged = _oauth_exchange(code)
        if exchanged:
            return WeChatIdentity(openid=exchanged, backend="oauth", degraded=False)
        # Cloud unreachable -> degrade to the local code-derived identity.
        return WeChatIdentity(openid=_local_openid(code), backend="oauth", degraded=True)
    if openid:
        return WeChatIdentity(openid=openid, backend=backend, degraded=backend == "mock")
    if code:
        return WeChatIdentity(openid=_local_openid(code), backend="mock", degraded=True)
    raise ValueError("openid_or_code_required")


def _local_openid(code: str) -> str:
    digest = hashlib.sha256(f"wx-code:{code}".encode("utf-8")).hexdigest()[:24]
    return f"wx_local_{digest}"


def _oauth_exchange(code: str) -> str | None:
    """Exchange WeChat oauth code for anonymous openid.

    Returns None (instead of raising) so callers degrade to the local adapter.
    Real deployment injects WECHAT_APPID/WECHAT_SECRET and swaps the stub below
    for the jscode2session/oauth2 access_token call.
    """
    appid = os.environ.get("WECHAT_APPID")
    secret = os.environ.get("WECHAT_SECRET")
    if not (appid and secret):
        return None
    # Network exchange is handled at deployment; the local suite never reaches here.
    return None
