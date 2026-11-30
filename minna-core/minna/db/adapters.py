"""Dual-mode adapters (Spec 01 redline #4): local fallback keeps the pipeline testable
while the cloud provider is switched in via .env only.

- STORAGE_BACKEND=local|cos        -> file storage adapter
- SMS_BACKEND=dev|tencent          -> OTP provider
- KB_FALLBACK_MODE=local|selfhosted|strict -> knowledge retrieval fallback for brain
- WECHAT_BACKEND=mock|oauth        -> anonymous wechat identity
"""
from __future__ import annotations

import hashlib
import os
import re
from pathlib import Path
from typing import Protocol


def _env(key: str, default: str = "") -> str:
    return os.environ.get(key, default).strip()


class StorageAdapter(Protocol):
    def save(self, filename: str, content: bytes, prefix: str = "knowledge") -> tuple[str, str]:
        """Persist bytes, return (storage_key, checksum_sha256)."""
        ...

    def open(self, storage_key: str) -> bytes: ...

    def remove(self, storage_key: str) -> bool:
        """Best-effort delete; True when an actual stored object was removed."""
        ...

    def mode(self) -> str: ...


class LocalFileStorage:
    """Filesystem storage used for dev/tests and as the offline-safe default."""

    def __init__(self, root: str | None = None):
        self.root = Path(root or _env("MINNA_STORAGE_LOCAL_DIR", "/tmp/minna_storage"))

    def _resolve(self, storage_key: str) -> Path:
        safe = re.sub(r"[^A-Za-z0-9._/-]", "_", storage_key).lstrip("/")
        path = (self.root / safe).resolve()
        if not str(path).startswith(str(self.root.resolve())):
            raise ValueError("storage key escapes root")
        return path

    def save(self, filename: str, content: bytes, prefix: str = "knowledge") -> tuple[str, str]:
        digest = hashlib.sha256(content).hexdigest()
        key = f"{prefix}/{digest[:12]}_{Path(filename).name}"
        path = self._resolve(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        return key, digest

    def open(self, storage_key: str) -> bytes:
        return self._resolve(storage_key).read_bytes()

    def remove(self, storage_key: str) -> bool:
        path = self._resolve(storage_key)
        if not path.exists():
            return False
        path.unlink()
        return True

    def mode(self) -> str:
        return "local"


class CosStorage:
    """Tencent COS adapter. Real uploads activate automatically once COS_* env is set;
    until then it degrades to LocalFileStorage so the pipeline never blocks (Wave-1 note)."""

    def __init__(self):
        self._fallback = LocalFileStorage()
        self.bucket = _env("COS_BUCKET")
        self.secret_id = _env("COS_SECRET_ID")
        self.secret_key = _env("COS_SECRET_KEY")
        self.region = _env("COS_REGION", "ap-guangzhou")
        self.ready = bool(self.bucket and self.secret_id and self.secret_key)
        self.degrade_reason = "" if self.ready else "COS credentials not configured"

    def save(self, filename: str, content: bytes, prefix: str = "knowledge") -> tuple[str, str]:
        if not self.ready:
            return self._fallback.save(filename, content, prefix)
        # The cos-python-sdk-v5 dependency is intentionally not vendored in Wave 1;
        # wiring point for production uploads once COS is provisioned.
        raise NotImplementedError("COS backend selected but sdk wiring lands in Wave 4")

    def open(self, storage_key: str) -> bytes:
        if not self.ready:
            return self._fallback.open(storage_key)
        raise NotImplementedError("COS backend selected but sdk wiring lands in Wave 4")

    def remove(self, storage_key: str) -> bool:
        if not self.ready:
            return self._fallback.remove(storage_key)
        # Real COS object deletion ships with the Wave-4 sdk wiring; the DB row
        # is purged regardless, so the orphaned object stays benign until then.
        return False

    def mode(self) -> str:
        return "cos" if self.ready else f"local(degraded:{self.degrade_reason})"


_storage: StorageAdapter | None = None


def get_storage() -> StorageAdapter:
    global _storage
    if _storage is None:
        backend = _env("STORAGE_BACKEND", "local")
        _storage = CosStorage() if backend == "cos" else LocalFileStorage()
    return _storage


class OtpProvider(Protocol):
    def send_otp(self, phone_e164: str) -> str: ...


class DevOtpProvider:
    """Deterministic dev OTP so the whole stack is testable without SMS credits."""

    def send_otp(self, phone_e164: str) -> str:
        code = "123456" if not phone_e164.endswith("0000") else "000000"
        return code


class TencentSmsProvider:
    """Tencent Cloud SMS. Requires TENCENT_SMS_* env; raises a clear error otherwise."""

    def __init__(self):
        self.sdk_app_id = _env("TENCENT_SMS_SDK_APP_ID")
        self.sign_name = _env("TENCENT_SMS_SIGN_NAME")
        self.template_id = _env("TENCENT_SMS_TEMPLATE_ID")
        if not (self.sdk_app_id and self.sign_name and self.template_id):
            raise RuntimeError("SMS_BACKEND=tencent but TENCENT_SMS_* env is missing")

    def send_otp(self, phone_e164: str) -> str:
        # Wiring point for tencentcloud-sdk-python in Wave 4.
        raise NotImplementedError("Tencent SMS wiring lands in Wave 4")


def get_otp_provider() -> OtpProvider:
    return TencentSmsProvider() if _env("SMS_BACKEND", "dev") == "tencent" else DevOtpProvider()


class WechatIdentityAdapter(Protocol):
    def exchange(self, code: str) -> str: ...


class MockWechatAdapter:
    """Anonymous openid echo so login flows run without WeChat open-platform approval."""

    def exchange(self, code: str) -> str:
        return f"wx_mock_{hashlib.sha256(code.encode()).hexdigest()[:12]}"


class OauthWechatAdapter:
    def __init__(self):
        self.app_id = _env("WECHAT_APP_ID")
        self.secret = _env("WECHAT_APP_SECRET")
        if not (self.app_id and self.secret):
            raise RuntimeError("WECHAT_BACKEND=oauth but WECHAT_APP_ID/SECRET missing")

    def exchange(self, code: str) -> str:
        raise NotImplementedError("WeChat OAuth wiring lands in Wave 4")


def get_wechat_adapter() -> WechatIdentityAdapter:
    return OauthWechatAdapter() if _env("WECHAT_BACKEND", "mock") == "oauth" else MockWechatAdapter()
