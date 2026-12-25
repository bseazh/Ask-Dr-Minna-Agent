# 测试矩阵（brain）

| AC | 验证点 | 测试 | 层 | 状态 |
|---|---|---|---|---|
| AC-BR-02 | 噪声→澄清不耗 LLM | `test_noise_returns_clarify_and_never_reaches_llm` | unit(minna-core) | PASS |
| AC-BR-02 | 澄清不污染后续轮 | `test_clarify_hit_does_not_poison_later_valid_turns` | unit(minna-core) | PASS |
| AC-BR-02 | 短答白名单 | `test_short_answer_whitelist_units` | unit(minna-core) | PASS |
| AC-BR-03 | 共情→挖掘 | `test_one_empathy_turn_then_discovery_on_turn_two` | unit(minna-core) | PASS |
| AC-BR-04 | 引用卡脱敏 | `sanitizeCitations` | unit(前端) | PASS |
| AC-BR-04 | SSE meta 帧解析 | `parseSseKnowledgeMeta` | unit(前端) | PASS |
| AC-BR-05 | 历史窗映射与截断 | `buildHistoryWindow` | unit(前端) | PASS |
| AC-BR-08 | 断连降级 | `test_brain_lang_and_degrade.py` | unit(minna-core) | PASS |
| AC-BR-06 | 会话键跨通道 | `test_brain_meta_tap.py` | unit(voice-agent) | PASS |
| AC-BR-07 | F12/F18/F19 三条口径全部实现（2026-12-24）：语义判定行见 specs/safety-alerts AC-SA-04、试点门见 AC-SA-07、账本守卫/周期重置见 specs/calls-and-ledger AC-CL-08/09（F14 已移入 auth-consent AC-AU-08） | （跨规格指针，测试行登记在归属矩阵） | 跨规格 | PASS |
| AC-BR-09 | X-Minna-Language 头优先于 body language | `test_header_body_language_conflict_resolved` | unit(minna-core) | PASS |
| AC-BR-09 | 粤语家长 UI 回落 zh-TW、语音 pin 独立 | `test_yue_speaker_ui_fallback` | unit(minna-core) | PASS |
| AC-BR-09 | 三语 locale 叶子键集合逐字节一致、无空值 | `cv-engine/frontend/tests/unit/i18nKeys.test.ts` | unit(前端) | PASS |
| AC-BR-04 | 裸书名两道门拦截（D-F09-1 已修） | `test_bare_book_title_without_trigger_word_is_scrubbed` | unit(minna-core) | PASS |
| AC-BR-04 | 端到端引用卡 | `e2e/wave16-citations-captions.spec.ts` | e2e | 环境受限（KI-2） |
| AC-BR-10 | 两分钟提醒逐字（S02 确认稿） | `test_two_minute_reminder_copy_verbatim` | unit(minna-core) | PASS |
| AC-BR-10 | 继续收听话术逐字 | `test_audio_continue_copy_verbatim` | unit(minna-core) | PASS |
| AC-BR-10 | sessions_ledger 路由 `is` 同一性复用合同对象（不分叉） | `test_ledger_router_serves_the_contract_objects_without_forking` | unit(minna-core) | PASS |
| AC-BR-10 | 回访接续语逐字 + brain/prompts 再导出同一对象 | `test_return_greeting_template_verbatim_and_reexport_identity` | unit(minna-core) | PASS |
| AC-BR-10 | 欢迎语逐字稿 | `test_default_welcome_text_verbatim` | unit(minna-core) | PASS |
| AC-BR-10 | 紧急话术四语齐全且 ≤60 汉字（en ≤200 字符） | `test_emergencies_cover_four_languages_and_stay_bounded` | unit(minna-core) | PASS |
| AC-BR-10 | 紧急话术零「已通知」宣称（四语全查） | `test_emergencies_never_claim_a_notification` | unit(minna-core) | PASS |
| AC-BR-10 | EMERGENCY_COPY 逐字且无宣称 | `test_emergency_copy_verbatim_and_claim_free` | unit(minna-core) | PASS |
