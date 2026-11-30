"""Domain 2 standalone tests: Home Catalog, Audio & Toolbox signed playback (M3)."""
from __future__ import annotations

from tests.conftest import login_and_consent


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
