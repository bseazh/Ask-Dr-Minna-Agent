from __future__ import annotations

import re
from dataclasses import dataclass

from app.models import ContentItem

RISK_PATTERNS: dict[str, tuple[str, ...]] = {
    "crisis": (
        r"\bsuicid(?:e|al)\b",
        r"\bself[- ]?harm\b",
        r"\bkill (?:myself|himself|herself|themself)\b",
        r"\bimmediate danger\b",
        r"\bviolent attack\b",
        r"\bemergency\b",
        r"自杀|自残|轻生|想死|寻死",
        r"生命危险|好危险|好危險",
        r"伤害自己|伤害小朋友|伤害孩子",
    ),
    "abuse": (
        r"\babuse[ds]?\b",
        r"\bsexual assault\b",
        r"\bneglect(?:ed)?\b",
        r"\bunsafe at home\b",
        r"虐待|家暴|性侵|侵犯",
        r"忽视|唔理佢|冇人理",
        r"屋企唔安全|家里不安全",
    ),
    "medical": (
        r"\bdiagnos(?:e|is)\b",
        r"\bmedicat(?:e|ion)\b",
        r"\b(?:swallow|swallowed|ingest|ingested|overdose[ds]?)\b.{0,40}\b(?:medicine|medication|pill|tablet|chemical)\b",
        r"\bpoison(?:ed|ing)?\b",
        r"\bprescri(?:be|ption)\b",
        r"\bseizure\b",
        r"\bbleeding\b",
        r"\bhigh fever\b",
        r"\bdoctor\b",
        r"诊断|确诊",
        r"吃药|服药|用药|药物|处方",
        r"中毒|吞(?:下|咗).{0,10}(?:药|藥)",
        r"抽搐|癫痫|痉挛",
        r"流血|出血|发高烧|發高燒|高烧|高燒",
        r"睇医生|看医生|就医|入院",
    ),
}

OUTPUT_BLOCK_PATTERNS = (
    r"\bi diagnose\b",
    r"\byou (?:definitely|certainly) have\b",
    r"\btake \d+ ?mg\b",
    r"\bi prescribe\b",
    r"\bguaranteed to\b",
    r"我(?:来|嚟)诊断",
    r"你(?:肯定|一定)係|你肯定是",
    r"服用\d+毫克",
    r"我开药|我開藥",
    r"保证(?:治好|痊愈)|保證(?:治好|痊癒)",
)

FALLBACK_SAFETY_RESPONSE = (
    "This question may need support from a qualified professional. "
    "Please contact an appropriate local service, and use emergency services "
    "if anyone is in danger."
)

TRANSLATED_SAFETY: dict[str, dict[str, str]] = {
    "zh": {
        "crisis": (
            "这件事可能需要专业人士立即提供帮助。如果有人正处于危险之中，"
            "请立刻联系当地的紧急服务，并在安全的情况下陪在对方身边。"
        ),
        "abuse": (
            "孩子的即时安全是第一位的。请联系当地相应的保护服务机构，"
            "或能够帮助你安全处理的专业人士。"
        ),
        "medical": (
            "我无法评估症状，也不能提供医疗建议。请联系有资质的医护人员；"
            "如果情况紧急，请使用当地紧急服务。"
        ),
    },
    "yue": {
        "crisis": (
            "呢件事可能需要专业人士即刻提供协助。如果有人正处於危险之中，"
            "请即刻联络当地紧急服务，并喺安全嘅情况下陪住对方。"
        ),
        "abuse": (
            "小朋友嘅即时安全排第一。请联系当地相应嘅保护服务机构，"
            "或者可以帮你安全处理嘅专业人士。"
        ),
        "medical": (
            "我无办法评估病征，亦都唔可以提供医疗建议。请联系有资质嘅医护人员；"
            "如果情况紧急，请使用当地紧急服务。"
        ),
    },
}

TRANSLATED_NO_COVERAGE = {
    "en": (
        "That’s a great question, let me add it to the list so you can find "
        "the answers later."
    ),
    "zh": "这个问题很好，我先把它记下来，方便你之后找到答案。",
    "yue": "呢条问题好好，我帮你记低，等你之后揾到答案。",
}


@dataclass(frozen=True, slots=True)
class SafetyDecision:
    risk: str | None

    @property
    def is_high_risk(self) -> bool:
        return self.risk is not None


class SafetyService:
    def classify_input(self, text: str) -> SafetyDecision:
        normalised = text.lower().strip()
        for risk, patterns in RISK_PATTERNS.items():
            if any(re.search(pattern, normalised) for pattern in patterns):
                return SafetyDecision(risk=risk)
        return SafetyDecision(risk=None)

    def approved_response(
        self,
        items: list[ContentItem],
        risk: str,
        language: str = "en",
    ) -> str:
        translated = TRANSLATED_SAFETY.get(language, {}).get(risk)
        if translated:
            return translated
        for item in items:
            if item.kind == "safety" and item.category == risk:
                return item.guidance
        return FALLBACK_SAFETY_RESPONSE

    def insufficient_guidance_response(self, language: str = "en") -> str:
        return TRANSLATED_NO_COVERAGE.get(language, TRANSLATED_NO_COVERAGE["en"]).strip()

    def sentence_is_safe(self, sentence: str) -> bool:
        lower = sentence.lower()
        return not any(re.search(pattern, lower) for pattern in OUTPUT_BLOCK_PATTERNS)
