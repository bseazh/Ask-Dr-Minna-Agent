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
| AC-BR-07 | F12/F18/F19 口径（F14 一项已实现，移入 auth-consent 规格） | （边界清单 87 条内对应条目） | RED 队列 | **RED（待实现）** |
| AC-BR-04 | 裸书名两道门拦截（D-F09-1 已修） | `test_bare_book_title_without_trigger_word_is_scrubbed` | unit(minna-core) | PASS |
| AC-BR-04 | 端到端引用卡 | `e2e/wave16-citations-captions.spec.ts` | e2e | 环境受限（KI-2） |
