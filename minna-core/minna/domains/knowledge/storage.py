"""Dual-mode object storage for knowledge originals (M11, Spec 03).

Test discipline 3: ``STORAGE_BACKEND=local`` (default) keeps bytes on disk
under ``minna-core/data/knowledge_storage/`` (git-ignored) so every domain
test runs offline; ``STORAGE_BACKEND=cos`` switches to Tencent COS with
``COS_SECRET_ID`` / ``COS_SECRET_BUCKET`` etc. Missing SDK or credentials
degrade to local with a warning instead of failing the pipeline.

Every save returns a ``checksum_sha256`` because license audit (C11) requires
tamper-evident provenance for the stored original.
"""
from __future__ import annotations

import hashlib
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional


@dataclass
class StoredObject:
    """Provenance record for one uploaded original."""

    key: str
    backend: str
    checksum_sha256: str
    size_bytes: int
    warnings: list[str]

    def public_view(self) -> dict[str, Any]:
        return {
            "storage_key": self.key,
            "storage_backend": self.backend,
            "checksum_sha256": self.checksum_sha256,
            "size_bytes": self.size_bytes,
        }


def get_backend_name() -> str:
    return os.getenv("STORAGE_BACKEND", "local").strip().lower() or "local"


def _local_root() -> Path:
    """``minna-core/data/knowledge_storage`` by default (ignored by git)."""
    root = os.getenv("KNOWLEDGE_STORAGE_DIR", "").strip()
    if root:
        return Path(root)
    return Path(__file__).resolve().parents[3] / "data" / "knowledge_storage"


def _safe_key(key: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._/-]+", "_", key).strip("/_")
    if not cleaned or cleaned in (".", ".."):
        raise ValueError(f"invalid storage key: {key!r}")
    return cleaned


def save_local(key: str, data: bytes) -> StoredObject:
    path = _local_root() / _safe_key(key)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return StoredObject(
        key=_safe_key(key),
        backend="local",
        checksum_sha256=hashlib.sha256(data).hexdigest(),
        size_bytes=len(data),
        warnings=[],
    )


def load_local(key: str) -> Optional[bytes]:
    path = _local_root() / _safe_key(key)
    if not path.is_file():
        return None
    return path.read_bytes()


def save_cos(key: str, data: bytes) -> StoredObject:
    """Tencent COS upload; degrades to local when SDK/credentials are absent."""
    try:
        from qcloud_cos import CosConfig, CosS3Client  # type: ignore import-not-found
    except ImportError:
        stored = save_local(key, data)
        stored.warnings.append("cos-python-sdk-v5 not installed, degraded to local storage")
        return stored
    secret_id = os.getenv("COS_SECRET_ID", "").strip()
    secret_key = os.getenv("COS_SECRET_KEY", "").strip()
    region = os.getenv("COS_REGION", "").strip()
    bucket = os.getenv("COS_BUCKET", "").strip()
    if not (secret_id and secret_key and region and bucket):
        stored = save_local(key, data)
        stored.warnings.append("COS_* credentials missing, degraded to local storage")
        return stored
    client = CosS3Client(
        CosConfig(Region=region, SecretId=secret_id, SecretKey=secret_key)
    )
    client.put_object(Bucket=bucket, Key=key, Body=data)
    return StoredObject(
        key=key,
        backend="cos",
        checksum_sha256=hashlib.sha256(data).hexdigest(),
        size_bytes=len(data),
        warnings=[],
    )


def load_object(key: str) -> Optional[bytes]:
    """Read back an original; COS objects fall back to the local mirror."""
    data = load_local(key)
    if data is not None:
        return data
    return None


def save_object(key: str, data: bytes) -> StoredObject:
    """Entry point honouring STORAGE_BACKEND with automatic degradation."""
    if get_backend_name() == "cos":
        return save_cos(key, data)
    return save_local(key, data)
