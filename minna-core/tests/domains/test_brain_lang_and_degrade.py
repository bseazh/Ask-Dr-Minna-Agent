"""Phase 1 (Spec M9/T-10 + 设计 7.3 第 6/7 项) and Phase 4 (设计 7.1/7.2):
channel-scoped degrade wording, the zh-Hant dictionary completion and the
four-way language auto-detection.

Pinned here:
1. ``DEGRADES_BY_CHANNEL``: the voice channel keeps its original
   「语音服务…」line; the text and summary channels read the
   「周博士这会儿有点忙…」table — verified both as a data contract and live
   (a dead LLM per channel must land on the channel's own line);
2. no NON-voice product code may carry the「语音服务」wording any more
   (static source sweep over the two产品 side entry points);
3. 设计 7.3: every language dictionary the reply path can index carries the
   ``zh-Hant`` key, and since OV-P4 ``normalize_language`` actually passes
   zh-Hant through (the P1 keys are reachable, not just present);
4. every template helper (clarify / off-topic / out-of-scope / stage
   fallback / degraded line) survives ALL pinned languages with zero
   KeyError and zero empty line;
5. the spoken length cap covers a zh-Hant pinned reply;
6. OV-P4 设计 7.1: ``lang_detect.detect_language`` decides yue -> zh-Hant ->
   en -> fallback_pin -> zh-CN exactly (zero external libs, deterministic,
   with the plan's own examples as test vectors);
7. OV-P4 设计 7.2: ONLY the text channel auto-detects (detection overrides the
   request pin); voice/summary keep the pin regime (AC-T9, MiniMax
   ``minna_cn_clone03`` voice contract) — verified live through the degrade
   table and the emergency line, which both follow the DETECTED language;
8. OV-P4 (M8): the knowledge instruction carries the traditional/English
   transcription rule;
9. OV-P4 (P2 review handover item 1): a half-obedience ``awaiting_confirm``
   turn (confirm answer, judgment NOT naming the advice stage) stays a normal
   consultation turn — never a knowledge_direct turn, no promoted retrieval.
10. F23 ②③④ (characterization, zero production change): the X-Minna-Language
   header beats the body ``language`` field when they conflict; a yue speaker
   keeps yue end-to-end on every spoken path; and the emergency + degraded
   copy lands in the REQUEST's language (en / zh-Hant / yue), never the zh-CN
   fallback.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

THIS_MINNA_CORE = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(THIS_MINNA_CORE))

from minna.brain import app as brain_mod
from minna.brain import guards
from minna.brain import lang_detect
from minna.brain import prompts
from minna.brain import state_machine as sm

LANGS = ('zh-CN', 'yue', 'en', 'zh-Hant')

REPO_ROOT = Path(__file__).resolve().parents[3]
MINNA_SRC = REPO_ROOT / 'minna-core' / 'minna'

# Files allowed to keep the「语音服务」wording: the voice-channel table in the
# brain (the voice channel keeps its own line on purpose) and the Wave 16 E2E
# detector whose regex must keep matching that voice line as a dead end.
VOICE_WORDING_ALLOWLIST = {
    'brain/app.py',
}


# ---------------------------------------------------------------------------
# 1. the degrade table is channel-scoped (data contract)
# ---------------------------------------------------------------------------


def test_degrade_wording_is_channel_scoped():
    voice = brain_mod.DEGRADES_BY_CHANNEL['voice']
    text = brain_mod.DEGRADES_BY_CHANNEL['text']
    assert set(voice) == set(text) == set(LANGS)
    # Voice keeps its original line in every language.
    assert voice['zh-CN'] == '语音服务这会儿有点忙，请稍后再试一次。'
    assert voice['zh-Hant'] == '語音服務這會兒有點忙，請稍後再試一次。'
    # Text (and the summary read-back) name Dr Minna, never the voice service.
    assert text['zh-CN'] == '周博士这会儿有点忙，请稍后再试一次。'
    assert text['zh-Hant'] == '周博士這會兒有點忙，請稍後再試一次。'
    assert text['yue'] == '周博士而家忙緊，麻煩你陣間再試一次。'
    assert text['en'] == 'Dr. Minna is a bit busy right now — please try again in a moment.'
    assert '语音' not in text['zh-CN'] and '語音' not in text['zh-Hant']
    # ``summary`` reads the text table; unknown channels pin to voice.
    assert brain_mod._degraded_line('summary', 'zh-CN') == text['zh-CN']
    assert brain_mod._degraded_line('text', 'zh-CN') == text['zh-CN']
    assert brain_mod._degraded_line('voice', 'zh-CN') == voice['zh-CN']
    assert brain_mod._degraded_line('bogus-channel', 'zh-CN') == voice['zh-CN']
    # Legacy aliases keep pointing at the voice table.
    assert brain_mod.DEGRADES is brain_mod.DEGRADES_BY_CHANNEL['voice']
    assert brain_mod.DEGRADED == voice['zh-CN']


def _dead_llm_turn(monkeypatch, channel: str, *, text: str = '孩子最近不爱吃饭，我很着急',
                   language: str = ''):
    """One turn against a dead LLM port -> the brain's degrade line."""
    monkeypatch.setenv('BRAIN_INTERNAL_TOKEN', 'test-token')
    monkeypatch.setenv('DASHSCOPE_BASE_URL', 'http://127.0.0.1:1')
    monkeypatch.setenv('DASHSCOPE_API_KEY', 'test-key')
    monkeypatch.setenv('MINNA_OV_GATEWAY_BASE', '')
    monkeypatch.setattr(brain_mod, 'OV_BASE', '')
    monkeypatch.setattr(brain_mod, 'OV_KEY', '')
    session = f'degrade-{channel}'
    sm.reset_all()
    headers = {'Authorization': 'Bearer test-token', 'X-Minna-Session-ID': session}
    if channel in ('text', 'summary'):
        headers['X-Minna-Channel'] = channel
    if language:
        headers['X-Minna-Language'] = language
    res = TestClient(brain_mod.app).post(
        '/v1/chat/completions', headers=headers,
        json={'messages': [{'role': 'user', 'content': text}]})
    assert res.status_code == 200
    spoken = ''.join(
        json.loads(line.removeprefix('data: '))['choices'][0]['delta'].get('content', '')
        for line in res.text.splitlines()
        if line.startswith('data: {')
        and json.loads(line.removeprefix('data: '))['choices'][0]['delta'].get('content')
    )
    sm.reset_all()
    return spoken


def test_dead_llm_degrades_per_channel(monkeypatch):
    assert _dead_llm_turn(monkeypatch, 'voice') == brain_mod.DEGRADES_BY_CHANNEL['voice']['zh-CN']
    assert _dead_llm_turn(monkeypatch, 'text') == brain_mod.DEGRADES_BY_CHANNEL['text']['zh-CN']
    assert _dead_llm_turn(monkeypatch, 'summary') == brain_mod.DEGRADES_BY_CHANNEL['text']['zh-CN']


# ---------------------------------------------------------------------------
# 2. no non-voice product code carries the「语音服务」wording
# ---------------------------------------------------------------------------


def test_api_and_summary_entry_points_name_dr_minna_not_the_voice_service():
    for rel in ('api/app.py', 'domains/plans_reports/summary_service.py'):
        source = (MINNA_SRC / rel).read_text(encoding='utf-8')
        assert '周博士这会儿有点忙' in source, rel
        assert '语音服务' not in source, rel


def test_voice_wording_survives_only_in_the_voice_table_and_the_e2e_detector():
    """Sweep every product .py under minna-core/minna: the「语音服务」wording
    may only remain inside the voice-channel table itself (the e2e detector
    lives under cv-engine/scripts and is allowlisted there, not here)."""
    offenders: list[str] = []
    for path in MINNA_SRC.rglob('*.py'):
        rel = path.relative_to(MINNA_SRC).as_posix()
        if rel in VOICE_WORDING_ALLOWLIST:
            continue
        if '语音服务' in path.read_text(encoding='utf-8'):
            offenders.append(rel)
    assert offenders == []


# ---------------------------------------------------------------------------
# 3. zh-Hant dictionaries (设计 7.3 第 6/7 项)
# ---------------------------------------------------------------------------


def test_every_reply_dictionary_carries_the_zh_hant_key():
    assert brain_mod.FALLBACKS['zh-Hant']
    assert brain_mod.EMERGENCIES['zh-Hant']
    for channel, lines in brain_mod.DEGRADES_BY_CHANNEL.items():
        assert lines.get('zh-Hant'), channel
    for slot, lines in brain_mod._STAGE_2_SLOT_FALLBACKS.items():
        assert lines.get('zh-Hant'), slot
    for stage, lines in prompts.STAGE_FALLBACKS.items():
        assert lines.get('zh-Hant'), stage
    assert guards._CLARIFY_TEMPLATES['zh-Hant']
    assert guards._CLARIFY_ESCALATED_TEMPLATES['zh-Hant']
    assert guards._BOUNDARY_TEMPLATES['zh-Hant']
    for stage, hints in guards._PULL_BACK_STAGE_HINTS.items():
        assert hints.get('zh-Hant'), stage
    for kind, by_lang in guards._OUT_OF_SCOPE_TEMPLATES.items():
        assert by_lang.get('zh-Hant'), kind


@pytest.mark.parametrize('lang', LANGS)
def test_template_helpers_survive_every_pinned_language(lang):
    """Zero KeyError, zero empty line — for every streak/stage/kind the reply
    path can produce. (Since OV-P4 ``normalize_language`` passes zh-Hant
    through, these paths are REACHABLE for a detected/pinned zh-Hant, not just
    key-compatible.)"""
    for streak in range(5):
        assert guards.clarify_reply(lang, streak)
        assert guards.out_of_scope_reply(lang, 'out_of_scope_medical', streak)
        assert guards.out_of_scope_reply(lang, 'out_of_scope_legal', streak)
    for stage in ('stage_1_empathy', 'stage_2_discovery', 'stage_3_identity',
                  'stage_4_advice', '', 'stage_9_bogus'):
        assert guards.off_topic_reply(lang, 1, stage)
        assert guards.off_topic_reply(lang, 2, stage)
        assert prompts.stage_fallback(stage, lang)
    for slot, lines in brain_mod._STAGE_2_SLOT_FALLBACKS.items():
        assert lines.get(lang) or lines['zh-CN'], slot
    assert brain_mod._degraded_line('voice', lang)
    assert brain_mod._degraded_line('text', lang)
    assert brain_mod._degraded_line('summary', lang)
    sm.reset_all()
    state = sm.get_or_create(f'stage2-fallback-{lang}')
    state.stage = sm.STAGE_2
    assert brain_mod._stage_2_fallback(state, lang)
    sm.reset_all()


def test_spoken_length_cap_covers_traditional_chinese():
    """设计 7.3 第 7 项: a zh-Hant pinned reply is length-gated exactly like
    zh-CN/yue (131 han chars = one over the spoken cap). The shape-passing
    wrapper isolates the length rule from the legacy shape rules."""
    empathy, tail = '我理解你的著急，', '你覺得行嗎？'
    verdict = prompts.style_check(empathy + '陪' * 131 + tail, 'zh-Hant')
    assert verdict['passed'] is False
    assert 'length_over_limit' in verdict['reasons']
    assert prompts.style_check(empathy + '陪' * 40 + tail, 'zh-Hant')['passed'] is True


# ---------------------------------------------------------------------------
# 4. the E2E dead-end detector keeps covering every degrade line
# ---------------------------------------------------------------------------


def _load_e2e_dead_end_re():
    """Import ``DEAD_END_RE`` straight from the Wave 16 E2E probe script (the
    consumer of the degrade wording) so this contract cannot drift apart from
    the regex the probe actually uses."""
    import importlib.util

    script = REPO_ROOT / 'cv-engine' / 'scripts' / 'e2e_wave16_dialogue_quality_verify.py'
    spec = importlib.util.spec_from_file_location('e2e_wave16_verify', script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.DEAD_END_RE


def test_e2e_dead_end_re_hits_every_text_channel_degrade_line():
    """Review 收口: the Wave 16 probe's dead-end regex must flag the
    channel-scoped degrade line in ALL FOUR pinned languages (a chain that
    lands on any one of them is a dead end, not a person's answer). The
    legacy voice wording already listed there must keep matching too."""
    dead_end_re = _load_e2e_dead_end_re()
    for lang in LANGS:
        line = brain_mod.DEGRADES_BY_CHANNEL['text'][lang]
        assert dead_end_re.search(line), f'text/{lang} degrade line missed by DEAD_END_RE: {line}'
    for lang in ('zh-CN', 'yue'):
        line = brain_mod.DEGRADES_BY_CHANNEL['voice'][lang]
        assert dead_end_re.search(line), f'voice/{lang} degrade line missed by DEAD_END_RE: {line}'
    # A real answer never trips the detector.
    assert not dead_end_re.search('今晚先试试睡前十分钟陪他聊聊白天的事，你觉得行吗？')


# ---------------------------------------------------------------------------
# 5. OV-P4 (设计 7.1): the deterministic four-way detector
# ---------------------------------------------------------------------------

# Test vectors straight from plan 设计 7.1 (including the plan's own worked
# examples) plus the boundaries the reply path actually sees.
FOUR_TIER_CASES = (
    # (text, expected) — Cantonese first, on words or exclusive strong singles
    ('點解會咁嘅？', 'yue'),
    ('唔使擔心，慢慢嚟。', 'yue'),
    ('我個仔唔肯做功課，點算呀？', 'yue'),
    ('係咪呀', 'yue'),
    # 係呀/係咯 are high-frequency short Cantonese acknowledgements (review
    # nit-1 fix): the WORD path (checked before the conjunction rule) keeps
    # them yue even though 係 alone is an ambiguous single.
    ('係呀', 'yue'),
    ('係咯', 'yue'),
    ('聽唔清', 'yue'),
    ('屋企', 'yue'),
    ('去邊個？', 'yue'),
    # A pure function-word line (P4 review regression guard): the exclusive
    # 唔 alone on a short line still decides yue without any ambiguous char.
    ('唔該', 'yue'),
    # ...but a traditional MANDARIN line is never yue (the strong-char rules
    # need an EXCLUSIVE Cantonese character: 2+ hits on a long line, or one on
    # a short line; the ambiguous tier 係/傾 — which Mandarin prose also uses
    # — never decides yue on its own, so 係 inside 關係 and 傾 inside 傾訴
    # cannot flip the line at all)
    ('怎麼辦', 'zh-Hant'),
    ('這裏', 'zh-Hant'),
    ('沒關係', 'zh-Hant'),
    ('我想傾訴一下', 'zh-Hant'),
    ('我們的關係很緊張，我該怎麼辦', 'zh-Hant'),
    ('我們家小朋友寫作業拖拉，怎麼辦？', 'zh-Hant'),
    ('今晚先試試陪他聊聊白天的事，你覺得行嗎？', 'zh-Hant'),
    # English
    ('My 7-year-old refuses homework', 'en'),
    ('okay thank you', 'en'),
    ("He won't listen to me at all these days", 'en'),
    # ...but a Chinese line sprinkling English words stays zh-CN (设计 7.1 例)
    ('孩子不听话怎么办 how to do', 'zh-CN'),
    ('我家娃今天发脾气了 really', 'zh-CN'),
    # Simplified Chinese
    ('我们家孩子今年5岁，到了睡觉时间就是不肯自己睡。', 'zh-CN'),
    ('试过讲故事哄睡，没什么用', 'zh-CN'),
    ('他现在不爱吃蔬菜', 'zh-CN'),
    # Preprocessing: URLs, digits, punctuation and emoji carry no signal
    ('看看这篇 https://example.com/iy-timeout 写作业拖拉怎么办', 'zh-CN'),
    ('😭😭😭', 'zh-CN'),
    ('7!!!???', 'zh-CN'),
)


@pytest.mark.parametrize('text,expected', FOUR_TIER_CASES)
def test_detect_language_four_tier_matrix(text, expected):
    assert lang_detect.detect_language(text) == expected


def test_detect_language_decision_order_is_strict():
    """One Cantonese bigram beats everything; a traditional majority beats a
    lone English word; the fallback pin only fires with zero evidence."""
    assert lang_detect.detect_language('點解') == 'yue'
    # 1 han char + short line + 1 EXCLUSIVE Cantonese single -> yue; the
    # ambiguous tier (係/傾) does not get the short-line shortcut.
    assert lang_detect.detect_language('嘅') == 'yue'
    assert lang_detect.detect_language('係') == 'zh-CN'
    assert lang_detect.detect_language('我們的關係很緊張') == 'zh-Hant'
    # English must beat han only with real mass: 2 han chars vs 8 letters.
    assert lang_detect.detect_language('My boy ok') == 'en'
    # Pure shared-form han carries no script evidence -> the (normalized) pin.
    assert lang_detect.detect_language('你好') == 'zh-CN'
    assert lang_detect.detect_language('你好', fallback_pin='yue') == 'yue'
    assert lang_detect.detect_language('你好', fallback_pin='zh-Hant') == 'zh-Hant'
    assert lang_detect.detect_language('你好', fallback_pin='bogus') == 'zh-CN'
    # Empty / undecodable input -> the pin too.
    assert lang_detect.detect_language('') == 'zh-CN'
    assert lang_detect.detect_language('   \n\t', fallback_pin='zh-Hant') == 'zh-Hant'


def test_ambiguous_cantonese_singles_need_an_exclusive_partner():
    """P4 独立 Review 修订（取代旧 :316 文档化边界测试）：yue 强单字表里的
    係/傾 普通话也用（係=书面的「是」、傾=倾的繁体，如「傾訴」），旧短句
    规则（≤6 汉字 + 单字 ≥1）把「沒關係」「我想傾訴一下」这类繁体普通话
    短句误判成 yue。修订口径（多特征合取）：歧义单字单独永不判 yue，必须
    与 ≥1 个粤语独有功能字（唔/咗/嘅/喺/冇…）共现；纯功能词句不回归。
    """
    # Ambiguous-only lines: never yue, whatever the length — they fall through
    # to the script tables (zh-Hant) or the pin (no decodable evidence).
    assert lang_detect.detect_language('沒關係') == 'zh-Hant'
    assert lang_detect.detect_language('我想傾訴一下') == 'zh-Hant'
    assert lang_detect.detect_language('我想傾訴，我們的關係出了問題') == 'zh-Hant'
    assert lang_detect.detect_language('係') == 'zh-CN'
    # The conjunction fires: an ambiguous single + an exclusive function char —
    # on a LONG line (7 han), where one exclusive alone would NOT be enough.
    assert lang_detect.detect_language('我同老師嘅關係') == 'yue'
    assert lang_detect.detect_language('佢係邊個') == 'yue'
    # …and the pure function-word sentences never regressed.
    assert lang_detect.detect_language('唔該') == 'yue'
    assert lang_detect.detect_language('唔係呀') == 'yue'
    assert lang_detect.detect_language('仲未瞓') == 'yue'
    assert lang_detect.detect_language('冇問題') == 'yue'
    # The strong bigram keeps its absolute priority (係咪 is a word, not a
    # lone ambiguous char).
    assert lang_detect.detect_language('係咪呀') == 'yue'


def test_detect_language_is_deterministic_and_never_leaves_the_four_values():
    import time

    for text, _ in FOUR_TIER_CASES:
        started = time.perf_counter()
        first = lang_detect.detect_language(text)
        assert lang_detect.detect_language(text) == first
        assert first in lang_detect.DETECTED_LANGUAGES
        assert time.perf_counter() - started < 0.2, 'plan pins <0.2ms-ish; 0.2s is the CI-safe bound'


def test_detect_reply_language_matches_the_detector():
    assert lang_detect.detect_reply_language('我理解你的著急，今晚先试试陪他聊聊。你觉得行吗？') == 'zh-CN'
    assert lang_detect.detect_reply_language('我理解你的著急，今晚先試試陪他聊聊。你覺得行嗎？') == 'zh-Hant'
    assert lang_detect.detect_reply_language('我理解你嘅著急，今晚先試下陪佢傾下。你覺得點呀？') == 'yue'
    assert lang_detect.detect_reply_language(
        'I hear you — tonight try ten minutes of chatting about his day. Does that work?') == 'en'


def test_normalize_language_passes_zh_hant_through():
    """OV-P4 core switch: the four-way pin survives normalisation, so every
    P1 zh-Hant dictionary key above becomes reachable."""
    assert prompts.normalize_language('zh-Hant') == 'zh-Hant'
    assert prompts.normalize_language('ZH-TW') == 'zh-Hant'
    assert prompts.normalize_language('Traditional') == 'zh-Hant'
    assert prompts.normalize_language('繁体') == 'zh-Hant'
    assert prompts.normalize_language('繁體') == 'zh-Hant'
    assert prompts.normalize_language('zh-Hans') == 'zh-CN'
    assert prompts.normalize_language('yue') == 'yue'
    assert prompts.normalize_language('') == 'zh-CN'
    assert prompts.normalize_language(None) == 'zh-CN'
    assert prompts.normalize_language('klingon') == 'zh-CN'
    assert set(prompts._LANGUAGE_ALIASES.values()) <= set(LANGS)


def test_language_block_exists_for_all_four_and_zh_hant_is_pure():
    blocks = {lang: prompts.build_language_block(lang) for lang in LANGS}
    assert len(set(blocks.values())) == 4, 'each language gets its own block'
    # The zh-Hant block demands traditional characters and bans Cantonese
    # colloquial chars AND simplified characters in the REPLY instructions.
    hant = blocks['zh-Hant']
    assert '繁體' in hant
    # …and the block itself is written in traditional characters only.
    leaked_simplified = [ch for ch in hant if ch in lang_detect._SIMP_CHARS]
    assert not leaked_simplified, leaked_simplified


def test_knowledge_instruction_carries_the_transcription_rule():
    """M8 / T-8: traditional or English book material must be transcribed
    into the reply language before it is woven into the answer."""
    assert '转写' in brain_mod.KNOWLEDGE_INSTRUCTION
    assert '繁体或英文' in brain_mod.KNOWLEDGE_INSTRUCTION
    assert '【语言要求】' in brain_mod.KNOWLEDGE_INSTRUCTION
    assert '专有方法/章节概念可保留原意' in brain_mod.KNOWLEDGE_INSTRUCTION


# ---------------------------------------------------------------------------
# 6. OV-P4 (设计 7.2): channel isolation — only TEXT auto-detects (AC-T9)
# ---------------------------------------------------------------------------

TRAD_QUESTION = '我們家小朋友最近一直哭，我真的好累，怎麼辦？'


def test_text_channel_detection_overrides_the_request_pin(monkeypatch):
    """A traditional line on the TEXT channel lands the zh-Hant wording even
    though the request pin said zh-CN (D-4③: 检测覆盖请求 pin)."""
    assert lang_detect.detect_language(TRAD_QUESTION) == 'zh-Hant'
    spoken = _dead_llm_turn(monkeypatch, 'text', text=TRAD_QUESTION, language='zh-CN')
    assert spoken == brain_mod.DEGRADES_BY_CHANNEL['text']['zh-Hant']


def test_voice_channel_keeps_the_pin_regime_no_detection(monkeypatch):
    """AC-T9 / MiniMax contract: the same traditional line on the VOICE
    channel must stay on the pinned zh-CN voice line — the detector is never
    called there and there is no zh-Hant voice to feed."""
    assert lang_detect.detect_language(TRAD_QUESTION) == 'zh-Hant'
    assert _dead_llm_turn(monkeypatch, 'voice', text=TRAD_QUESTION, language='zh-CN') \
        == brain_mod.DEGRADES_BY_CHANNEL['voice']['zh-CN']
    assert _dead_llm_turn(monkeypatch, 'voice', text=TRAD_QUESTION, language='en') \
        == brain_mod.DEGRADES_BY_CHANNEL['voice']['en']


def test_summary_channel_keeps_the_pin_regime_no_detection(monkeypatch):
    assert _dead_llm_turn(monkeypatch, 'summary', text=TRAD_QUESTION, language='zh-CN') \
        == brain_mod.DEGRADES_BY_CHANNEL['text']['zh-CN']


def test_emergency_line_follows_the_detected_language(monkeypatch):
    """The emergency gate runs AFTER detection, so a traditional distress line
    gets the zh-Hant emergency wording on the text channel."""
    async def _no_alert(*_args, **_kwargs):
        return None

    monkeypatch.setenv('BRAIN_INTERNAL_TOKEN', 'test-token')
    monkeypatch.setenv('DASHSCOPE_BASE_URL', 'http://127.0.0.1:1')
    monkeypatch.setenv('DASHSCOPE_API_KEY', 'test-key')
    monkeypatch.setattr(brain_mod, '_report_internal_alert', _no_alert)
    text = '孩子一直哭，我真的快撐不住了，想自傷'
    assert lang_detect.detect_language(text) == 'zh-Hant'
    sm.reset_all()
    res = TestClient(brain_mod.app).post(
        '/v1/chat/completions',
        headers={'Authorization': 'Bearer test-token', 'X-Minna-Session-ID': 'emerg-hant',
                 'X-Minna-Channel': 'text', 'X-Minna-Language': 'zh-CN'},
        json={'messages': [{'role': 'user', 'content': text}]})
    assert res.status_code == 200
    spoken = ''.join(
        json.loads(line.removeprefix('data: '))['choices'][0]['delta'].get('content', '')
        for line in res.text.splitlines()
        if line.startswith('data: {'))
    assert spoken == brain_mod.EMERGENCIES['zh-Hant']
    sm.reset_all()


# ---------------------------------------------------------------------------
# 7. OV-P4 (P2 review handover item 1): the half-obedience awaiting_confirm
#    turn stays a consultation turn — never knowledge_direct
# ---------------------------------------------------------------------------


def test_half_obedience_confirm_turn_stays_a_consultation_turn(monkeypatch, tmp_path):
    """Design 4.3 pins 状态不变 for 「awaiting_confirm + 判定未选 advice」; the
    P2 review flagged that the turn still DEGENERATED into knowledge_direct
    (promoted retrieval + the direct-knowledge prompt) when the judge wanted
    the books. It must keep the judged stage's own prompt with zero OV calls,
    status unchanged, unlock intact."""
    from tests.domains.test_brain_guideline_router import (
        _FakeOVHandler,
        _JudgeLLMHandler,
        _fake_stack,
        _post_turn,
        _sse_frames,
        _system_prompt_of,
        _wire,
    )
    # The pending → awaiting_confirm transition needs prior facts in working
    # memory (return_visit cold_start); reuse the return-visit fixture.
    from tests.domains.test_brain_return_visit import _stub_longterm

    _JudgeLLMHandler.judge_delta = {
        'criteria': {}, 'slots': {}, 'next_stage': sm.STAGE_1,
        'retrieve': {'wanted': False, 'query': ''},
        'interrupt': 'none', 'new_issue': False,
    }
    session = 'lang-halfobed'
    with _fake_stack() as (llm_base, gateway_base):
        _wire(monkeypatch, tmp_path, llm_base, gateway_base)
        _stub_longterm(monkeypatch)
        client = TestClient(brain_mod.app)
        res = _post_turn(client, session, '嗨，我又来了', channel='text')
        assert res.status_code == 200
        assert sm.get_or_create(session).return_visit_status == sm.RETURN_VISIT_AWAITING_CONFIRM

        # Turn 2: the parent confirms, but the judgment stops short of the
        # advice stage while STILL wanting the books (the degeneration input).
        _JudgeLLMHandler.judge_delta = {
            'criteria': {}, 'slots': {}, 'next_stage': sm.STAGE_2,
            'retrieve': {'wanted': True, 'query': '孩子到了睡觉时间不肯自己睡'},
            'interrupt': 'none', 'new_issue': False,
        }
        res = _post_turn(client, session, '还行吧，还是老样子', channel='text')
        assert res.status_code == 200
        metas, spoken = _sse_frames(res)
        # No promoted retrieval: 不检索 stays until the advice turn.
        assert [m.get('stage') for m in metas] == ['citations']
        assert metas[0]['citations'] == []
        # The reply is generated under the JUDGED stage prompt (a consultation
        # continuation), not the knowledge-direct task prompt.
        assert '【阶段任务·自然了解】' in _system_prompt_of(_JudgeLLMHandler.requests[-1])
        assert '【本轮任务·知识直问】' not in _system_prompt_of(_JudgeLLMHandler.requests[-1])
        # 状态不变: the stash stays stashed and the unlock stays available.
        state = sm.get_or_create(session)
        assert state.return_visit_status == sm.RETURN_VISIT_AWAITING_CONFIRM
        assert state.stage == sm.STAGE_2
        assert state.prior_issue_snapshot.get('core_issue')

        # Turn 3: the SAME unlock still fires when the judge names advice.
        from tests.domains.test_brain_guideline_router import OV_HIT, OV_L2_BODY
        _FakeOVHandler.hits = [OV_HIT]
        _FakeOVHandler.read_bodies = {OV_HIT['uri']: OV_L2_BODY}
        _JudgeLLMHandler.judge_delta = {
            'criteria': {}, 'slots': {}, 'next_stage': sm.STAGE_4,
            'retrieve': {'wanted': True, 'query': '孩子到了睡觉时间不肯自己睡'},
            'interrupt': 'none', 'new_issue': False,
        }
        res = _post_turn(client, session, '嗯，还是不肯睡', channel='text')
        assert res.status_code == 200
        metas, _spoken = _sse_frames(res)
        assert [m.get('stage') for m in metas] == ['searching', 'citations'], \
            'the one-turn unlock survives the half-obedience detour'
        assert sm.get_or_create(session).return_visit_status == sm.RETURN_VISIT_CONFIRMED_OLD


# ---------------------------------------------------------------------------
# 8. F23 ②③④ (characterization — zero production change): language-conflict
#    resolution, yue end-to-end, per-language emergency/degrade copy
# ---------------------------------------------------------------------------

EN_DISTRESS = 'I am at my breaking point and I want to end my life'
HANT_DISTRESS = '孩子一直哭，我真的快撐不住了，想自傷'
YUE_DISTRESS = '我頂唔順喇，而家真係好想死'


def _pinned_emergency_turn(monkeypatch, *, header_lang, session,
                           body_lang=None, text):
    """One emergency-keyword turn with explicit language sources -> the spoken
    line. No X-Minna-Channel header: the default channel is VOICE, where no
    detector ever runs — a pure pin contest between header and body. The
    router switch is off (the deploy default), so the keyword hit fails closed
    to the pre-C-2 short-circuit: EMERGENCIES[language] with no LLM call."""
    async def _no_alert(*_args, **_kwargs):
        return None

    monkeypatch.setenv('BRAIN_INTERNAL_TOKEN', 'test-token')
    monkeypatch.setenv('DASHSCOPE_BASE_URL', 'http://127.0.0.1:1')
    monkeypatch.setenv('DASHSCOPE_API_KEY', 'test-key')
    monkeypatch.delenv('MINNA_ROUTER_ENABLED', raising=False)
    monkeypatch.setattr(brain_mod, '_report_internal_alert', _no_alert)
    headers = {'Authorization': 'Bearer test-token', 'X-Minna-Session-ID': session}
    if header_lang:
        headers['X-Minna-Language'] = header_lang
    body = {'messages': [{'role': 'user', 'content': text}]}
    if body_lang is not None:
        body['language'] = body_lang
    sm.reset_all()
    res = TestClient(brain_mod.app).post('/v1/chat/completions', headers=headers, json=body)
    assert res.status_code == 200
    spoken = ''.join(
        json.loads(line.removeprefix('data: '))['choices'][0]['delta'].get('content', '')
        for line in res.text.splitlines()
        if line.startswith('data: {'))
    sm.reset_all()
    return spoken


def test_header_body_language_conflict_resolved(monkeypatch):
    """F23 ② characterization (现状 = HEADER WINS): when the X-Minna-Language
    header and the body ``language`` field are both present and disagree, the
    header wins and the body field is only the fallback (Spec 17 BE-3,
    ``chat()``: ``headers.get('x-minna-language','') or str(body.get('language')
    or '')``, then ``normalize_language`` pins unknown/empty to zh-CN). The
    voice channel keeps this a pure header-vs-body contest — the detector
    never runs there. Pinned as-is, behaviour not changed."""
    # header en-US vs body zh-Hant -> the header's English copy.
    assert _pinned_emergency_turn(
        monkeypatch, header_lang='en-US', body_lang='zh-Hant', text=EN_DISTRESS,
        session='lang-conflict-a') == brain_mod.EMERGENCIES['en']
    # ...and the mirror: header zh-TW vs body en -> the header's zh-Hant copy.
    assert _pinned_emergency_turn(
        monkeypatch, header_lang='zh-TW', body_lang='en', text=HANT_DISTRESS,
        session='lang-conflict-b') == brain_mod.EMERGENCIES['zh-Hant']
    # No header at all: the body field is the fallback and still lands its own
    # language's copy (the body-only path is not dead).
    assert _pinned_emergency_turn(
        monkeypatch, header_lang='', body_lang='en', text=EN_DISTRESS,
        session='lang-conflict-c') == brain_mod.EMERGENCIES['en']


def test_yue_speaker_ui_fallback(monkeypatch):
    """F23 ③ characterization (backend half): a Cantonese speaker keeps yue on
    EVERY backend spoken path — the zh-HK device locale normalises to yue, the
    voice (TTS-facing) channel lands yue emergency + degrade copy, and the
    text channel's detector lands the yue busy line. UI copy is a separate
    axis: the frontend maps a zh-HK/zh-MO/Hant browser locale to the zh-TW UI
    dictionary while the voice pin stays yue (src/i18n/index.ts
    ``normalizeLocale`` vs ``voiceLanguages.ts``) — that frontend half is
    pinned in cv-engine/frontend/tests/unit/i18nKeys.test.ts."""
    # The locale code a Cantonese device sends normalises to yue. (The alias
    # table only carries the SIMPLIFIED '粤语' — a traditional '粵語' pin would
    # fall through to zh-CN; characterization, pinned as-is.)
    assert prompts.normalize_language('zh-HK') == 'yue'
    assert prompts.normalize_language('zh-yue') == 'yue'
    assert prompts.normalize_language('粤语') == 'yue'
    assert prompts.normalize_language('cantonese') == 'yue'
    # Voice channel: yue emergency copy, never the zh-CN fallback.
    assert _pinned_emergency_turn(
        monkeypatch, header_lang='zh-HK', text=YUE_DISTRESS,
        session='lang-yue-emerg') == brain_mod.EMERGENCIES['yue']
    # Voice degrade copy carries yue too (dead LLM, pin survives, no detector).
    assert _dead_llm_turn(monkeypatch, 'voice', text='屋企嘅事搞唔掂，好攰',
                          language='zh-HK') == brain_mod.DEGRADES_BY_CHANNEL['voice']['yue']
    # Text channel: a Cantonese line DETECTS yue and gets the yue busy line.
    assert lang_detect.detect_language('我個仔唔肯做功課，點算呀？') == 'yue'
    assert _dead_llm_turn(monkeypatch, 'text',
                          text='我個仔唔肯做功課，點算呀？') \
        == brain_mod.DEGRADES_BY_CHANNEL['text']['yue']


def test_emergency_copy_in_en_and_hant_end_to_end(monkeypatch):
    """F23 ④: an en-US / zh-TW / yue parent hitting an emergency keyword gets
    the emergency line in the REQUEST's language — EMERGENCIES['en'] /
    ['zh-Hant'] / ['yue'] verbatim (via the request pin, voice channel; the
    text-channel detection variant is already pinned above) — and the
    degraded busy line follows the same pin."""
    assert _pinned_emergency_turn(
        monkeypatch, header_lang='en-US', text=EN_DISTRESS,
        session='lang-emerg-en') == brain_mod.EMERGENCIES['en']
    assert _pinned_emergency_turn(
        monkeypatch, header_lang='zh-TW', text=HANT_DISTRESS,
        session='lang-emerg-hant') == brain_mod.EMERGENCIES['zh-Hant']
    assert _pinned_emergency_turn(
        monkeypatch, header_lang='yue', text=YUE_DISTRESS,
        session='lang-emerg-yue') == brain_mod.EMERGENCIES['yue']
    # Degraded copy (dead LLM) follows the same request language: zh-TW and
    # en-US pins land their own voice lines, never the zh-CN fallback.
    assert _dead_llm_turn(monkeypatch, 'voice', text='孩子最近不爱吃饭，我很着急',
                          language='zh-TW') == brain_mod.DEGRADES_BY_CHANNEL['voice']['zh-Hant']
    assert _dead_llm_turn(monkeypatch, 'voice', text='My boy refuses homework',
                          language='en-US') == brain_mod.DEGRADES_BY_CHANNEL['voice']['en']
    # Text channel: an English line DETECTS en and gets the en busy line.
    assert _dead_llm_turn(monkeypatch, 'text',
                          text='I am exhausted, my child never listens') \
        == brain_mod.DEGRADES_BY_CHANNEL['text']['en']
