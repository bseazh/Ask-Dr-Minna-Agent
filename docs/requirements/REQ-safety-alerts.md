# REQ：安全告警与分级（safety-alerts）

来源：specs/07、里程碑一 spec（F18）。

| # | 需求 | 出处 |
|---|---|---|
| SA-1 | 触发安全告警时**绝不**在送达前声称已通知家长 | specs/07 `[测试:test_emergency_alert_never_claims_notified_before_delivery]` |
| SA-2 | 告警分级：护栏报告/自伤虐待类=紧急，其他=跟进；列表紧急置顶 | `[测试:test_tier_for_rule_matrix]` |
| SA-3 | 告警列表仅运营角色可见；内部报告告警需内部令牌 | `[测试:test_alert_list_is_newest_first_and_parent_role_is_forbidden]` |
| SA-4 | 风险关键词先语义判定再决定上报；超时(>2s)/不确定一律按高风险上报（口径已裁决待实现） | 边界清单 C-2 |
| SA-5 | 转录文本/日志不落对话正文；PII 脱敏（手机号含分隔符也要脱敏——边界清单指出的缺陷待复现） | AGENTS.md 红线 + 边界清单 |
