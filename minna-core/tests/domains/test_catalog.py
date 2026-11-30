"""Domain 2 standalone tests: Home Catalog, Audio & Toolbox signed playback (M3).

Covers Spec 04 Test Plan T-04-01 .. T-04-03 plus signed-URL security checks.
"""
from __future__ import annotations

import time

from minna.domains.catalog.seed import VIDEO_CATEGORIES
from minna.domains.catalog.signing import sign_media_token, verify_media_token
from tests.conftest import login_and_consent

FIXED_CATEGORY_ORDER = [c["category_code"] for c in VIDEO_CATEGORIES]


# ── T-04-01: home returns the three prototype sections + balance ─────────────

def test_home_catalog_returns_all_three_sections_and_signed_urls(client):
    _, headers = login_and_consent(client)
    home = client.get("/api/v1/catalog/home", headers=headers)
    assert home.status_code == 200
    body = home.json()
    assert len(body["video_library"]) >= 1
    assert len(body["audio_calm"]) >= 1
    assert len(body["toolbox"]) >= 1
    assert body["remaining_seconds"] == 1200

    tool_url = client.get("/api/v1/catalog/items/tool_01/play-url", headers=headers)
    assert tool_url.status_code == 200
    assert "signed" in tool_url.json()["play_url"]
    assert tool_url.json()["printable_url"] is not None


def test_video_library_covers_fixed_eight_categories_in_order(client):
    _, headers = login_and_consent(client)
    home = client.get("/api/v1/catalog/home", headers=headers).json()
    codes = [cat["category_code"] for cat in home["video_categories"]]
    assert codes == FIXED_CATEGORY_ORDER  # prototype v1.13 order, zero drift
    for cat in home["video_categories"]:
        assert cat["items"], f"category {cat['category_code']} must have published videos"
    for video in home["video_library"]:
        assert video["duration_sec"] > 0


def test_audio_list_exposes_durations(client):
    _, headers = login_and_consent(client)
    audio = client.get("/api/v1/catalog/home", headers=headers).json()["audio_calm"]
    assert len(audio) >= 3
    assert all(a["duration_sec"] > 0 for a in audio)
    assert any(a["title_zh"] == "当你觉得自己快撑不下去时" for a in audio)


def test_home_carries_prototype_billing_copy(client):
    _, headers = login_and_consent(client)
    body = client.get("/api/v1/catalog/home", headers=headers).json()
    assert body["billing_rule_copy_zh"].startswith("每月有 20 分钟")
    assert "你开始说话时才计时" in body["billing_rule_copy_zh"]
    assert body["toolbox_paused_copy_zh"] == "面对面聊天计时已暂停。你可以慢慢看，也可以下载后打印。"


# ── T-04-02: toolbox dual-address signing, 900s window ───────────────────────

def test_toolbox_item_returns_dual_signed_addresses(client):
    _, headers = login_and_consent(client)
    res = client.get("/api/v1/catalog/items/tool_01/play-url", headers=headers)
    assert res.status_code == 200
    body = res.json()
    assert body["expires_in_sec"] == 900
    assert "token=" in body["play_url"]  # HMAC-signed, exp bound into the token
    assert body["printable_url"].startswith("/api/v1/catalog/media/signed/")


def test_signed_printable_pdf_downloads_and_video_reports_not_ready(client):
    _, headers = login_and_consent(client)
    body = client.get("/api/v1/catalog/items/tool_01/play-url", headers=headers).json()
    pdf = client.get(body["printable_url"])
    assert pdf.status_code == 200
    assert pdf.headers["content-type"].startswith("application/pdf")
    assert pdf.content.startswith(b"%PDF")
    # Demo video source is not uploaded locally yet -> honest 404, never a fake stream.
    demo = client.get(body["play_url"])
    assert demo.status_code == 404
    assert demo.json()["detail"]["code"] == "MEDIA_NOT_READY"


def test_tampered_media_token_is_rejected(client):
    _, headers = login_and_consent(client)
    body = client.get("/api/v1/catalog/items/tool_01/play-url", headers=headers).json()
    bad = client.get(body["printable_url"] + "deadbeef")
    assert bad.status_code == 403
    assert bad.json()["detail"]["code"] == "INVALID_MEDIA_TOKEN"


def test_expired_media_token_is_rejected():
    token = sign_media_token("catalog/tools/tool_01_printable.pdf", now=1000.0)
    assert verify_media_token(token, "catalog/tools/tool_01_printable.pdf", now=1899.0)
    assert not verify_media_token(token, "catalog/tools/tool_01_printable.pdf", now=1900.0)


def test_unknown_or_unpublished_item_returns_404(client):
    _, headers = login_and_consent(client)
    assert client.get("/api/v1/catalog/items/nope/play-url", headers=headers).status_code == 404
    store_item = next(i for i in _catalog_items() if i["id"] == "vid_01")
    store_item["is_published"] = False
    assert client.get("/api/v1/catalog/items/vid_01/play-url", headers=headers).status_code == 404


def _catalog_items():
    from minna.shared.store import default_store

    return default_store.catalog_items


# ── T-04-03: browsing is free, the minute ledger never moves ─────────────────

def test_browsing_and_downloads_do_not_touch_ledger(client):
    _, headers = login_and_consent(client)
    before = client.get("/api/v1/ledger/me", headers=headers).json()
    for item_id in ("vid_01", "aud_02", "tool_01", "tool_03"):
        body = client.get(f"/api/v1/catalog/items/{item_id}/play-url", headers=headers).json()
        client.get(body["play_url"])  # play / attempt play
        if body["printable_url"]:
            client.get(body["printable_url"])  # download PDF
    after = client.get("/api/v1/ledger/me", headers=headers).json()
    assert after["remaining_seconds"] == before["remaining_seconds"] == 1200
    assert len(after["entries"]) == len(before["entries"])
