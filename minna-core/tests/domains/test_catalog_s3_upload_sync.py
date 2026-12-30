"""Unit tests for S3 video upload, auto-ingest, download-url, delete sync, and live DB gate."""
from __future__ import annotations

import json
from pathlib import Path

from minna.domains.catalog import recommender, service, video_ingest
from minna.domains.catalog.signing import s3_delete_object, s3_presigned_get_url
from tests.conftest import login_and_consent


def _ops_headers(client):
    _, headers = login_and_consent(client, phone="+8613922220000", role="ops")
    return headers


def test_s3_download_presign_includes_content_disposition(monkeypatch):
    monkeypatch.setenv("STORAGE_BACKEND", "s3")
    monkeypatch.setenv("S3_BUCKET", "ask-dr-minna-videos-hk-186969931904")
    monkeypatch.setenv("S3_REGION", "ap-east-1")
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "AKIAEXAMPLE123456789")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "secret-example-key-for-unit-test")

    url = s3_presigned_get_url("uploads/videos/cat_1.mp4", ttl=900, download_filename="demo.mp4")
    assert "response-content-disposition=" in url
    assert "attachment" in url
    assert "demo.mp4" in url


def test_s3_delete_object_refuses_raw_archive():
    # Safety guardrail: raw/ archive must never be deleted via s3_delete_object.
    assert s3_delete_object("raw/01 Emotions and resilience/sample.mp4") is False
    assert s3_delete_object("") is False


def test_catalog_upsert_remove_and_live_db_publish_gate(client, tmp_path, monkeypatch):
    cat_file = tmp_path / "videos_catalog.json"
    emb_file = tmp_path / "videos_embeddings.json"
    monkeypatch.setenv("MINNA_VIDEO_CATALOG_PATH", str(cat_file))
    monkeypatch.setenv("MINNA_VIDEO_EMBEDDINGS_PATH", str(emb_file))
    monkeypatch.setenv("STORAGE_BACKEND", "local")
    monkeypatch.delenv("DASHSCOPE_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)

    ops_h = _ops_headers(client)
    uid, parent_h = login_and_consent(client, phone="+8613922220001")

    # 1. Create a video in DB (pending_review) and upsert it into catalog JSON.
    item = service.create_video_item(
        category_code="school_issues",
        title_zh="神奇番茄钟写作业法",
        title_en="Pomodoro homework method",
        duration_sec=90,
        cos_key="uploads/videos/cat_sync_1.mp4",
        school_id="sz_pilot",
        uploader_id="u_ops_s3_test",
        item_id="cat_sync_1",
    )
    assert item["review_status"] == "pending_review"

    video_ingest.upsert_video_into_catalog_files(
        {
            "video_id": "cat_sync_1",
            "rel_path": "uploads/videos/cat_sync_1.mp4",
            "s3_key": "uploads/videos/cat_sync_1.mp4",
            "app_category_code": "school_issues",
            "tags": [],
            "language": "zh",
            "duration_seconds": 90,
            "title_zh": "神奇番茄钟写作业法",
            "title_tw": "神奇番茄鐘寫作業法",
            "title_en": "Pomodoro homework method",
            "summary_zh": "用番茄钟帮助孩子专注写作业不拖拉。",
            "keywords": ["番茄钟", "写作业", "拖拉"],
            "recommend_scenarios": ["孩子写作业拖拉需要用番茄钟"],
        },
        embedding=[0.1, 0.2, 0.3],
    )

    # Seed at least one approved video so live DB gate is active.
    service.ensure_catalog_seed("sz_pilot")

    # Pending-review video MUST NOT be recommended yet.
    res_pending = recommender.recommend_videos(
        user_id=uid,
        school_id="sz_pilot",
        query="孩子写作业拖拉想用番茄钟",
        locale="zh-CN",
        use_llm=False,
    )
    assert all(i["id"] != "cat_sync_1" for i in res_pending["items"])

    # 2. Approve it -> IMMEDIATELY recallable!
    rev = client.post(
        "/api/v1/admin/catalog/items/cat_sync_1/review",
        json={"decision": "approved"},
        headers=ops_h,
    )
    assert rev.status_code == 200
    res_approved = recommender.recommend_videos(
        user_id=uid,
        school_id="sz_pilot",
        query="孩子写作业拖拉想用番茄钟",
        locale="zh-CN",
        use_llm=False,
    )
    assert any(i["id"] == "cat_sync_1" for i in res_approved["items"])

    # 3. Download URL endpoint returns attachment link + filename.
    dl = client.get("/api/v1/admin/catalog/items/cat_sync_1/download-url", headers=ops_h)
    assert dl.status_code == 200
    dl_body = dl.json()
    assert dl_body["filename"] == "cat_sync_1.mp4"
    assert dl_body["download_url"]
    assert dl_body["expires_in_sec"] == 900

    # 4. Hard delete -> removes DB row, catalog JSON, embeddings JSON, and recommendation!
    deleted = client.delete("/api/v1/admin/catalog/items/cat_sync_1?hard=true", headers=ops_h)
    assert deleted.status_code == 200
    assert deleted.json()["deleted"] is True
    assert service.get_item("cat_sync_1") is None
    assert "cat_sync_1" not in json.loads(emb_file.read_text(encoding="utf-8"))["vectors"]

    res_after = recommender.recommend_videos(
        user_id=uid,
        school_id="sz_pilot",
        query="孩子写作业拖拉想用番茄钟",
        locale="zh-CN",
        use_llm=False,
    )
    assert all(i["id"] != "cat_sync_1" for i in res_after["items"])
