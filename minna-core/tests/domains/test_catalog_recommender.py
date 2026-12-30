"""Unit tests for the 3-layer hybrid post-call video recommender."""
from __future__ import annotations

from minna.db.models import ChatMessage, ChatSession, User
from minna.db.session import get_session_factory
from minna.domains.catalog.recommender import (
    is_eligible_video,
    recall_candidates,
    recommend_videos,
)

SAMPLE_CATALOG = [
    {
        "video_id": "gdv_homework_zh",
        "rel_path": "05 School homework and focus/homework_planb.mp4",
        "s3_key": "raw/05 School homework and focus/homework_planb.mp4",
        "poster_s3_key": "raw/_Posters/hw1.jpg",
        "app_category_code": "school_issues",
        "tags": [],
        "language": "zh",
        "duration_seconds": 171,
        "title_zh": "孩子写作业拖拉，怎么用 Plan B 替代催促",
        "title_tw": "孩子寫作業拖拉，如何用 Plan B 替代催促",
        "title_en": "Homework struggles: using Plan B instead of nagging",
        "summary_zh": "针对写作业拖拉、一催就发火的亲子冲突，教家长用 Plan B 合作解决。",
        "summary_en": "Use collaborative Plan B to solve homework procrastination without yelling.",
        "keywords": ["写作业", "拖拉", "Plan B", "发火", "homework"],
        "recommend_scenarios": ["孩子不肯写作业拖拉，家长一催就发火"],
    },
    {
        "video_id": "gdv_adhd_en",
        "rel_path": "04 ADHD autism and assessment/adhd_focus.mp4",
        "s3_key": "raw/04 ADHD autism and assessment/adhd_focus.mp4",
        "poster_s3_key": "raw/_Posters/adhd1.jpg",
        "app_category_code": "adhd_attention",
        "tags": [],
        "language": "en",
        "duration_seconds": 140,
        "title_zh": "ADHD 孩子的专注力与时间管理",
        "title_tw": "ADHD 孩子的專注力與時間管理",
        "title_en": "Supporting ADHD focus and executive function at home",
        "summary_zh": "帮助 ADHD 孩子建立分段专注和视觉提醒。",
        "summary_en": "Practical executive function strategies for children with ADHD.",
        "keywords": ["ADHD", "focus", "attention", "专注力"],
        "recommend_scenarios": ["Child with ADHD struggles to focus on tasks"],
    },
    {
        "video_id": "gdv_silent",
        "rel_path": "_Root_Unsorted/IMG_3489.MOV",
        "app_category_code": "family_relation",
        "tags": ["silent_clip"],
        "language": "zh",
        "duration_seconds": 12,
        "title_zh": "写作业素材",
        "keywords": ["写作业"],
    },
    {
        "video_id": "gdv_dup",
        "rel_path": "_Root_Unsorted/IMG_3494 2.MOV",
        "app_category_code": "school_issues",
        "tags": ["duplicate"],
        "duplicate_of": "gdv_homework_zh",
        "language": "zh",
        "duration_seconds": 171,
        "title_zh": "孩子写作业拖拉",
        "keywords": ["写作业"],
    },
    {
        "video_id": "gdv_brand",
        "rel_path": "13 Founder and brand/founder.mp4",
        "app_category_code": "family_relation",
        "tags": ["founder_brand"],
        "language": "zh",
        "duration_seconds": 95,
        "title_zh": "关于 Dr Minna 品牌故事 写作业",
        "keywords": ["写作业"],
    },
]


def test_layer1_hard_filter_excludes_silent_duplicate_and_brand():
    eligible_ids = [v["video_id"] for v in SAMPLE_CATALOG if is_eligible_video(v)]
    assert eligible_ids == ["gdv_homework_zh", "gdv_adhd_en"]


def test_layer2_hybrid_recall_and_proper_noun_boost():
    cands = recall_candidates("孩子不肯写作业拖拉，我一催就发火", SAMPLE_CATALOG, target_language="zh")
    assert cands[0][1]["video_id"] == "gdv_homework_zh"
    assert cands[0][2] is False

    adhd_cands = recall_candidates("My child with ADHD cannot focus", SAMPLE_CATALOG, target_language="en")
    assert adhd_cands[0][1]["video_id"] == "gdv_adhd_en"
    assert adhd_cands[0][2] is False


def test_cross_language_mandarin_fallback_flag(monkeypatch):
    monkeypatch.setenv("STORAGE_BACKEND", "local")
    res = recommend_videos(
        user_id="u_parent_1",
        school_id="sz_pilot",
        query="孩子写作业拖拉 Plan B",
        locale="en-US",
        voice_language="yue",
        limit=3,
        catalog_override=SAMPLE_CATALOG,
        embeddings_override={},
        use_llm=False,
    )
    assert len(res["items"]) >= 1
    first = res["items"][0]
    assert first["id"] == "gdv_homework_zh"
    assert first["language"] == "zh"
    assert first["language_fallback"] is True
    assert first["play_url"]
    assert first["cover_url"]


def test_fail_closed_off_topic_returns_empty():
    res = recommend_videos(
        user_id="u_parent_1",
        school_id="sz_pilot",
        query="今天股市行情怎么样？黄金价格涨了吗？",
        locale="zh-CN",
        voice_language="zh-CN",
        limit=3,
        catalog_override=SAMPLE_CATALOG,
        embeddings_override={},
        use_llm=False,
    )
    assert res["items"] == []


def test_idor_protection_blocks_other_users_session():
    factory = get_session_factory()
    with factory() as db:
        if db.get(User, "u_rec_owner") is None:
            db.add(User(id="u_rec_owner", school_id="sz_pilot", role="parent"))
            db.flush()
        if db.get(ChatSession, "ses_rec_owner") is None:
            db.add(ChatSession(id="ses_rec_owner", school_id="sz_pilot", user_id="u_rec_owner", mode="avatar_video"))
            db.flush()
            db.add(
                ChatMessage(
                    id="msg_rec_owner_1",
                    school_id="sz_pilot",
                    session_id="ses_rec_owner",
                    user_id="u_rec_owner",
                    role="parent",
                    content="孩子每天写作业拖拉，我一催就发火，怎么用 Plan B？",
                )
            )
        db.commit()

    # Owner gets homework recommendation from their conversation.
    owner_res = recommend_videos(
        user_id="u_rec_owner",
        school_id="sz_pilot",
        session_id="ses_rec_owner",
        locale="zh-CN",
        catalog_override=SAMPLE_CATALOG,
        embeddings_override={},
        use_llm=False,
    )
    assert len(owner_res["items"]) >= 1
    assert owner_res["items"][0]["id"] == "gdv_homework_zh"

    # Different parent passing owner's session_id gets [] (no cross-user leak).
    other_res = recommend_videos(
        user_id="u_rec_attacker",
        school_id="sz_pilot",
        session_id="ses_rec_owner",
        locale="zh-CN",
        catalog_override=SAMPLE_CATALOG,
        embeddings_override={},
        use_llm=False,
    )
    assert other_res["items"] == []
