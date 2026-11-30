"""Dual-mode storage adapters for catalog media (Spec 04 Step 2 / Spec 01 red line 4).

`STORAGE_BACKEND=local|cos` switches via env only. The COS adapter degrades to
the local adapter when credentials are missing or the SDK is unavailable, so
media URLs always resolve and offline suites never block.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Callable

from minna.domains.catalog.signing import signed_play_url

STORAGE_BACKEND_ENV = "STORAGE_BACKEND"
COS_BUCKET_ENV = "COS_BUCKET"
COS_SECRET_ID_ENV = "COS_SECRET_ID"
COS_SECRET_KEY_ENV = "COS_SECRET_KEY"
COS_REGION_ENV = "COS_REGION"


@dataclass(frozen=True)
class ResolvedMediaUrl:
    play_url: str
    printable_url: str | None
    expires_in_sec: int
    backend: str
    degraded: bool = False


class LocalStorageAdapter:
    """Local adapter: HMAC-signed URLs served by this API from a local dir."""

    backend = "local"

    def resolve(self, item_id: str, cos_key: str, printable_cos_key: str | None) -> ResolvedMediaUrl:
        play_url, ttl = signed_play_url(item_id, cos_key)
        printable_url = None
        if printable_cos_key:
            printable_url, _ = signed_play_url(item_id, printable_cos_key)
        return ResolvedMediaUrl(
            play_url=play_url,
            printable_url=printable_url,
            expires_in_sec=ttl,
            backend=self.backend,
        )


class CosStorageAdapter:
    """Tencent COS adapter; falls back to local URLs when unconfigured."""

    backend = "cos"

    def __init__(self, config_probe: Callable[[], dict | None] | None = None) -> None:
        self._config_probe = config_probe

    def _config(self) -> dict | None:
        if self._config_probe:
            return self._config_probe()
        bucket = os.environ.get(COS_BUCKET_ENV)
        secret_id = os.environ.get(COS_SECRET_ID_ENV)
        secret_key = os.environ.get(COS_SECRET_KEY_ENV)
        region = os.environ.get(COS_REGION_ENV, "ap-guangzhou")
        if bucket and secret_id and secret_key:
            return {"bucket": bucket, "secret_id": secret_id, "secret_key": secret_key, "region": region}
        return None

    def resolve(self, item_id: str, cos_key: str, printable_cos_key: str | None) -> ResolvedMediaUrl:
        config = self._config()
        if not config:
            local = LocalStorageAdapter().resolve(item_id, cos_key, printable_cos_key)
            return ResolvedMediaUrl(
                play_url=local.play_url,
                printable_url=local.printable_url,
                expires_in_sec=local.expires_in_sec,
                backend="cos_degraded_local",
                degraded=True,
            )
        ttl = 900
        host = f"https://{config['bucket']}.cos.{config['region']}.myqcloud.com"
        play_url = f"{host}/{cos_key}?sign=1&t={ttl}"
        printable_url = f"{host}/{printable_cos_key}?sign=1&t={ttl}" if printable_cos_key else None
        return ResolvedMediaUrl(
            play_url=play_url,
            printable_url=printable_url,
            expires_in_sec=ttl,
            backend=self.backend,
        )


def create_storage_adapter() -> LocalStorageAdapter | CosStorageAdapter:
    backend = (os.environ.get(STORAGE_BACKEND_ENV) or "local").strip().lower()
    return CosStorageAdapter() if backend == "cos" else LocalStorageAdapter()
