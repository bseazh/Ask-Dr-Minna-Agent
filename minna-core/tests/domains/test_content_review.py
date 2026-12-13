"""WP3a/WP3b: the content review gate on media_catalog_items (C1/C2) + articles (C3/C4).

Contract under test:
- every upload (direct or upload-center mirror) and article lands
  ``pending_review`` and is invisible to parents;
- a reviewer's approval makes it visible immediately; a rejection keeps it
  hidden and records the reason;
- separation of duties: the uploader cannot review their own upload unless
  they are the ops super admin, whose decision is stamped ``self_review``;
- an approved item that is taken down disappears immediately;
- editing an article re-enters pending review.
"""
from __future__ import annotations

from tests.conftest import login_and_consent

OPS_PHONE = "+8613911120000"
UPLOADER_PHONE = "+8613911120001"
REVIEWER_PHONE = "+8613911120002"
PARENT_PHONE = "+8613911120003"


def _ops(client):
    return login_and_consent(client, phone=OPS_PHONE, role="ops")


def _uploader(client):
    return login_and_consent(client, phone=UPLOADER_PHONE, role="uploader")


def _reviewer(client):
    return login_and_consent(client, phone=REVIEWER_PHONE, role="reviewer")


def _parent(client):
    return login_and_consent(client, phone=PARENT_PHONE)


def _upload_video(client, headers, title: str) -> dict:
    resp = client.post(
        "/api/v1/admin/catalog/videos/upload",
        data={"title_zh": title, "duration_sec": "60"},
        files={"file": ("lesson.mp4", b"\x00\x00\x00\x18ftypmp42", "video/mp4")},
        headers=headers,
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


def _approve(client, headers, item_id: str) -> dict:
    resp = client.post(
        f"/api/v1/admin/catalog/items/{item_id}/review",
        json={"decision": "approved"},
        headers=headers,
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


def _home_video_titles(client, headers) -> list[str]:
    home = client.get("/api/v1/catalog/home", headers=headers).json()
    return [i["title_zh"] for i in home["video_library"]]


# ---------------------------------------------------------------------------
# C1: pending -> invisible; approved -> visible
# ---------------------------------------------------------------------------


def test_upload_pending_invisible_then_approved_visible(client):
    uploader_h = _uploader(client)[1]
    _, parent_h = _parent(client)

    body = _upload_video(client, uploader_h, "情绪安抚示范课")
    assert body["review_status"] == "pending_review"
    assert "情绪安抚示范课" not in _home_video_titles(client, parent_h)

    # Not even the play-url escape hatch works for a pending row.
    play = client.get(f"/api/v1/catalog/items/{body['item']['id']}/play-url", headers=parent_h)
    assert play.status_code == 404

    _, reviewer_h = _reviewer(client)
    assert "情绪安抚示范课" not in _home_video_titles(client, parent_h)
    _approve(client, reviewer_h, body["item"]["id"])
    assert "情绪安抚示范课" in _home_video_titles(client, parent_h)


# ---------------------------------------------------------------------------
# C1: rejection records the reason and keeps the row hidden
# ---------------------------------------------------------------------------


def test_rejection_keeps_hidden_and_records_reason(client):
    uploader_h = _uploader(client)[1]
    _, reviewer_h = _reviewer(client)
    _, parent_h = _parent(client)

    body = _upload_video(client, uploader_h, "待驳回的视频")
    reject = client.post(
        f"/api/v1/admin/catalog/items/{body['item']['id']}/review",
        json={"decision": "rejected", "comment": "画面抖动，重传"},
        headers=reviewer_h,
    )
    assert reject.status_code == 200, reject.text
    assert reject.json()["review_status"] == "rejected"

    entry = next(
        i
        for i in client.get(
            "/api/v1/admin/catalog/items", params={"status": "rejected"}, headers=uploader_h
        ).json()["items"]
        if i["id"] == body["item"]["id"]
    )
    assert entry["review_comment"] == "画面抖动，重传"
    assert entry["reviewer_id"]
    assert "待驳回的视频" not in _home_video_titles(client, parent_h)

    # A fixed upload can be approved afterwards and becomes visible.
    _approve(client, reviewer_h, body["item"]["id"])
    assert "待驳回的视频" in _home_video_titles(client, parent_h)


# ---------------------------------------------------------------------------
# C1: separation of duties (uploader cannot self-review; ops can, flagged)
# ---------------------------------------------------------------------------


def test_uploader_role_cannot_call_review_endpoint(client):
    uploader_h = _uploader(client)[1]
    body = _upload_video(client, uploader_h, "自审越权")
    resp = client.post(
        f"/api/v1/admin/catalog/items/{body['item']['id']}/review",
        json={"decision": "approved"},
        headers=uploader_h,
    )
    # The uploader role never reaches the handler (FORBIDDEN_ROLE), and the
    # row stays pending — nothing was approved.
    assert resp.status_code == 403
    assert resp.json()["detail"]["code"] == "FORBIDDEN_ROLE"
    assert body["review_status"] == "pending_review"


def test_reviewer_matching_uploader_rejected_ops_self_review_flagged(client):
    """A non-ops reviewer who IS the uploader gets 403; ops self-review passes
    with the ``self_review`` stamp the backoffice can filter on."""
    from sqlalchemy import select

    from minna.db.models import MediaCatalogItem, User
    from minna.db.session import get_session_factory

    _, uploader_h = _uploader(client)
    _, parent_h = _parent(client)
    body = _upload_video(client, uploader_h, "审核人即上传人")

    # Make a reviewer account the uploader of record for this row.
    _, reviewer_h = _reviewer(client)
    reviewer_uid = None
    with get_session_factory()() as db:
        reviewer_uid = db.scalar(select(User.id).where(User.phone_e164 == REVIEWER_PHONE))
        row = db.get(MediaCatalogItem, body["item"]["id"])
        row.uploader_id = reviewer_uid
        db.commit()

    forbidden = client.post(
        f"/api/v1/admin/catalog/items/{body['item']['id']}/review",
        json={"decision": "approved"},
        headers=reviewer_h,
    )
    assert forbidden.status_code == 403
    assert forbidden.json()["detail"]["code"] == "SELF_APPROVAL_FORBIDDEN"
    assert "审核人即上传人" not in _home_video_titles(client, parent_h)

    # Ops (super admin) reviewing their own upload is allowed and stamped.
    _, ops_h = _ops(client)
    ops_body = _upload_video(client, ops_h, "超管自审条目")
    assert ops_body["review_status"] == "pending_review"
    reviewed = client.post(
        f"/api/v1/admin/catalog/items/{ops_body['item']['id']}/review",
        json={"decision": "approved"},
        headers=ops_h,
    )
    assert reviewed.status_code == 200, reviewed.text
    assert reviewed.json()["self_review"] is True

    # The backoffice inventory surfaces the flag for filtering.
    entry = next(
        i
        for i in client.get("/api/v1/admin/catalog/items", headers=ops_h).json()["items"]
        if i["id"] == ops_body["item"]["id"]
    )
    assert entry["self_review"] is True
    assert entry["uploader_id"]  # ops user id on record


# ---------------------------------------------------------------------------
# C2: the review queue spans all four content kinds
# ---------------------------------------------------------------------------


def test_review_queue_spans_four_content_kinds(client):
    uploader_h = _uploader(client)[1]
    _, reviewer_h = _reviewer(client)

    _upload_video(client, uploader_h, "队列视频")
    audio = client.post(
        "/api/v1/admin/catalog/audio/upload",
        data={"title_zh": "队列音频"},
        files={"file": ("calm.mp3", b"\xff\xfbqueue", "audio/mpeg")},
        headers=uploader_h,
    ).json()
    tool = client.post(
        "/api/v1/admin/catalog/toolbox/upload",
        data={"title_zh": "队列工具"},
        files={"printable_file": ("tool.pdf", b"%PDF-1.4 queue", "application/pdf")},
        headers=uploader_h,
    ).json()
    article = client.post(
        "/api/v1/admin/catalog/articles",
        json={"title_zh": "队列文章", "body_zh": "正文第一段。\n\n正文第二段。"},
        headers=uploader_h,
    ).json()

    queue = client.get("/api/v1/admin/catalog/review-queue", headers=reviewer_h).json()
    ids = [i["id"] for i in queue["items"]]
    assert {audio["item"]["id"], tool["item"]["id"], article["item"]["id"]} <= set(ids)
    kinds = {i["content_type"] for i in queue["items"]}
    assert kinds == {"media", "article"}
    sections = {i["section"] for i in queue["items"]}
    assert {"video_library", "audio_calm", "toolbox", "article"} <= sections


# ---------------------------------------------------------------------------
# C1: takedown hides an approved row immediately
# ---------------------------------------------------------------------------


def test_approved_then_takedown_disappears_immediately(client):
    uploader_h = _uploader(client)[1]
    _, reviewer_h = _reviewer(client)
    _, parent_h = _parent(client)

    body = _upload_video(client, uploader_h, "下架目标")
    _approve(client, reviewer_h, body["item"]["id"])
    assert "下架目标" in _home_video_titles(client, parent_h)

    down = client.delete(f"/api/v1/admin/catalog/items/{body['item']['id']}", headers=reviewer_h)
    assert down.status_code == 200
    assert "下架目标" not in _home_video_titles(client, parent_h)
    play = client.get(f"/api/v1/catalog/items/{body['item']['id']}/play-url", headers=parent_h)
    assert play.status_code == 404


# ---------------------------------------------------------------------------
# C3/C4: articles — pending gate, reader body, edit re-enters review
# ---------------------------------------------------------------------------


def _article_titles(client, headers) -> list[str]:
    resp = client.get("/api/v1/catalog/articles", headers=headers)
    assert resp.status_code == 200, resp.text
    return [a["title_zh"] for a in resp.json()["articles"]]


def test_article_full_lifecycle(client):
    uploader_h = _uploader(client)[1]
    _, reviewer_h = _reviewer(client)
    _, parent_h = _parent(client)

    created = client.post(
        "/api/v1/admin/catalog/articles",
        json={
            "title_zh": "如何应对孩子开学焦虑",
            "summary_zh": "三个可以今晚就用的对话开场",
            "body_zh": "开学前一晚最容易紧张。\n\n提前一起整理书包能降低不确定感。",
        },
        headers=uploader_h,
    )
    assert created.status_code == 200, created.text
    item = created.json()["item"]
    assert created.json()["review_status"] == "pending_review"

    # Pending: absent from the parent list, 404 on the reader.
    assert "如何应对孩子开学焦虑" not in _article_titles(client, parent_h)
    assert (
        client.get(f"/api/v1/catalog/articles/{item['id']}", headers=parent_h).status_code == 404
    )

    _approve(client, reviewer_h, item["id"])
    assert "如何应对孩子开学焦虑" in _article_titles(client, parent_h)
    detail = client.get(f"/api/v1/catalog/articles/{item['id']}", headers=parent_h).json()["article"]
    assert "提前一起整理书包" in detail["body_zh"]

    # Editing resets approval: back to pending and hidden again.
    edited = client.patch(
        f"/api/v1/admin/catalog/articles/{item['id']}",
        json={"body_zh": "修订后的正文。"},
        headers=uploader_h,
    )
    assert edited.status_code == 200, edited.text
    assert edited.json()["review_status"] == "pending_review"
    assert "如何应对孩子开学焦虑" not in _article_titles(client, parent_h)
    assert (
        client.get(f"/api/v1/catalog/articles/{item['id']}", headers=parent_h).status_code == 404
    )

    # Re-approval serves the revised body.
    _approve(client, reviewer_h, item["id"])
    detail = client.get(f"/api/v1/catalog/articles/{item['id']}", headers=parent_h).json()["article"]
    assert "修订后的正文" in detail["body_zh"]


def test_article_requires_body_and_media_rows_not_editable_as_article(client):
    uploader_h = _uploader(client)[1]

    empty = client.post(
        "/api/v1/admin/catalog/articles",
        json={"title_zh": "空正文", "body_zh": "   "},
        headers=uploader_h,
    )
    assert empty.status_code == 400
    assert empty.json()["detail"]["code"] == "ARTICLE_BODY_REQUIRED"

    # A media row can never be edited through the article endpoint.
    media = _upload_video(client, uploader_h, "普通视频")
    resp = client.patch(
        f"/api/v1/admin/catalog/articles/{media['item']['id']}",
        json={"body_zh": "不该生效"},
        headers=uploader_h,
    )
    assert resp.status_code == 404
