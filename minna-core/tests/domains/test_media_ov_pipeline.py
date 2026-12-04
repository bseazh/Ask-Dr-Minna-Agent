"""Spec 15 Wave 9 轨 1 · 音视频自动抽轨转写构建 OpenViking 知识库流水线测试.

覆盖:
- transcribe: backend 决策 (dashscope 默认 / 无 key 回退 mock / 显式 mock)、
  四段结构化 Markdown、180s 切片计划、dashscope payload 形状、零原文日志红线。
- ov_ingest: 媒体资产以 ``<stem>.md`` 字节流入库, 原 storage_key 保留供播放。
- 上传接口: ops ``auto_publish`` 一键直发白名单 / uploader 红线 4 无效且自审 403、
  ``also_publish_catalog`` 一鱼两吃写 media_catalog_items、4 阶段 pipeline 状态机。
- voice turn (T1.2): 顶层 ``transcript`` / ``audio_base64`` / ``degraded`` 契约。
"""
from __future__ import annotations

import base64
import logging
import math
import struct
import wave

import pytest

from minna.db.adapters import get_storage
from minna.domains.catalog import service as catalog_service
from minna.domains.knowledge import service as knowledge_service
from minna.worker import ov_ingest, transcribe as transcriber
from tests.conftest import login_and_consent

GUIDE_TEXT = "Morning routine guide with a visual schedule and one instruction at a time."

FAKE_TRANSCRIPT = "孩子发脾气的时候，先蹲下来描述他的情绪，再给出两个可选项。"
FAKE_STRUCTURED = (
    "# 孩子发脾气时的陪伴法\n\n"
    "## 核心育儿要点\n- 先共情再引导\n\n"
    "## 实操沟通话术示例\n- 「你看起来很生气，我在这里陪你。」\n\n"
    "## 完整语音转写全文\n"
    f"{FAKE_TRANSCRIPT}\n"
)


def _isolate_storage(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("MINNA_STORAGE_LOCAL_DIR", str(tmp_path / "storage"))
    monkeypatch.setattr("minna.db.adapters._storage", None)


def _strip_media_credentials(monkeypatch) -> None:
    for key in (
        "DASHSCOPE_API_KEY",
        "DASHSCOPE_BASE_URL",
        "TRANSCRIBE_BACKEND",
        "DASHSCOPE_ASR_MODEL",
        "DASHSCOPE_STRUCTURE_MODEL",
    ):
        monkeypatch.delenv(key, raising=False)


def _make_wav(seconds: float = 1.0, rate: int = 16000) -> bytes:
    """A real 16 kHz mono WAV so genuine ffmpeg preprocess runs stay honest."""
    import io

    frames = int(rate * seconds)
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(rate)
        handle.writeframes(b"".join(
            struct.pack("<h", int(8000 * math.sin(2 * math.pi * 440 * i / rate)))
            for i in range(frames)
        ))
    return buffer.getvalue()


def _capture_chat(monkeypatch, transcript: str = FAKE_TRANSCRIPT, structured: str = FAKE_STRUCTURED):
    """Record every Bailian chat/completions payload; return canned replies."""
    calls: list[dict] = []

    def fake_chat(payload):
        calls.append(payload)
        model = str(payload.get("model") or "")
        if transcriber.DEFAULT_STRUCTURE_MODEL in model or "flash" not in model:
            return structured
        return transcript

    monkeypatch.setattr(transcriber, "_chat_completion", fake_chat)
    return calls


# ---------------------------------------------------------------------------
# transcribe.py: backend 决策 / 结构化 Markdown / 切片 / payload 形状 / 红线 2
# ---------------------------------------------------------------------------

def test_active_backend_selection(monkeypatch):
    _strip_media_credentials(monkeypatch)
    assert transcriber.active_backend() == transcriber.MOCK  # no key -> mock (unit tests)
    monkeypatch.setenv("DASHSCOPE_API_KEY", "sk-test")
    assert transcriber.active_backend() == transcriber.DASHSCOPE  # production default
    monkeypatch.setenv("TRANSCRIBE_BACKEND", "mock")
    assert transcriber.active_backend() == transcriber.MOCK  # explicit mock wins
    monkeypatch.delenv("DASHSCOPE_API_KEY")
    monkeypatch.setenv("TRANSCRIBE_BACKEND", "dashscope")
    assert transcriber.active_backend() == transcriber.MOCK  # key required either way


def test_mock_markdown_keeps_four_section_shape(monkeypatch):
    _strip_media_credentials(monkeypatch)
    outcome = transcriber.transcribe_media(
        content=b"mp3-bytes", filename="clip.mp3", title="情绪引导课", asset_type="audio"
    )
    assert outcome["backend"] == transcriber.MOCK
    assert outcome["degraded"] is False
    markdown = outcome["markdown"]
    for section in ("# 情绪引导课", "## 核心育儿要点", "## 实操沟通话术示例", "## 完整语音转写全文"):
        assert section in markdown


def test_segment_count_matches_180s_rule():
    assert transcriber.segment_count(0) == 1
    assert transcriber.segment_count(180) == 1
    assert transcriber.segment_count(181) == 2
    assert transcriber.segment_count(360) == 2
    assert transcriber.segment_count(361) == 3
    assert transcriber.segment_count(60 * 25) == math.ceil(1500 / 180)


def test_dashscope_asr_payload_shape(monkeypatch):
    """线上实测契约（2026-12-02 矩阵）：audio 纯字符串 data-URL 且 content 仅音频一个 part。

    dict ``{"url": ...}`` → 500 pydantic 校验错；带任意 text part → 400
    "dedicated task 'asr' does not support this input"。与 voice/service.py
    asr_transcribe（线上 200 逐字命中）完全同形。
    """
    monkeypatch.setenv("DASHSCOPE_API_KEY", "sk-test")
    captured = _capture_chat(monkeypatch)
    text = transcriber._asr_segment(b"seg-bytes")
    assert text == FAKE_TRANSCRIPT
    payload = captured[0]
    assert payload["model"] == transcriber.DEFAULT_ASR_MODEL
    content = payload["messages"][0]["content"]
    assert len(content) == 1  # ASR 专用任务：单 part，无处放 prompt
    assert content[0]["type"] == "audio"
    assert isinstance(content[0]["audio"], str)  # 纯字符串，不是 {"url": ...} dict
    assert content[0]["audio"].startswith("data:audio/mp3;base64,")
    assert base64.b64decode(content[0]["audio"].split(",", 1)[1]) == b"seg-bytes"
    assert "input_audio" not in str(payload)
    assert '"url"' not in str(payload)


def test_dashscope_pipeline_structures_via_qwen_flash(monkeypatch):
    if not transcriber.ffmpeg_available():
        pytest.skip("system ffmpeg/ffprobe unavailable")
    monkeypatch.setenv("DASHSCOPE_API_KEY", "sk-test")
    captured = _capture_chat(monkeypatch)
    wav_bytes = _make_wav(1.0)
    outcome = transcriber._dashscope_pipeline(wav_bytes, "clip.wav", "情绪引导课")
    assert outcome["structured"] is True
    assert outcome["segments"] == 1
    assert outcome["transcript_chars"] == len(FAKE_TRANSCRIPT)
    assert outcome["markdown"].startswith("# ")
    assert "## 完整语音转写全文" in outcome["markdown"]
    models = [str(p["model"]) for p in captured]
    assert models == [transcriber.DEFAULT_ASR_MODEL, transcriber.DEFAULT_STRUCTURE_MODEL]


def test_transcribe_media_injected_pipeline_and_degradation(monkeypatch):
    _strip_media_credentials(monkeypatch)
    monkeypatch.setenv("DASHSCOPE_API_KEY", "sk-test")

    def good_pipeline(content, filename, title):
        return {
            "markdown": FAKE_STRUCTURED,
            "structured": True,
            "segments": 2,
            "duration_seconds": 240.0,
            "transcript_chars": len(FAKE_TRANSCRIPT),
        }

    outcome = transcriber.transcribe_media(
        content=b"media", filename="long.mp4", title="长视频课", asset_type="video", pipeline=good_pipeline
    )
    assert outcome["degraded"] is False
    assert outcome["markdown"] == FAKE_STRUCTURED

    def broken_pipeline(content, filename, title):
        raise RuntimeError("ffmpeg missing")

    degraded = transcriber.transcribe_media(
        content=b"media", filename="long.mp4", title="长视频课", asset_type="video", pipeline=broken_pipeline
    )
    assert degraded["backend"] == transcriber.MOCK
    assert degraded["degraded"] is True
    assert "ffmpeg missing" in degraded["reason"]
    assert "## 完整语音转写全文" in degraded["markdown"]


def test_transcribe_logs_never_carry_transcript(monkeypatch, caplog):
    """红线 2: 即便转写结果携带原文，transcribe_media 自身日志也只打元数据。"""
    _strip_media_credentials(monkeypatch)
    monkeypatch.setenv("DASHSCOPE_API_KEY", "sk-test")
    secret = "绝密原文句子不应出现在日志里"

    def pipeline_with_secret(content, filename, title):
        return {
            "markdown": f"# t\n\n## 完整语音转写全文\n{secret}\n",
            "structured": True,
            "segments": 1,
            "duration_seconds": 12.0,
            "transcript_chars": len(secret),
        }

    with caplog.at_level(logging.INFO, logger="minna.worker.transcribe"):
        outcome = transcriber.transcribe_media(
            content=b"media-bytes", filename="a.mp4", title="t", asset_type="video",
            pipeline=pipeline_with_secret,
        )
    assert secret in outcome["markdown"]  # 原文进入知识库正文是预期行为
    for record in caplog.records:
        message = record.getMessage()
        assert secret not in message
        assert FAKE_TRANSCRIPT not in message
    # 零原文红线允许的元数据字段依旧在场。
    assert any("asr ok" in r.getMessage() and "media=" in r.getMessage() for r in caplog.records)


# ---------------------------------------------------------------------------
# ov_ingest.py: 媒体 -> <stem>.md 字节流, storage_key 保留
# ---------------------------------------------------------------------------

def test_ingest_version_media_uploads_markdown(monkeypatch, tmp_path):
    _isolate_storage(monkeypatch, tmp_path)
    _strip_media_credentials(monkeypatch)
    submitted: list[dict] = []

    def fake_upload_resource(*, filename, content, version_id):
        submitted.append({"filename": filename, "content": content})
        return {"uri": f"viking://resources/uploads/{filename}", "mode": "selfhosted", "degraded": False, "reason": "", "attempts": []}

    monkeypatch.setattr(ov_ingest, "upload_resource", fake_upload_resource)
    storage_key, _ = get_storage().save("tantrum_class.mp4", b"fake-mp4-bytes", prefix="knowledge")
    created = knowledge_service.create_asset_with_version(
        title="孩子发脾气怎么办",
        asset_type="video",
        license_source="Dr Minna Official Teaching Pack 2026",
        uploader_id="usr_1",
        storage_key=storage_key,
        source_filename="tantrum_class.mp4",
        parse_status=knowledge_service.TRANSCRIBING,
    )
    version_id = created["version"]["id"]

    result = ov_ingest.ingest_version(version_id, worker_id="test")
    assert result["parse_status"] == knowledge_service.READY
    assert result["ov_resource_uri"].startswith("viking://")
    assert result["upload_filename"] == "tantrum_class.md"
    payload = submitted[0]
    assert payload["filename"] == "tantrum_class.md"
    assert payload["content"].decode("utf-8").startswith("# 孩子发脾气怎么办")
    assert "## 完整语音转写全文" in payload["content"].decode("utf-8")
    # 原音视频 storage_key 必须保留供播放。
    assert knowledge_service.get_version(version_id)["storage_key"] == storage_key


# ---------------------------------------------------------------------------
# 上传接口: auto_publish 红线 / 一鱼两吃 / 4 阶段 pipeline 状态机
# ---------------------------------------------------------------------------

def _upload_media(client, headers, *, role="uploader", filename="calm_talk.mp3", **form):
    data = {
        "title": form.pop("title", "给疲惫的你 · 晚安引导"),
        "license_source": "Dr Minna Official Teaching Pack 2026",
    }
    data.update(form)
    return client.post(
        "/api/v1/admin/knowledge/assets/upload",
        files={"file": (filename, b"fake-media-bytes", "audio/mpeg" if filename.endswith(".mp3") else "video/mp4")},
        data=data,
        headers=headers,
    )


def test_assets_upload_auto_publish_ops_lands_whitelist(client, monkeypatch, tmp_path, fake_selfhost_ov):
    _isolate_storage(monkeypatch, tmp_path)
    _strip_media_credentials(monkeypatch)
    _, ops_h = login_and_consent(client, phone="+8613800000091", role="ops")

    up = _upload_media(client, ops_h, auto_publish="true")
    assert up.status_code == 200, up.text
    body = up.json()
    assert body["auto_published"] is True
    assert body["publish_status"] == "published"
    assert body["parse_status"] == "ready"
    assert body["ov_resource_uri"].startswith("viking://")
    assert body["ov_resource_uri"] in client.get("/api/v1/internal/knowledge/whitelist").json()["published_uris"]

    pipeline = client.get(
        f"/api/v1/admin/knowledge/versions/{body['version_id']}/pipeline", headers=ops_h
    ).json()
    assert pipeline["stage"] == "published"
    assert pipeline["publish_status"] == "published"
    assert pipeline["ov_mode"] == "selfhosted"
    assert pipeline["transcript_chars"] > 0
    assert "# 给疲惫的你 · 晚安引导" in pipeline["preview_markdown"]


def test_assets_upload_auto_publish_uploader_ignored_and_self_review_403(client, monkeypatch, tmp_path, fake_selfhost_ov):
    _isolate_storage(monkeypatch, tmp_path)
    _strip_media_credentials(monkeypatch)
    _, uploader_h = login_and_consent(client, phone="+8613800000092", role="uploader")

    up = _upload_media(client, uploader_h, auto_publish="true")
    assert up.status_code == 200, up.text
    body = up.json()
    assert body["auto_published"] is False  # redline 4: auto_publish is void for uploaders
    assert body["publish_status"] == "pending_review"
    assert body["ov_resource_uri"] not in client.get("/api/v1/internal/knowledge/whitelist").json()["published_uris"]

    self_rev = client.post(
        f"/api/v1/admin/knowledge/versions/{body['version_id']}/review",
        json={"decision": "approved"},
        headers=uploader_h,
    )
    # 红线 4: 上传员永远过不了审——角色墙 (FORBIDDEN_ROLE) 与审核人分离
    # (SELF_APPROVAL_FORBIDDEN) 两层 403 依旧行之有效。
    assert self_rev.status_code == 403
    assert self_rev.json()["detail"]["code"] in ("FORBIDDEN_ROLE", "SELF_APPROVAL_FORBIDDEN")

    # ops 上传但不勾 auto_publish 时，自审依旧精确命中 SELF_APPROVAL_FORBIDDEN
    # （审核人分离对 ops 同样生效，auto_publish 是唯一的 ops 直发通道）。
    _, ops_h = login_and_consent(client, phone="+8613800000953", role="ops")
    ops_up = _upload_media(client, ops_h, title="Ops 不勾直发的音频")
    assert ops_up.status_code == 200
    self_rev2 = client.post(
        f"/api/v1/admin/knowledge/versions/{ops_up.json()['version_id']}/review",
        json={"decision": "approved"},
        headers=ops_h,
    )
    assert self_rev2.status_code == 403
    assert self_rev2.json()["detail"]["code"] == "SELF_APPROVAL_FORBIDDEN"


def test_assets_upload_also_publish_catalog_one_file_two_consumers(client, monkeypatch, tmp_path, fake_selfhost_ov):
    _isolate_storage(monkeypatch, tmp_path)
    _strip_media_credentials(monkeypatch)
    _, ops_h = login_and_consent(client, phone="+8613800000093", role="ops")
    _, parent_h = login_and_consent(client, phone="+8613800000903")  # 家长端验收同一份文件

    up = _upload_media(
        client, ops_h,
        also_publish_catalog="true",
        catalog_section="audio_calm",
        auto_publish="true",
    )
    assert up.status_code == 200, up.text
    body = up.json()
    assert body["catalog_item_id"]
    item = catalog_service.get_item(body["catalog_item_id"])
    assert item["section"] == "audio_calm"
    assert item["is_published"] is True
    assert item["cos_key"] == body["storage"]["key"]  # 同一份流式落盘文件
    assert item["duration_sec"] >= 1

    pipeline = client.get(
        f"/api/v1/admin/knowledge/versions/{body['version_id']}/pipeline", headers=ops_h
    ).json()
    assert pipeline["catalog_item_id"] == body["catalog_item_id"]

    # 家长端内容库立即出现这条音频。
    home = client.get("/api/v1/catalog/home", headers=parent_h).json()
    assert "给疲惫的你 · 晚安引导" in [i["title_zh"] for i in home["audio_calm"]]


def test_assets_upload_video_catalog_with_category(client, monkeypatch, tmp_path, fake_selfhost_ov):
    _isolate_storage(monkeypatch, tmp_path)
    _strip_media_credentials(monkeypatch)
    _, ops_h = login_and_consent(client, phone="+8613800000094", role="ops")

    up = _upload_media(
        client, ops_h,
        filename="tantrum.mp4",
        title="孩子发脾气时如何陪伴",
        also_publish_catalog="true",
        catalog_section="video_library",
        category_code="emotion_behavior",
    )
    assert up.status_code == 200, up.text
    body = up.json()
    assert body["catalog_item_id"]
    item = catalog_service.get_item(body["catalog_item_id"])
    assert item["section"] == "video_library"
    assert item["category_code"] == "emotion_behavior"


def test_assets_upload_catalog_requires_media_and_valid_section(client, monkeypatch, tmp_path):
    _isolate_storage(monkeypatch, tmp_path)
    _, uploader_h = login_and_consent(client, phone="+8613800000095", role="uploader")

    doc = client.post(
        "/api/v1/admin/knowledge/assets/upload",
        files={"file": ("guide.txt", GUIDE_TEXT.encode("utf-8"), "text/plain")},
        data={
            "title": "纯文档",
            "license_source": "Dr Minna Official Teaching Pack 2026",
            "also_publish_catalog": "true",
            "catalog_section": "audio_calm",
        },
        headers=uploader_h,
    )
    assert doc.status_code == 400
    assert doc.json()["detail"]["code"] == "CATALOG_PUBLISH_REQUIRES_MEDIA"

    media_bad_section = _upload_media(
        client, uploader_h, also_publish_catalog="true", catalog_section="toolbox"
    )
    assert media_bad_section.status_code == 400
    assert media_bad_section.json()["detail"]["code"] == "INVALID_CATALOG_SECTION"


def test_pipeline_endpoint_stage_machine(client, monkeypatch, tmp_path, fake_selfhost_ov):
    """uploaded -> structuring -> ingested_ov -> published 走一遍真实状态机。"""
    _isolate_storage(monkeypatch, tmp_path)
    for key in ("DASHSCOPE_API_KEY", "TRANSCRIBE_BACKEND"):
        monkeypatch.delenv(key, raising=False)
    _, uploader_h = login_and_consent(client, phone="+8613800000096", role="uploader")
    _, reviewer_h = login_and_consent(client, phone="+8613800000097", role="reviewer")

    up = client.post(
        "/api/v1/admin/knowledge/assets/upload",
        files={"file": ("guide.txt", GUIDE_TEXT.encode("utf-8"), "text/plain")},
        data={"title": "Pipeline Stage Doc", "license_source": "Dr Minna Official Teaching Pack 2026"},
        headers=uploader_h,
    )
    assert up.status_code == 200, up.text
    version_id = up.json()["version_id"]
    pipeline = client.get(
        f"/api/v1/admin/knowledge/versions/{version_id}/pipeline", headers=uploader_h
    ).json()
    assert pipeline["version_id"] == version_id
    assert pipeline["stage"] == "ingested_ov"
    assert pipeline["ov_resource_uri"].startswith("viking://")
    assert pipeline["transcript_chars"] > 0
    assert "Pipeline Stage Doc" in pipeline["preview_markdown"]

    rev = client.post(
        f"/api/v1/admin/knowledge/versions/{version_id}/review",
        json={"decision": "approved"},
        headers=reviewer_h,
    )
    assert rev.status_code == 200
    pipeline = client.get(
        f"/api/v1/admin/knowledge/versions/{version_id}/pipeline", headers=reviewer_h
    ).json()
    assert pipeline["stage"] == "published"

    missing = client.get("/api/v1/admin/knowledge/versions/ver_missing/pipeline", headers=uploader_h)
    assert missing.status_code == 404


def test_media_upload_pipeline_starts_transcribing_then_ingested(client, monkeypatch, tmp_path):
    """媒体上传后 pipeline 先报 transcribing；inline ingest 完成后推进到 ingested_ov。

    不挂 fake OV（local 兜底），观察 stage 的真实推进与 ov_mode 标记。
    """
    _isolate_storage(monkeypatch, tmp_path)
    _strip_media_credentials(monkeypatch)
    monkeypatch.setenv("KB_FALLBACK_MODE", "local")
    _, uploader_h = login_and_consent(client, phone="+8613800000098", role="uploader")

    up = _upload_media(client, uploader_h, title="语音课 · 先连心再教路")
    assert up.status_code == 200, up.text
    body = up.json()
    pipeline = client.get(
        f"/api/v1/admin/knowledge/versions/{body['version_id']}/pipeline", headers=uploader_h
    ).json()
    assert pipeline["stage"] == "ingested_ov"  # inline ingest 已在本请求内完成
    assert pipeline["ov_resource_uri"].startswith("local://kb/")
    assert pipeline["ov_mode"] == "local"
    assert "## 完整语音转写全文" in pipeline["preview_markdown"]


# ---------------------------------------------------------------------------
# Spec 16 M-B1 #3：test-search 白名单标记 —— 18 本预置育儿书不再误标红
# ---------------------------------------------------------------------------

def test_admin_test_search_marks_preset_parenting_books_whitelisted(client, monkeypatch):
    """预置核心育儿书（viking://resources/parenting-books/）+ 白名单内 URI 均标 True。

    18 本核心书直接入库自建 :1933，不经 publish 白名单；旧的
    ``uri in whitelist`` 判定把它们整批误标「不在白名单」。白名单外的
    普通上传资源仍须如实标 False。
    """
    _, ops_h = login_and_consent(client, phone="+8613800000950", role="ops")
    # 固定一条已发布白名单 URI：whitelist 非空时未发布资源必须如实标 False。
    monkeypatch.setattr(
        knowledge_service,
        "published_uris",
        lambda: ["viking://resources/uploads/published-doc.md"],
    )
    fake_hits = {
        "result": {
            "resources": [
                {
                    "uri": "viking://resources/parenting-books/正面管教/chapter-03.md",
                    "abstract": "孩子发脾气时，先接住情绪再讲道理，比当场压制更有效。",
                    "score": 0.92,
                },
                {
                    "uri": "viking://resources/uploads/published-doc.md",
                    "abstract": "这份文档已通过审核并进入发布白名单，可被检索。",
                    "score": 0.61,
                },
                {
                    "uri": "viking://resources/uploads/not-published-doc.md",
                    "abstract": "这是一份尚未进入发布白名单的草稿文档片段。",
                    "score": 0.41,
                },
            ]
        }
    }

    def fake_ov_search(url, **kwargs):
        class _Resp:
            status_code = 200

            def json(self):
                return fake_hits

        assert url.endswith("/api/v1/search/search")
        return _Resp()

    import httpx  # router 内为局部导入，直接 patch 模块属性

    monkeypatch.setattr(httpx, "post", fake_ov_search)

    res = client.post(
        "/api/v1/admin/knowledge/test-search", json={"query": "孩子发脾气", "limit": 5}, headers=ops_h
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["backend"] == "openviking_selfhosted"
    flags = {h["uri"]: h["in_whitelist"] for h in body["hits"]}
    assert flags["viking://resources/parenting-books/正面管教/chapter-03.md"] is True
    assert flags["viking://resources/uploads/published-doc.md"] is True
    assert flags["viking://resources/uploads/not-published-doc.md"] is False


# ---------------------------------------------------------------------------
# Bug 2 修复验收：审批 rejected/unpublished 后 OpenViking 无孤儿资源（WebDAV 直删）
# ---------------------------------------------------------------------------

def _tick_until_delete(client, headers) -> dict:
    """Tick past any queued ingest placeholder until the ov_delete job runs."""
    for _ in range(5):
        res = client.post("/api/v1/admin/knowledge/jobs/tick", headers=headers)
        assert res.status_code == 200
        job = res.json()["job"]
        if job is None:
            break
        if job["job_type"] == "knowledge_ov_delete":
            return job
    raise AssertionError("ov_delete job never ran")


def test_review_reject_and_unpublish_leave_no_orphan_on_openviking(client, monkeypatch, tmp_path, fake_ov_seen):
    """rejected / unpublished 的远程删除走 WebDAV 204，fake :1933 上不留孤儿。"""
    _isolate_storage(monkeypatch, tmp_path)
    _strip_media_credentials(monkeypatch)
    _, uploader_h = login_and_consent(client, phone="+8613800000954", role="uploader")
    _, reviewer_h = login_and_consent(client, phone="+8613800000955", role="reviewer")

    def _upload_and_approve(title: str) -> dict:
        up = _upload_media(client, uploader_h, title=title)
        assert up.status_code == 200, up.text
        body = up.json()
        rev = client.post(
            f"/api/v1/admin/knowledge/versions/{body['version_id']}/review",
            json={"decision": "approved"},
            headers=reviewer_h,
        )
        assert rev.status_code == 200
        return body

    # rejected：审核否决后远程资源必须被删除，不留孤儿向量。
    rejected = _upload_and_approve("将被否决的音频")
    rev_reject = client.post(
        f"/api/v1/admin/knowledge/versions/{rejected['version_id']}/review",
        json={"decision": "rejected"},
        headers=reviewer_h,
    )
    assert rev_reject.status_code == 200
    assert rev_reject.json()["ov_delete_queued"] is True
    delete_job = _tick_until_delete(client, reviewer_h)
    assert delete_job["status"] == "done"
    assert delete_job["result"]["deleted"] is True
    expected_path = rejected["ov_resource_uri"].replace("viking://resources/", "/webdav/resources/")
    assert expected_path in fake_ov_seen["webdav"]

    # unpublished：已发布版本下架同样走 WebDAV 删除。
    unpublished = _upload_and_approve("将被下架的音频")
    rev_unpub = client.post(
        f"/api/v1/admin/knowledge/versions/{unpublished['version_id']}/review",
        json={"decision": "unpublished"},
        headers=reviewer_h,
    )
    assert rev_unpub.status_code == 200
    delete_job2 = _tick_until_delete(client, reviewer_h)
    assert delete_job2["result"]["deleted"] is True
    expected_path2 = unpublished["ov_resource_uri"].replace("viking://resources/", "/webdav/resources/")
    assert expected_path2 in fake_ov_seen["webdav"]


# ---------------------------------------------------------------------------
# T1.2: voice turn 顶层 transcript / audio_base64 / degraded 契约
# ---------------------------------------------------------------------------

def test_voice_turn_returns_transcript_and_audio_base64(client, monkeypatch):
    from minna.domains.voice import service as voice_service

    for key in ("DASHSCOPE_API_KEY", "MINIMAX_API_KEY", "MINIMAX_GROUP_ID", "BRAIN_INTERNAL_TOKEN"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setattr(voice_service, "asr_credentials_present", lambda: True)

    async def fake_asr(audio_bytes, filename, content_type):
        return "孩子不肯睡觉怎么办？"

    async def fake_brain(user_text, parent_user_id, session_id, language=""):
        return "睡前先固定流程，提前十分钟调暗灯光。"

    async def fake_tts(reply_text, language=None):
        return b"ID3FAKEMP3"

    monkeypatch.setattr(voice_service, "asr_transcribe", fake_asr)
    monkeypatch.setattr(voice_service, "ask_brain", fake_brain)
    monkeypatch.setattr(voice_service, "synthesize_reply", fake_tts)
    _, parent_h = login_and_consent(client, phone="+8613800000099")

    res = client.post(
        "/api/v1/voice/session/turn",
        files={"audio": ("turn.wav", b"wav-bytes", "audio/wav")},
        headers=parent_h,
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["transcript"] == "孩子不肯睡觉怎么办？"
    assert body["reply_text"] == "睡前先固定流程，提前十分钟调暗灯光。"
    assert body["audio_base64"] == base64.b64encode(b"ID3FAKEMP3").decode("ascii")
    assert body["degraded"] is False
    assert body["reply_audio"]["available"] is True
    # L2 纯语音轮次零扣费: 账本没有任何扣减行。
    ledger = client.get("/api/v1/ledger/me", headers=parent_h).json()
    entries = ledger.get("entries", [])
    assert all(e["delta_seconds"] >= 0 for e in entries)
    assert all("deduct" not in str(e.get("event_type", "")) for e in entries)
