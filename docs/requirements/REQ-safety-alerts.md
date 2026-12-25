# REQ：安全告警与分级（safety-alerts）

来源：specs/07、里程碑一 spec（F18）。

| # | 需求 | 出处 |
|---|---|---|
| SA-1 | 触发安全告警时**绝不**在送达前声称已通知家长 | specs/07 `[测试:test_emergency_alert_never_claims_notified_before_delivery]` |
| SA-2 | 告警分级：护栏报告/自伤虐待类=紧急，其他=跟进；列表紧急置顶 | `[测试:test_tier_for_rule_matrix]` |
| SA-3 | 告警列表仅运营角色可见；内部报告告警需内部令牌 | `[测试:test_alert_list_is_newest_first_and_parent_role_is_forbidden]` |
| SA-4 | 风险关键词先语义判定再决定上报；超时(>2s)/错误/不确定/判定未启用一律按高风险上报（fail-closed，2026-12-24 实现）；配套自伤/家暴变体词表、否定守卫、整条消息扫描与判定 ±300 开窗（D-F18-1/2） | 边界清单 C-2、D-F18-1/2 `[测试:test_semantic_gate_timeout_falls_back_to_report]、[测试:test_keyword_list_covers_self_harm_variants]、[测试:test_long_message_keyword_outside_tail_window_triggers]` |
| SA-5 | 转录文本/日志不落对话正文；PII 脱敏（手机号含分隔符也脱敏——边界清单指出的缺陷，2026-12-23 已修）；长数字学号/订单号不误伤且银行卡、澳门手机/固话、+852/+853 带区号号码照旧脱敏；`put_memory` 写库前 facts/summary 先过脱敏（D-F22-3 口径扩大） | AGENTS.md 红线 + 边界清单 `[测试:test_mask_phone_with_separators]`、`[测试:test_long_digit_ids_not_false_positive]`、`[测试:test_put_memory_redacts_facts_and_summary]` |
| SA-6 | 通话三页（文字/语音/数字人）AI 徽章三语文案完全等于预期、不含裸 key（缺翻译时页面直接显示键名，肉眼可见） | 边界清单 F22 `[测试:前端 aiBadgeMessages.test.ts + e2e/wp6-ai-badge.spec.ts]` |
| SA-7 | 试点窗口门禁（F19）：窗口含结束日（当日可准入、次日拦）、不可能日期拒绝/闰日接受、PUT 部分更新、判定日固定 UTC+8、家长与引擎 admit 同一 403 形状（2026-12-24 实现） | 边界清单 D-F19-2/3/4 + RT3 `[测试:test_pilot_gate_day_after_end_blocks]、[测试:test_pilot_config_rejects_impossible_dates]、[测试:test_partial_put_does_not_clear_paused]、[测试:test_pilot_gate_uses_school_timezone]、[测试:test_engine_admit_respects_pilot_gate]` |
| SA-8 | 告警去重与上报韧性（F18）：同会话同类型 open/acknowledged 告警一条（0014 部分唯一索引）、重复触发返回既有 id；上报失败 3 次重试 2s/8s、5xx 计失败、耗尽留 ERROR 不落行、无令牌 ERROR 可见（2026-12-24 实现） | 边界清单 D-F18-4/5 `[测试:test_repeated_emergency_in_session_dedups_alert]、[测试:test_alert_report_failure_is_retried_not_dropped]、[测试:test_missing_internal_token_is_logged_not_silent]` |
| SA-9 | 学校汇总导出与运营旋钮边界（F26，2026-12-25 实现）：导出 CSV 重写为 `csv.writer` 且每格过 `escape_csv_cell`（表头/9 列不变、正常数据逐字节等价）；`alert_threshold` 与 `member_cap` 加上限 100000（>100000 → 422 `INVALID_THRESHOLD`/`INVALID_MEMBER_CAP`，恰 100000 接受，None 仍=重置/不设限） | Day-5 D-F26-1/2/4 + RF4 `[测试:test_school_summary_csv_escapes_formula_leading_chars]、[测试:test_threshold_upper_bound]、[测试:test_member_cap_upper_bound]、[测试:test_upper_bound_constants_are_pinned]` |
