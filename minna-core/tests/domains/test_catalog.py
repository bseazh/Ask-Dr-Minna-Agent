"""Domain 2 tests: Home Catalog, Audio & Toolbox signed playback (M3 / Spec 04).

Memory-mode cases cover T-04-01 (three blocks + balance), T-04-02 (dual signed
links, 900s) and T-04-03 (browsing never writes the ledger), plus the local
signing contract of ``GET /api/v1/catalog/media`` (200 / expired 403 / tampered
403 / traversal 403). ``pg_*`` cases run the same contracts against the real
``minna_dev`` database (skipped automatically when PostgreSQL is unreachable).
"""
from __future__ import annotations

import uuid

import pytest
from sqlalchemy import text

from minna.db.session import get_engine, get_session_factory, is_pg_enabled
from minna.domains.catalog import service
from minna.domains.catalog.signing import expired_media_signature, issue_media_signature
from minna.shared.store import default_store
from tests.conftest import login_and_consent

MEDIA_DIR_ENV = "MINNA_STORAGE_LOCAL_DIR"


@pytest.fixture()
def local_media_root(monkeypatch, tmp_path):
    """Isolated storage root pre-filled with dummy files for every seeded key."""
    monkeypatch.setenv(MEDIA_DIR_ENV, str(tmp_path))
    monkeypatch.setenv("STORAGE_BACKEND", "local")
    keys = [row["cos_key"] for row in service.seed_items() if row["cos_key"]]
    keys += [row["printable_cos_key"] for row in service.seed_items() if row["printable_cos_key"]]
    for key in keys:
        path = tmp_path / key
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = b"%PDF-1.4 minna printable sample" if key.endswith(".pdf") else b"minna-sample-media-" + key.encode("utf-8")
        path.write_bytes(payload)
    return tmp_path


def _fetch_media(client, url: str):
    return client.get(url)


# ---------------------------------------------------------------------------
# Gate + T-04-01: three blocks and balance
# ---------------------------------------------------------------------------


def test_unconsented_parent_blocked_with_403(client):
    _, headers = login_and_consent(client, accept_consent=False)
    res = client.get("/api/v1/catalog/home", headers=headers)
    assert res.status_code == 403
    assert res.json()["detail"]["code"] == "CONSENT_REQUIRED"


def test_catalog_requires_bearer_token(client):
    assert client.get("/api/v1/catalog/home").status_code == 401
    assert client.get("/api/v1/catalog/items/tool_01/play-url").status_code == 401


def test_t_04_01_home_returns_three_sections_fixed_order_and_balance(client):
    _, headers = login_and_consent(client)
    home = client.get("/api/v1/catalog/home", headers=headers)
    assert home.status_code == 200
    body = home.json()

    # T-04-01: the three prototype blocks come back together with the balance.
    videos = body["video_library"]
    assert len(videos) == 8
    assert [v["category_code"] for v in videos] == list(service.VIDEO_CATEGORY_ORDER)
    assert [v["category_label_zh"] for v in videos] == [
        "情绪与行为",
        "ADHD 注意力问题",
        "自闭谱系",
        "学习困难",
        "电子产品与游戏",
        "亲子关系",
        "学校问题",
        "青春期",
    ]
    assert len(body["audio_calm"]) >= 1
    assert len(body["toolbox"]) >= 1

    # Balance comes from the shared resolve_balance_seconds seam (1200s grant).
    assert body["remaining_seconds"] == 1200
    assert body["billing_rule_copy_zh"] == service.BILLING_RULE_COPY_ZH
    assert body["billing_rule_note_zh"]

    # Serialized items expose durations but never storage keys.
    sample = videos[0]
    assert sample["title_zh"] == "孩子发脾气时，我可以怎样陪他？"
    assert sample["duration_sec"] == 200
    assert "cos_key" not in sample and "printable_cos_key" not in sample
    tool = body["toolbox"][0]
    assert tool["id"] == "tool_01" and tool["has_printable"] is True


def test_unpublished_items_never_reach_home(client):
    _, headers = login_and_consent(client)
    store_item = next(i for i in default_store.catalog_items if i["id"] == "aud_01")
    store_item["is_published"] = False
    body = client.get("/api/v1/catalog/home", headers=headers).json()
    assert all(item["id"] != "aud_01" for item in body["audio_calm"])


# ---------------------------------------------------------------------------
# T-04-02: dual signed links with a 900 second lifetime
# ---------------------------------------------------------------------------


def test_t_04_02_toolbox_issues_play_and_printable_links(client, local_media_root):
    _, headers = login_and_consent(client)
    res = client.get("/api/v1/catalog/items/tool_01/play-url", headers=headers)
    assert res.status_code == 200
    body = res.json()
    assert body["expires_in_sec"] == 900
    assert body["storage_backend"] == "local"
    assert body["play_url"] and body["printable_url"]
    for url in (body["play_url"], body["printable_url"]):
        assert url.startswith("/api/v1/catalog/media?")
        assert "sig=" in url and "exp=" in url and "uid=" in url

    # A plain video has no printable artefact.
    video = client.get("/api/v1/catalog/items/vid_01/play-url", headers=headers).json()
    assert video["play_url"]
    assert video["printable_url"] is None

    # Unknown / unpublished items stay 404.
    assert client.get("/api/v1/catalog/items/nope/play-url", headers=headers).status_code == 404


def test_play_link_is_bound_to_one_parent(client, local_media_root):
    uid_a, headers_a = login_and_consent(client, phone="+8613811110001")
    uid_b, headers_b = login_and_consent(client, phone="+8613811110002")
    url_a = client.get("/api/v1/catalog/items/vid_01/play-url", headers=headers_a).json()["play_url"]
    assert _fetch_media(client, url_a).status_code == 200

    # Swapping the uid onto another parent's id breaks the HMAC binding.
    forged = url_a.replace(f"uid={uid_a}", f"uid={uid_b}")
    assert forged != url_a
    res = _fetch_media(client, forged)
    assert res.status_code == 403
    assert res.json()["detail"]["code"] == "MEDIA_LINK_INVALID"


# ---------------------------------------------------------------------------
# T-04-03: browsing is free — the ledger never moves
# ---------------------------------------------------------------------------


def test_t_04_03_browsing_never_writes_ledger(client, local_media_root):
    _, headers = login_and_consent(client)
    before = client.get("/api/v1/ledger/me", headers=headers).json()
    assert before["remaining_seconds"] == 1200

    # Play two videos, one audio track and the toolbox demo, then download the PDF.
    for item_id in ("vid_01", "vid_02", "aud_01", "tool_01"):
        body = client.get(f"/api/v1/catalog/items/{item_id}/play-url", headers=headers).json()
        for url in (body["play_url"], body["printable_url"]):
            if url:
                assert _fetch_media(client, url).status_code == 200
    assert client.get("/api/v1/catalog/home", headers=headers).status_code == 200

    after = client.get("/api/v1/ledger/me", headers=headers).json()
    assert after["remaining_seconds"] == before["remaining_seconds"]
    assert len(after["entries"]) == len(before["entries"])
    assert after["entries"] == before["entries"]


# ---------------------------------------------------------------------------
# Local signed media endpoint contract
# ---------------------------------------------------------------------------


def test_media_endpoint_ok_expired_tampered_and_traversal(client, local_media_root):
    _, headers = login_and_consent(client)
    uid = client.get("/api/v1/catalog/home", headers=headers).json()["user_id"]

    key = "catalog/videos/emotion_01.mp4"
    ok = client.get("/api/v1/catalog/media", params=issue_media_signature(key, uid))
    assert ok.status_code == 200
    assert ok.content.startswith(b"minna-sample-media-")
    assert "video" in ok.headers["content-type"]

    # Expired signature.
    expired = expired_media_signature(key, uid)
    res = client.get("/api/v1/catalog/media", params=expired)
    assert res.status_code == 403
    assert res.json()["detail"]["code"] == "MEDIA_LINK_EXPIRED"

    # Tampered signature / tampered key.
    bad_sig = issue_media_signature(key, uid)
    bad_sig["sig"] = bad_sig["sig"][:-1] + ("0" if bad_sig["sig"][-1] != "0" else "1")
    res = client.get("/api/v1/catalog/media", params=bad_sig)
    assert res.status_code == 403
    assert res.json()["detail"]["code"] == "MEDIA_LINK_INVALID"

    swapped = issue_media_signature(key, uid)
    swapped["key"] = "catalog/audio/calm_01.mp3"
    res = client.get("/api/v1/catalog/media", params=swapped)
    assert res.status_code == 403

    # Directory traversal inside and outside the storage root.
    for evil in ("../../etc/passwd", "catalog/../../secret.txt", "/etc/passwd"):
        res = client.get("/api/v1/catalog/media", params=issue_media_signature(evil, uid))
        assert res.status_code == 403, evil
        assert res.json()["detail"]["code"] == "MEDIA_PATH_FORBIDDEN"

    # Missing file inside the root -> 404 (not a leak).
    missing = issue_media_signature("catalog/videos/not_recorded.mp4", uid)
    assert client.get("/api/v1/catalog/media", params=missing).status_code == 404


def test_cos_mode_builds_real_presigned_url_when_credentialed(monkeypatch):
    """With STORAGE_BACKEND=cos and COS_* set, links become COS presigned GETs."""
    from urllib.parse import parse_qs, urlparse

    import hashlib
    import hmac as hmac_mod
    from minna.domains.catalog.signing import cos_presigned_get_url, storage_backend_mode

    monkeypatch.setenv("STORAGE_BACKEND", "cos")
    monkeypatch.setenv("COS_BUCKET", "minna-bucket-1250000000")
    monkeypatch.setenv("COS_SECRET_ID", "AKIDexample")
    monkeypatch.setenv("COS_SECRET_KEY", "secretexample")
    monkeypatch.setenv("COS_REGION", "ap-guangzhou")
    assert storage_backend_mode() == "cos"

    url = cos_presigned_get_url("catalog/videos/emotion_01.mp4", 900)
    parsed = urlparse(url)
    assert parsed.scheme == "https"
    assert parsed.netloc == "minna-bucket-1250000000.cos.ap-guangzhou.myqcloud.com"
    assert parsed.path == "/catalog/videos/emotion_01.mp4"
    query = parse_qs(parsed.query)
    assert query["q-sign-algorithm"] == ["sha1"]
    assert query["q-ak"] == ["AKIDexample"]
    start, end = query["q-key-time"][0].split(";")
    assert int(end) - int(start) == 900

    # Recompute the official sha1 signature chain and compare.
    sign_string = "get\n/catalog/videos/emotion_01.mp4\n\n\n"
    string_to_sign = f"sha1\n{query['q-sign-time'][0]}\n{hashlib.sha1(sign_string.encode()).hexdigest()}\n"
    expected = hmac_mod.new(b"secretexample", string_to_sign.encode(), hashlib.sha1).hexdigest()
    assert query["q-signature"] == [expected]


def test_cos_mode_degrades_to_local_when_credentials_missing(client, monkeypatch):
    monkeypatch.setenv("STORAGE_BACKEND", "cos")
    monkeypatch.delenv("COS_BUCKET", raising=False)
    from minna.domains.catalog.signing import storage_backend_mode

    assert storage_backend_mode() == "local"


# ---------------------------------------------------------------------------
# PostgreSQL backend (Spec 04 Step 2)
# ---------------------------------------------------------------------------

_PG_TABLES_BY_USER: tuple[tuple[str, str], ...] = (
    ("minute_ledger", "user_id"),
    ("chat_messages", "user_id"),
    ("chat_sessions", "user_id"),
    ("action_plans", "user_id"),
    ("consent_records", "user_id"),
    ("deletion_requests", "user_id"),
    ("user_identities", "user_id"),
    ("users", "id"),
)


def _pg_phone() -> str:
    return f"+86138{uuid.uuid4().hex[:8]}"


@pytest.fixture()
def pg_backend(monkeypatch):
    monkeypatch.setenv("MINNA_STORE_BACKEND", "postgres")
    monkeypatch.setenv("STORAGE_BACKEND", "local")
    try:
        with get_session_factory()() as session:
            session.execute(text("SELECT 1"))
    except Exception as exc:  # pragma: no cover - local PG not running
        pytest.skip(f"postgres unavailable: {exc}")
    assert is_pg_enabled() is True
    yield


@pytest.fixture()
def pg_users(pg_backend):
    """Track user ids created by the test and purge every related PG row."""
    created: list[str] = []
    yield created
    if not created:
        return
    ids = list(dict.fromkeys(created))
    with get_engine().begin() as conn:
        conn.exec_driver_sql("ALTER TABLE minute_ledger DISABLE TRIGGER trg_minute_ledger_append_only")
        try:
            for table, column in _PG_TABLES_BY_USER:
                conn.execute(text(f"DELETE FROM {table} WHERE {column} = ANY(:ids)"), {"ids": ids})
        finally:
            conn.exec_driver_sql("ALTER TABLE minute_ledger ENABLE TRIGGER trg_minute_ledger_append_only")


@pytest.fixture()
def pg_catalog_table(pg_backend):
    """Start from an empty media_catalog_items so the seed path is exercised."""
    with get_engine().begin() as conn:
        conn.exec_driver_sql("DELETE FROM media_catalog_items")
    yield
    # Leave the idempotent sample set in place: it is content data consumed by
    # the running dev API, and ensure_catalog_seed() recreates it on demand.


def test_pg_home_seeds_and_serves_all_sections(client, pg_catalog_table):
    _, headers = login_and_consent(client, phone=_pg_phone())
    res = client.get("/api/v1/catalog/home", headers=headers)
    assert res.status_code == 200
    body = res.json()
    assert [v["category_code"] for v in body["video_library"]] == list(service.VIDEO_CATEGORY_ORDER)
    assert len(body["audio_calm"]) >= 1 and len(body["toolbox"]) >= 1
    assert body["remaining_seconds"] == 1200

    with get_session_factory()() as session:
        rows = session.execute(
            text("SELECT id, school_id, section, is_published, sort_order FROM media_catalog_items ORDER BY sort_order")
        ).all()
    assert len(rows) == 12  # 8 video categories + 1 audio + 3 tools
    assert all(row.school_id == "sz_pilot" for row in rows)
    assert all(row.is_published for row in rows)
    assert {row.section for row in rows} == {"video_library", "audio_calm", "toolbox"}

    # Second call must not duplicate anything (idempotent seed).
    client.get("/api/v1/catalog/home", headers=headers)
    with get_session_factory()() as session:
        assert session.execute(text("SELECT count(*) FROM media_catalog_items")).scalar() == 12


def test_pg_browsing_never_writes_ledger_rows(client, pg_users, pg_catalog_table, local_media_root):
    phone = _pg_phone()
    body = client.post("/api/v1/auth/sms/verify", json={"phone_e164": phone, "otp_code": "123456"}).json()
    uid = body["user_id"]
    pg_users.append(uid)
    headers = {"Authorization": f"Bearer {body['access_token']}"}
    assert client.post("/api/v1/consent/accept", json={}, headers=headers).status_code == 200

    def ledger_snapshot() -> tuple[int, int]:
        from minna.shared.ledger import resolve_balance_seconds

        with get_session_factory()() as session:
            count = session.execute(
                text("SELECT count(*) FROM minute_ledger WHERE user_id = :uid"), {"uid": uid}
            ).scalar()
        return int(count), resolve_balance_seconds(uid)

    before = ledger_snapshot()
    assert before == (1, 1200)  # only the welcome grant

    for item_id in ("vid_01", "aud_01", "tool_01"):
        links = client.get(f"/api/v1/catalog/items/{item_id}/play-url", headers=headers).json()
        for url in (links["play_url"], links["printable_url"]):
            if url:
                assert _fetch_media(client, url).status_code == 200
    assert client.get("/api/v1/catalog/home", headers=headers).status_code == 200

    after = ledger_snapshot()
    assert after == before


def test_pg_play_url_streams_local_file(client, pg_users, pg_catalog_table, monkeypatch, tmp_path):
    monkeypatch.setenv(MEDIA_DIR_ENV, str(tmp_path))
    demo = tmp_path / "catalog/tools/visual_schedule_demo.mp4"
    demo.parent.mkdir(parents=True, exist_ok=True)
    demo.write_bytes(b"pg-mode-demo-bytes")
    printable = tmp_path / "catalog/tools/visual_schedule_printable.pdf"
    printable.write_bytes(b"%PDF-1.4 pg-mode printable")

    body = client.post("/api/v1/auth/sms/verify", json={"phone_e164": _pg_phone(), "otp_code": "123456"}).json()
    pg_users.append(body["user_id"])
    headers = {"Authorization": f"Bearer {body['access_token']}"}
    assert client.post("/api/v1/consent/accept", json={}, headers=headers).status_code == 200

    links = client.get("/api/v1/catalog/items/tool_01/play-url", headers=headers).json()
    assert links["expires_in_sec"] == 900 and links["storage_backend"] == "local"
    assert links["play_url"] and links["printable_url"]
    assert _fetch_media(client, links["play_url"]).content == b"pg-mode-demo-bytes"
    assert _fetch_media(client, links["printable_url"]).content == b"%PDF-1.4 pg-mode printable"
