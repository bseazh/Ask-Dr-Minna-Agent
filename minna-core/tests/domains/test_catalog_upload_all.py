"""Spec 13 T1.2: catalog streaming uploads (audio/toolbox) + admin list/takedown.

Covers the full Wave 8 upload-center contract: extension & size guards with
1MB chunked streaming, role separation (uploader/ops write, ops/reviewer
takedown), on-disk path assertions and instant parent-side visibility.
"""
from __future__ import annotations

from minna.domains.catalog.signing import resolve_local_media_path
from tests.conftest import login_and_consent


def _ops_headers(client) -> dict[str, str]:
    # WP2 step 7: login no longer seeds the default admin lazily; the ops
    # account is seeded explicitly like every other fixture account.
    _, headers = login_and_consent(client, phone="+8613911110000", role="ops")
    return headers


def _uploader_headers(client, phone: str) -> dict[str, str]:
    _, headers = login_and_consent(client, phone=phone, role="uploader")
    return headers


def _reviewer_headers(client, phone: str) -> dict[str, str]:
    _, headers = login_and_consent(client, phone=phone, role="reviewer")
    return headers


# ---------------------------------------------------------------------------
# Audio ("给疲惫的你")
# ---------------------------------------------------------------------------


def test_admin_audio_upload_publishes_and_parent_plays(client, tmp_path, monkeypatch):
    monkeypatch.setenv("MINNA_STORAGE_LOCAL_DIR", str(tmp_path))
    ops_h = _ops_headers(client)
    reviewer_h = _reviewer_headers(client, "+8613911110009")
    _, parent_h = login_and_consent(client, phone="+8613911110001")

    fake_mp3 = b"\xff\xfb" + (b"\x00" * 4096)
    up = client.post(
        "/api/v1/admin/catalog/audio/upload",
        data={"title_zh": "海浪呼吸练习", "title_en": "Ocean Breathing", "duration_sec": "240"},
        files={"file": ("ocean.mp3", fake_mp3, "audio/mpeg")},
        headers=ops_h,
    )
    assert up.status_code == 200, up.text
    body = up.json()
    assert body["uploaded"] is True
    assert body["bytes"] == len(fake_mp3)
    assert body["item"]["section"] == "audio_calm"
    assert body["item"]["category_code"] == "calm"
    assert body["play_url"].startswith("/api/v1/catalog/media?")
    # WP3a: uploads land pending review and stay invisible to parents.
    assert body["review_status"] == "pending_review"
    assert all(
        a["id"] != body["item"]["id"]
        for a in client.get("/api/v1/catalog/home", headers=parent_h).json()["audio_calm"]
    )

    # Reviewer approves (reviewer != uploader) -> parent sees it instantly.
    review = client.post(
        f"/api/v1/admin/catalog/items/{body['item']['id']}/review",
        json={"decision": "approved"},
        headers=reviewer_h,
    )
    assert review.status_code == 200, review.text
    assert review.json()["review_status"] == "approved"
    assert review.json()["self_review"] is False

    # The streamed file really landed under catalog/audio/ inside the storage root.
    home = client.get("/api/v1/catalog/home", headers=parent_h).json()
    audio_ids = [a["id"] for a in home["audio_calm"]]
    assert body["item"]["id"] in audio_ids

    play = client.get(f"/api/v1/catalog/items/{body['item']['id']}/play-url", headers=parent_h).json()
    assert play["section"] == "audio_calm"
    stream = client.get(play["play_url"])
    assert stream.status_code == 200
    assert stream.content == fake_mp3


def test_audio_upload_by_uploader_role_defaults_and_disk_path(client, tmp_path, monkeypatch):
    monkeypatch.setenv("MINNA_STORAGE_LOCAL_DIR", str(tmp_path))
    uploader_h = _uploader_headers(client, "+8613911110002")

    up = client.post(
        "/api/v1/admin/catalog/audio/upload",
        data={"title_zh": "睡前故事"},  # title_en omitted -> defaults to title_zh
        files={"file": ("bedtime.m4a", b"\x01\x02m4a-bytes", "audio/mp4")},
        headers=uploader_h,
    )
    assert up.status_code == 200, up.text
    body = up.json()
    assert body["item"]["title_en"] == "睡前故事"
    assert body["item"]["duration_sec"] == 180  # default duration

    # storage path assertion via the play_url signature (key param)
    from urllib.parse import parse_qs, urlparse

    storage_key = parse_qs(urlparse(body["play_url"]).query)["key"][0]
    assert storage_key.startswith("catalog/audio/")
    assert resolve_local_media_path(storage_key).is_file()


# ---------------------------------------------------------------------------
# Toolbox (printable mandatory + optional demo video)
# ---------------------------------------------------------------------------


def test_admin_toolbox_upload_with_demo_video(client, tmp_path, monkeypatch):
    monkeypatch.setenv("MINNA_STORAGE_LOCAL_DIR", str(tmp_path))
    ops_h = _ops_headers(client)
    reviewer_h = _reviewer_headers(client, "+8613911110010")
    _, parent_h = login_and_consent(client, phone="+8613911110003")

    printable = b"%PDF-1.4\n%fake printable\n"
    demo = b"\x00\x00\x00\x18ftypmp42demo"
    up = client.post(
        "/api/v1/admin/catalog/toolbox/upload",
        data={"title_zh": "晨间视觉时间表", "title_en": "Morning Visual Schedule", "duration_sec": "150"},
        files={
            "printable_file": ("schedule.pdf", printable, "application/pdf"),
            "demo_file": ("demo.mp4", demo, "video/mp4"),
        },
        headers=ops_h,
    )
    assert up.status_code == 200, up.text
    body = up.json()
    assert body["uploaded"] is True
    assert body["bytes"] == len(printable) + len(demo)
    assert body["item"]["section"] == "toolbox"
    assert body["item"]["has_printable"] is True
    assert body["demo_play_url"] and body["printable_url"]
    assert body["review_status"] == "pending_review"

    review = client.post(
        f"/api/v1/admin/catalog/items/{body['item']['id']}/review",
        json={"decision": "approved"},
        headers=reviewer_h,
    )
    assert review.status_code == 200, review.text

    home = client.get("/api/v1/catalog/home", headers=parent_h).json()
    assert any(t["id"] == body["item"]["id"] for t in home["toolbox"])

    play = client.get(f"/api/v1/catalog/items/{body['item']['id']}/play-url", headers=parent_h).json()
    assert client.get(play["play_url"]).content == demo
    assert client.get(play["printable_url"]).content == printable


def test_admin_toolbox_upload_pdf_only_placeholder_demo(client, tmp_path, monkeypatch):
    """No demo video -> cos_key stays an empty placeholder, printable still works."""
    monkeypatch.setenv("MINNA_STORAGE_LOCAL_DIR", str(tmp_path))
    ops_h = _ops_headers(client)

    up = client.post(
        "/api/v1/admin/catalog/toolbox/upload",
        data={"title_zh": "行为记录表"},
        files={"printable_file": ("record.pdf", b"%PDF-1.4 record", "application/pdf")},
        headers=ops_h,
    )
    assert up.status_code == 200, up.text
    body = up.json()
    assert body["demo_play_url"] is None
    assert body["printable_url"]
    assert body["item"]["duration_sec"] == 150  # default duration
    item = client.get(
        "/api/v1/admin/catalog/items",
        params={"section": "toolbox", "status": "pending_review"},
        headers=ops_h,
    ).json()
    mine = next(i for i in item["items"] if i["id"] == body["item"]["id"])
    assert mine["demo_play_url"] is None
    assert mine["printable_url"]


# ---------------------------------------------------------------------------
# Guards: roles, extensions, size caps, empty files
# ---------------------------------------------------------------------------


def test_audio_upload_rejects_parent_role_bad_ext_and_oversize(client, tmp_path, monkeypatch):
    monkeypatch.setenv("MINNA_STORAGE_LOCAL_DIR", str(tmp_path))
    from minna.domains.catalog import router as catalog_router

    _, parent_h = login_and_consent(client, phone="+8613911110004")
    uploader_h = _uploader_headers(client, "+8613911110005")

    # Parent role -> 403.
    forbidden = client.post(
        "/api/v1/admin/catalog/audio/upload",
        data={"title_zh": "家长越权"},
        files={"file": ("x.mp3", b"audio", "audio/mpeg")},
        headers=parent_h,
    )
    assert forbidden.status_code == 403

    # Unsupported extension -> 400, nothing written.
    bad_ext = client.post(
        "/api/v1/admin/catalog/audio/upload",
        data={"title_zh": "扩展名不对"},
        files={"file": ("note.txt", b"text", "text/plain")},
        headers=uploader_h,
    )
    assert bad_ext.status_code == 400
    assert bad_ext.json()["detail"]["code"] == "UNSUPPORTED_AUDIO_FORMAT"

    # Oversized -> 413 with the cap monkeypatched down for the test.
    monkeypatch.setattr(catalog_router, "AUDIO_MAX_BYTES", 1024)
    too_big = client.post(
        "/api/v1/admin/catalog/audio/upload",
        data={"title_zh": "超大音频"},
        files={"file": ("big.mp3", b"A" * 2048, "audio/mpeg")},
        headers=uploader_h,
    )
    assert too_big.status_code == 413
    assert too_big.json()["detail"]["code"] == "AUDIO_TOO_LARGE"

    # No partial file may survive a rejected stream.
    leftovers = [p for p in (tmp_path / "catalog" / "audio").glob("*") if p.is_file()] if (
        tmp_path / "catalog" / "audio"
    ).exists() else []
    assert leftovers == []

    # Empty payload -> 400.
    empty = client.post(
        "/api/v1/admin/catalog/audio/upload",
        data={"title_zh": "空文件"},
        files={"file": ("empty.wav", b"", "audio/wav")},
        headers=uploader_h,
    )
    assert empty.status_code == 400
    assert empty.json()["detail"]["code"] == "FILE_EMPTY"


def test_toolbox_guards_printable_ext_and_demo_ext(client, tmp_path, monkeypatch):
    monkeypatch.setenv("MINNA_STORAGE_LOCAL_DIR", str(tmp_path))
    from minna.domains.catalog import router as catalog_router

    ops_h = _ops_headers(client)

    bad_printable = client.post(
        "/api/v1/admin/catalog/toolbox/upload",
        data={"title_zh": "打印件格式不对"},
        files={"printable_file": ("card.gif", b"GIF89a", "image/gif")},
        headers=ops_h,
    )
    assert bad_printable.status_code == 400
    assert bad_printable.json()["detail"]["code"] == "UNSUPPORTED_PRINTABLE_FORMAT"

    bad_demo = client.post(
        "/api/v1/admin/catalog/toolbox/upload",
        data={"title_zh": "演示视频格式不对"},
        files={
            "printable_file": ("card.pdf", b"%PDF-1.4", "application/pdf"),
            "demo_file": ("demo.avi", b"avi", "video/x-msvideo"),
        },
        headers=ops_h,
    )
    assert bad_demo.status_code == 400
    assert bad_demo.json()["detail"]["code"] == "UNSUPPORTED_DEMO_FORMAT"

    monkeypatch.setattr(catalog_router, "PRINTABLE_MAX_BYTES", 16)
    too_big = client.post(
        "/api/v1/admin/catalog/toolbox/upload",
        data={"title_zh": "超大打印件"},
        files={"printable_file": ("big.pdf", b"P" * 64, "application/pdf")},
        headers=ops_h,
    )
    assert too_big.status_code == 413
    assert too_big.json()["detail"]["code"] == "PRINTABLE_TOO_LARGE"


def test_toolbox_missing_printable_file_rejected(client, tmp_path, monkeypatch):
    monkeypatch.setenv("MINNA_STORAGE_LOCAL_DIR", str(tmp_path))
    ops_h = _ops_headers(client)
    missing = client.post(
        "/api/v1/admin/catalog/toolbox/upload",
        data={"title_zh": "缺打印件"},
        headers=ops_h,
    )
    assert missing.status_code == 422  # printable_file is mandatory


# ---------------------------------------------------------------------------
# Admin inventory list + takedown (parent loses the item immediately)
# ---------------------------------------------------------------------------


def test_admin_items_list_section_filter_and_takedown(client, tmp_path, monkeypatch):
    monkeypatch.setenv("MINNA_STORAGE_LOCAL_DIR", str(tmp_path))
    ops_h = _ops_headers(client)
    uploader_h = _uploader_headers(client, "+8613911110006")
    reviewer_h = _reviewer_headers(client, "+8613911110007")
    _, parent_h = login_and_consent(client, phone="+8613911110008")

    up = client.post(
        "/api/v1/admin/catalog/audio/upload",
        data={"title_zh": "下架演练音频"},
        files={"file": ("drill.mp3", b"\xff\xfbdrill", "audio/mpeg")},
        headers=uploader_h,
    )
    item_id = up.json()["item"]["id"]

    # WP3a: the fresh upload is pending review — visible in the queue and the
    # pending filter, absent from the default published inventory.
    queue = client.get("/api/v1/admin/catalog/review-queue", headers=reviewer_h).json()
    assert any(i["id"] == item_id for i in queue["items"])
    pending = client.get(
        "/api/v1/admin/catalog/items", params={"status": "pending_review"}, headers=ops_h
    ).json()
    assert any(i["id"] == item_id for i in pending["items"])
    assert all(i["id"] != item_id for i in client.get("/api/v1/admin/catalog/items", headers=ops_h).json()["items"])
    approve = client.post(
        f"/api/v1/admin/catalog/items/{item_id}/review",
        json={"decision": "approved"},
        headers=reviewer_h,
    )
    assert approve.status_code == 200, approve.text

    # Section filters only surface their own section.
    audio_list = client.get(
        "/api/v1/admin/catalog/items", params={"section": "audio_calm"}, headers=ops_h
    ).json()
    assert any(i["id"] == item_id for i in audio_list["items"])
    assert all(i["section"] == "audio_calm" for i in audio_list["items"])
    video_list = client.get(
        "/api/v1/admin/catalog/items", params={"section": "video_library"}, headers=ops_h
    ).json()
    assert all(i["id"] != item_id for i in video_list["items"])
    assert any(i["id"] == "vid_01" for i in video_list["items"])  # seeds visible too
    each = next(i for i in audio_list["items"] if i["id"] == item_id)
    assert each["demo_play_url"]  # signed preview URL present

    bad_section = client.get(
        "/api/v1/admin/catalog/items", params={"section": "nope"}, headers=ops_h
    )
    assert bad_section.status_code == 400

    # Uploader cannot takedown (roles: ops/reviewer only).
    forbidden = client.delete(f"/api/v1/admin/catalog/items/{item_id}", headers=uploader_h)
    assert forbidden.status_code == 403

    # Parent sees it, reviewer takes it down, parent loses it immediately.
    assert any(a["id"] == item_id for a in client.get("/api/v1/catalog/home", headers=parent_h).json()["audio_calm"])
    takedown = client.delete(f"/api/v1/admin/catalog/items/{item_id}", headers=reviewer_h)
    assert takedown.status_code == 200
    assert takedown.json()["taken_down"] is True
    assert takedown.json()["is_published"] is False

    assert all(
        a["id"] != item_id
        for a in client.get("/api/v1/catalog/home", headers=parent_h).json()["audio_calm"]
    )
    assert all(
        i["id"] != item_id
        for i in client.get("/api/v1/admin/catalog/items", headers=ops_h).json()["items"]
    )

    unknown = client.delete("/api/v1/admin/catalog/items/cat_missing", headers=ops_h)
    assert unknown.status_code == 404
