"""Dual-mode object storage adapter for payment proof uploads (M12).

Primary backend is Tencent COS; when the COS SDK or credentials are missing
the factory transparently degrades to a local filesystem store so the whole
verification flow stays testable offline. Switching to the real service only
requires env vars (no code change):

    PROOF_STORAGE_MODE = auto | local | cos
    COS_SECRET_ID / COS_SECRET_KEY / COS_BUCKET / COS_REGION
    PROOF_LOCAL_DIR    (local backend root, defaults to <repo>/data/proofs)
"""
from __future__ import annotations

import os
import re
import shutil
from pathlib import Path
from typing import Protocol
from uuid import uuid4

_UNSAFE_FILENAME = re.compile(r"[^A-Za-z0-9._-]+")


class ProofStorage(Protocol):
    """Minimal storage surface shared by both backends."""

    mode: str

    def save(self, filename: str, content: bytes) -> str:
        """Persist bytes and return the storage key (cos_key)."""
        ...

    def delete(self, key: str) -> bool:
        """Physically remove the object; return True when something was removed."""
        ...

    def open(self, key: str) -> bytes:
        """Read the object back (used by ops review preview)."""
        ...


def _safe_key(filename: str) -> str:
    stem = Path(filename).name or "receipt"
    safe = _UNSAFE_FILENAME.sub("_", stem)[:80] or "receipt"
    return f"proofs/{uuid4().hex[:12]}_{safe}"


class LocalProofStorage:
    """Filesystem backend; the always-available fallback for tests and dev."""

    def __init__(self, root: str | os.PathLike[str]) -> None:
        self.root = Path(root)
        self.mode = "local"

    def save(self, filename: str, content: bytes) -> str:
        key = _safe_key(filename)
        path = self.root / key
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        return key

    def delete(self, key: str) -> bool:
        path = self.root / key
        if path.is_file():
            path.unlink()
            return True
        return False

    def open(self, key: str) -> bytes:
        return (self.root / key).read_bytes()


class CosProofStorage:
    """Tencent COS backend built on the official SDK, loaded lazily."""

    def __init__(self, secret_id: str, secret_key: str, bucket: str, region: str) -> None:
        from qcloud_cos import CosConfig, CosS3Client  # imported lazily: optional dep

        config = CosConfig(Region=region, SecretId=secret_id, SecretKey=secret_key)
        self._client = CosS3Client(config)
        self._bucket = bucket
        self.mode = "cos"

    def save(self, filename: str, content: bytes) -> str:
        key = _safe_key(filename)
        self._client.put_object(Bucket=self._bucket, Key=key, Body=content)
        return key

    def delete(self, key: str) -> bool:
        self._client.delete_object(Bucket=self._bucket, Key=key)
        return True

    def open(self, key: str) -> bytes:
        resp = self._client.get_object(Bucket=self._bucket, Key=key)
        return resp["Body"].read()


class DegradedProofStorage(LocalProofStorage):
    """Local backend standing in for an unavailable COS service (redline #3)."""

    def __init__(self, root: str | os.PathLike[str], reason: str) -> None:
        super().__init__(root)
        self.mode = "local_degraded"
        self.degrade_reason = reason


def get_proof_storage() -> ProofStorage:
    """Pick the storage backend; never raise, always return something usable."""
    forced = os.environ.get("PROOF_STORAGE_MODE", "auto").strip().lower()
    root = os.environ.get("PROOF_LOCAL_DIR", "/tmp/minna_payment_proofs")

    if forced == "local":
        return LocalProofStorage(root)

    required = (
        os.environ.get("COS_SECRET_ID", ""),
        os.environ.get("COS_SECRET_KEY", ""),
        os.environ.get("COS_BUCKET", ""),
        os.environ.get("COS_REGION", ""),
    )
    if forced == "cos" and not all(required):
        return DegradedProofStorage(root, "cos_env_incomplete")

    if not all(required):
        if forced == "cos":
            # cos explicitly requested with partial credentials: still degrade.
            return DegradedProofStorage(root, "cos_env_incomplete")
        return LocalProofStorage(root)

    try:
        return CosProofStorage(*required)
    except Exception as exc:  # SDK missing or init failure -> degrade, never crash
        return DegradedProofStorage(root, f"cos_unavailable:{type(exc).__name__}")


def purge_local_proof_dir(root: str | os.PathLike[str] | None = None) -> int:
    """Remove every locally stored proof file (used by the data-purge worker)."""
    base = Path(root or os.environ.get("PROOF_LOCAL_DIR", "/tmp/minna_payment_proofs"))
    proofs_dir = base / "proofs"
    if not proofs_dir.exists():
        return 0
    removed = 0
    for child in proofs_dir.iterdir():
        if child.is_file():
            child.unlink()
            removed += 1
        elif child.is_dir():
            shutil.rmtree(child, ignore_errors=True)
            removed += 1
    return removed
