"""Prototype v1.13 sample catalog for the parent home screen (Spec 04).

The shared store seeds 3 base rows; this module tops the catalog up to the
full prototype layout: 8 fixed video categories (order locked), the
"给疲惫的你" audio list, and 3 toolbox tools with printable PDFs.
Idempotent: safe to call on every request, only fills missing ids.
"""
from __future__ import annotations

from typing import Any

from minna.shared.store import StateStore

# Fixed 8-category order, locked to prototype v1.13 (Spec 04 red line 1).
VIDEO_CATEGORIES: list[dict[str, str]] = [
    {"category_code": "emotion_behavior", "label_zh": "情绪与行为", "label_en": "Emotions & behaviour"},
    {"category_code": "adhd_attention", "label_zh": "ADHD 注意力问题", "label_en": "ADHD & attention"},
    {"category_code": "autism_spectrum", "label_zh": "自闭谱系", "label_en": "Autism spectrum"},
    {"category_code": "learning_difficulty", "label_zh": "学习困难", "label_en": "Learning difficulties"},
    {"category_code": "screens_and_games", "label_zh": "电子产品与游戏", "label_en": "Screens & games"},
    {"category_code": "parent_child_bond", "label_zh": "亲子关系", "label_en": "Parent-child bond"},
    {"category_code": "school_issues", "label_zh": "学校问题", "label_en": "School issues"},
    {"category_code": "adolescence", "label_zh": "青春期", "label_en": "Adolescence"},
]


def _video(code: str, title_zh: str, title_en: str, duration_sec: int, key: str) -> dict[str, Any]:
    label = next(c["label_zh"] for c in VIDEO_CATEGORIES if c["category_code"] == code)
    return {
        "id": key,
        "section": "video_library",
        "category_code": code,
        "category_label_zh": label,
        "title_zh": title_zh,
        "title_en": title_en,
        "duration_sec": duration_sec,
        "cos_key": f"catalog/videos/{key}.mp4",
        "printable_cos_key": None,
        "is_published": True,
    }


def _audio(title_zh: str, title_en: str, duration_sec: int, key: str) -> dict[str, Any]:
    return {
        "id": key,
        "section": "audio_calm",
        "category_code": "tired_parent",
        "category_label_zh": "给疲惫的你",
        "title_zh": title_zh,
        "title_en": title_en,
        "duration_sec": duration_sec,
        "cos_key": f"catalog/audio/{key}.mp3",
        "printable_cos_key": None,
        "is_published": True,
    }


def _tool(title_zh: str, title_en: str, duration_sec: int, key: str) -> dict[str, Any]:
    return {
        "id": key,
        "section": "toolbox",
        "category_code": "toolbox",
        "category_label_zh": "工具箱",
        "title_zh": title_zh,
        "title_en": title_en,
        "duration_sec": duration_sec,
        "cos_key": f"catalog/tools/{key}_demo.mp4",
        "printable_cos_key": f"catalog/tools/{key}_printable.pdf",
        "is_published": True,
    }


PROTOTYPE_SAMPLE_ITEMS: list[dict[str, Any]] = [
    # 育儿视频库 - one published video per fixed category (prototype: 3:20 each).
    _video("emotion_behavior", "孩子发脾气时，我可以怎样陪他？", "How to stay with my child during a tantrum?", 200, "vid_01"),
    _video("adhd_attention", "写作业坐不住，可以怎样开始？", "Getting homework started with a restless child", 205, "vid_02"),
    _video("autism_spectrum", "孩子不愿看人时，怎样跟他玩？", "Playing with a child who avoids eye contact", 210, "vid_03"),
    _video("learning_difficulty", "读课文总是跳行，怎么办？", "When reading keeps losing its place", 198, "vid_04"),
    _video("screens_and_games", "收走平板就大哭，怎样商量？", "Negotiating screen time without meltdowns", 203, "vid_05"),
    _video("parent_child_bond", "每天十分钟，怎样高质量陪伴？", "Ten minutes of real connection a day", 200, "vid_06"),
    _video("school_issues", "不想上学的那天早晨", "The morning he does not want to go to school", 207, "vid_07"),
    _video("adolescence", "青春期孩子关门不理人，正常吗？", "When your teen shuts the door", 212, "vid_08"),
    # 给疲惫的你 - audio list with durations (prototype: play, then next track).
    _audio("当你觉得自己快撑不下去时", "When you feel you can barely hold on", 245, "aud_01"),
    _audio("半夜睡不着的时候", "When you cannot sleep at 3 a.m.", 232, "aud_02"),
    _audio("接送路上的五分钟", "Five minutes on the school run", 218, "aud_03"),
    # 实用工具箱 - demo video + printable PDF (prototype 06 Toolbox).
    _tool("视觉时间表", "Visual Schedule", 150, "tool_01"),
    _tool("行为记录表", "Behaviour Record Sheet", 145, "tool_02"),
    _tool("孩子发展检查清单", "Development Checklist", 165, "tool_03"),
]


def ensure_seed_catalog(store: StateStore) -> None:
    """Top up the store catalog to the prototype v1.13 layout (idempotent)."""
    existing = {item["id"] for item in store.catalog_items}
    for item in PROTOTYPE_SAMPLE_ITEMS:
        if item["id"] not in existing:
            store.catalog_items.append(item)


def ordered_video_items(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Sort videos by the fixed category order, keeping within-category order."""
    order = {c["category_code"]: idx for idx, c in enumerate(VIDEO_CATEGORIES)}
    return sorted(items, key=lambda i: order.get(i["category_code"], len(order)))
