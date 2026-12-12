"""Phase 1 (Spec M9/T-10 + 设计 7.3 第 6/7 项): channel-scoped degrade wording
and the zh-Hant dictionary completion.

Pinned here:
1. ``DEGRADES_BY_CHANNEL``: the voice channel keeps its original
   「语音服务…」line; the text and summary channels read the
   「周博士这会儿有点忙…」table — verified both as a data contract and live
   (a dead LLM per channel must land on the channel's own line);
2. no NON-voice product code may carry the「语音服务」wording any more
   (static source sweep over the two产品 side entry points);
3. 设计 7.3 第 6/7 项: every language dictionary the reply path can index
   carries the ``zh-Hant`` key (present-but-unreachable until Phase 4 wires
   ``normalize_language`` — the key contract is what prevents the线上
   KeyError once OV-P4 lands);
4. every template helper (clarify / off-topic / out-of-scope / stage
   fallback / degraded line) survives ALL pinned languages with zero
   KeyError and zero empty line;
5. the spoken length cap covers a zh-Hant pinned reply.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from minna.brain import app as brain_mod
from minna.brain import guards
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


def _dead_llm_turn(monkeypatch, channel: str):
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
    res = TestClient(brain_mod.app).post(
        '/v1/chat/completions', headers=headers,
        json={'messages': [{'role': 'user', 'content': '孩子最近不爱吃饭，我很着急'}]})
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
    path can produce. (``normalize_language`` still folds zh-Hant to zh-CN
    until OV-P4; the KEY contract above is what the fold protects.)"""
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
