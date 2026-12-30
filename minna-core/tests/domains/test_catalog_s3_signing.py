"""Unit tests for AWS S3 SigV4 presigned GET URLs and catalog importer."""
from __future__ import annotations

from datetime import datetime, timezone
from urllib.parse import parse_qs, urlparse

from minna.domains.catalog.signing import (
    s3_presigned_get_url,
    sign_media_url,
    storage_backend_mode,
)


def test_storage_backend_mode_s3_and_fallback(monkeypatch):
    for key in (
        "STORAGE_BACKEND",
        "MINNA_MEDIA_STORAGE",
        "S3_BUCKET",
        "S3_REGION",
        "S3_ACCESS_KEY_ID",
        "S3_SECRET_ACCESS_KEY",
        "AWS_ACCESS_KEY_ID",
        "AWS_SECRET_ACCESS_KEY",
        "COS_BUCKET",
        "COS_SECRET_ID",
        "COS_SECRET_KEY",
    ):
        monkeypatch.delenv(key, raising=False)

    assert storage_backend_mode() == "local"

    # Selected s3 without credentials degrades safely to local.
    monkeypatch.setenv("MINNA_MEDIA_STORAGE", "s3")
    monkeypatch.setenv("S3_BUCKET", "ask-dr-minna-videos-hk-186969931904")
    assert storage_backend_mode() == "local"

    # With AWS credentials, s3 activates.
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "AKIAEXAMPLE123456789")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "secret-example-key-for-unit-test")
    assert storage_backend_mode() == "s3"


def test_s3_presigned_get_url_sigv4_format_and_cjk_encoding(monkeypatch):
    monkeypatch.setenv("STORAGE_BACKEND", "s3")
    monkeypatch.setenv("S3_BUCKET", "ask-dr-minna-videos-hk-186969931904")
    monkeypatch.setenv("S3_REGION", "ap-east-1")
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "AKIAEXAMPLE123456789")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "secret-example-key-for-unit-test")
    monkeypatch.delenv("AWS_SESSION_TOKEN", raising=False)
    monkeypatch.delenv("S3_SESSION_TOKEN", raising=False)

    fixed_now = datetime(2026, 12, 30, 4, 0, 0, tzinfo=timezone.utc)
    url = s3_presigned_get_url(
        "raw/01 Emotions and resilience/孩子发脾气怎么办.mp4",
        ttl=900,
        now=fixed_now,
    )
    parsed = urlparse(url)
    assert parsed.scheme == "https"
    assert parsed.netloc == "ask-dr-minna-videos-hk-186969931904.s3.ap-east-1.amazonaws.com"
    assert parsed.path.startswith("/raw/01%20Emotions%20and%20resilience/")
    assert parsed.path.endswith(".mp4")

    qs = parse_qs(parsed.query)
    assert qs["X-Amz-Algorithm"] == ["AWS4-HMAC-SHA256"]
    assert qs["X-Amz-Credential"] == ["AKIAEXAMPLE123456789/20261230/ap-east-1/s3/aws4_request"]
    assert qs["X-Amz-Date"] == ["20261230T040000Z"]
    assert qs["X-Amz-Expires"] == ["900"]
    assert qs["X-Amz-SignedHeaders"] == ["host"]
    assert len(qs["X-Amz-Signature"][0]) == 64

    # sign_media_url dispatches to s3 when configured.
    dispatched = sign_media_url("raw/test.mp4", "user-1", ttl=900)
    assert dispatched is not None
    assert dispatched.startswith("https://ask-dr-minna-videos-hk-186969931904.s3.ap-east-1.amazonaws.com/raw/test.mp4?")


def test_import_s3_video_catalog_idempotent():
    import importlib.util
    from pathlib import Path

    script_path = Path(__file__).resolve().parents[2] / "scripts" / "import_s3_video_catalog.py"
    spec = importlib.util.spec_from_file_location("import_s3_video_catalog", script_path)
    mod = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(mod)

    entries = [
        {
            "video_id": "gdv_test_001",
            "rel_path": "01 Emotions and resilience/sample.mp4",
            "filename": "sample.mp4",
            "app_category_code": "emotion_behavior",
            "duration_seconds": 125.4,
            "title_zh": "孩子发脾气怎么办",
            "title_en": "Handling tantrums calmly",
            "summary_zh": "帮助家长在孩子情绪爆发时稳住自己。",
            "summary_en": "Stay calm during meltdowns.",
        }
    ]
    res1 = mod.import_catalog(entries, school_id="sz_pilot", s3_prefix="raw", posters_prefix="raw/_Posters")
    assert res1["inserted"] == 1
    assert res1["updated"] == 0
    assert res1["by_category"]["emotion_behavior"] == 1

    res2 = mod.import_catalog(entries, school_id="sz_pilot", s3_prefix="raw", posters_prefix="raw/_Posters")
    assert res2["inserted"] == 0
    assert res2["updated"] == 1
