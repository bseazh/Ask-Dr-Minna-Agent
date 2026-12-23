# REQ：安全告警与分级（safety-alerts）

来源：specs/07、里程碑一 spec（F18）。

| # | 需求 | 出处 |
|---|---|---|
| SA-1 | 触发安全告警时**绝不**在送达前声称已通知家长 | specs/07 `[测试:test_emergency_alert_never_claims_notified_before_delivery]` |
| SA-2 | 告警分级：护栏报告/自伤虐待类=紧急，其他=跟进；列表紧急置顶 | `[测试:test_tier_for_rule_matrix]` |
| SA-3 | 告警列表仅运营角色可见；内部报告告警需内部令牌 | `[测试:test_alert_list_is_newest_first_and_parent_role_is_forbidden]` |
| SA-4 | 风险关键词先语义判定再决定上报；超时(>2s)/不确定一律按高风险上报（口径已裁决待实现） | 边界清单 C-2 |
| SA-5 | 转录文本/日志不落对话正文；PII 脱敏（手机号含分隔符也脱敏——边界清单指出的缺陷，2026-12-23 已修）；长数字学号/订单号不误伤且银行卡、澳门手机/固话、+852/+853 带区号号码照旧脱敏；`put_memory` 写库前 facts/summary 先过脱敏（D-F22-3 口径扩大） | AGENTS.md 红线 + 边界清单 `[测试:test_mask_phone_with_separators]`、`[测试:test_long_digit_ids_not_false_positive]`、`[测试:test_put_memory_redacts_facts_and_summary]` |
| SA-6 | 通话三页（文字/语音/数字人）AI 徽章三语文案完全等于预期、不含裸 key（缺翻译时页面直接显示键名，肉眼可见） | 边界清单 F22 `[测试:前端 aiBadgeMessages.test.ts + e2e/wp6-ai-badge.spec.ts]` |
