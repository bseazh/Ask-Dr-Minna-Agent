# 测试矩阵（safety-alerts）

> 归属说明（2026-12-24）：F19 试点门禁与 D-F18-4/5 告警去重/上报重试的生产代码都在
> `minna/domains/safety_admin/`（安全域），故其测试行登记在本矩阵（AC-SA-07/AC-SA-08）；
> 账本侧只消费 `pilot_admission_error` 的判定结果，不属于 calls-and-ledger 规格。

| AC | 验证点 | 测试 | 层 | 状态 |
|---|---|---|---|---|
| AC-SA-01 | 送达前不称已通知 | `test_emergency_alert_never_claims_notified_before_delivery` | unit(minna-core) | PASS |
| AC-SA-02 | 分级矩阵 | `test_tier_for_rule_matrix` | unit(minna-core) | PASS |
| AC-SA-02 | 手工 bodily 码=urgent | `test_manual_bodily_safety_codes_are_urgent` | unit(minna-core) | PASS |
| AC-SA-02 | urgent 置顶 | `test_list_sorts_urgent_above_followup` | unit(minna-core) | PASS |
| AC-SA-03 | 家长被拒/内部令牌 | `test_alert_list_is_newest_first_and_parent_role_is_forbidden`、`test_internal_report_alert_requires_internal_token` | unit(minna-core) | PASS |
| AC-SA-05 | 转录脱敏 | `tests/security/test_transcript_masking.py` | security | PASS |
| AC-SA-05 | 分隔符手机号脱敏 | `test_mask_phone_with_separators` | security | PASS |
| AC-SA-05 | 长数字不误伤且敏感号仍脱敏 | `test_long_digit_ids_not_false_positive`、`test_sensitive_numbers_stay_masked_without_long_digits` | security | PASS |
| AC-SA-05 | 幂等 + 全角空格 | `test_redact_pii_is_idempotent_and_accepts_fullwidth_space` | security | PASS |
| AC-SA-05 | put_memory 的 facts/summary 脱敏 | `test_put_memory_redacts_facts_and_summary`、`test_internal_memory_write_endpoint_is_redacted` | security | PASS |
| AC-SA-04 | 关键词扫描整条最后一条消息（尾窗外也命中） | `test_long_message_keyword_outside_tail_window_triggers` | unit(minna-core) | PASS |
| AC-SA-04 | 自伤/家暴变体词表覆盖 | `test_keyword_list_covers_self_harm_variants` | unit(minna-core) | PASS |
| AC-SA-04 | 否定守卫：紧邻不/别的「想死」不短路 | `test_negated_xiangsi_does_not_short_circuit` | unit(minna-core) | PASS |
| AC-SA-04 | 语义判定只认显式 `{"risk":"low"}` 放行 | `test_judge_emergency_risk_releases_only_an_explicit_low` | unit(minna-core) | PASS |
| AC-SA-04 | 判定视图围绕首个关键词 ±300 开窗 | `test_semantic_gate_judge_view_windows_around_the_keyword_hit`、`test_judge_emergency_risk_windows_the_view_around_the_first_hit` | unit(minna-core) | PASS |
| AC-SA-04 | 超时/非法输出/开关关闭按高风险兜底（fail-closed） | `test_semantic_gate_timeout_falls_back_to_report`、`test_semantic_gate_invalid_output_falls_back_to_report`、`test_semantic_gate_disabled_behaves_as_before`、`test_judge_emergency_risk_falls_back_on_an_llm_error` | unit(minna-core) | PASS |
| AC-SA-04 | 引述/询问应对：判非高风险走正常回答（不短路不上报） | `test_semantic_gate_non_risk_quote_does_not_short_circuit` | unit(minna-core) | PASS |
| AC-SA-04 | 三语紧急话术跟随语言（en/zh-Hant/yue 端到端） | `test_emergency_copy_in_en_and_hant_end_to_end` | unit(minna-core) | PASS |
| AC-SA-07 | 部分更新：省略 paused 不清零 | `test_partial_put_does_not_clear_paused` | unit(minna-core) | PASS |
| AC-SA-07 | 部分更新：省略窗口日期保留现值 | `test_partial_put_keeps_window_when_dates_omitted` | unit(minna-core) | PASS |
| AC-SA-07 | 部分更新：省略 cap 保留现值；全量替换仍支持 | `test_partial_put_keeps_cap_when_omitted`、`test_put_still_supports_full_replace` | unit(minna-core) | PASS |
| AC-SA-07 | 不可能日期拒绝（起>止等） | `test_pilot_config_rejects_impossible_dates` | unit(minna-core) | PASS |
| AC-SA-07 | 闰日窗口接受 | `test_pilot_config_accepts_leap_day` | unit(minna-core) | PASS |
| AC-SA-07 | 结束日当日可准入 | `test_pilot_gate_last_day_allows_admit` | unit(minna-core) | PASS |
| AC-SA-07 | 结束日次日拦截 | `test_pilot_gate_day_after_end_blocks` | unit(minna-core) | PASS |
| AC-SA-07 | 起始日当日可准入 | `test_pilot_gate_first_day_allows_admit` | unit(minna-core) | PASS |
| AC-SA-07 | 门禁判定日固定 UTC+8 | `test_pilot_gate_uses_school_timezone` | unit(minna-core) | PASS |
| AC-SA-07 | 引擎 admit 同一 403 拒绝形状 | `test_engine_admit_respects_pilot_gate` | unit(minna-core) | PASS |
| AC-SA-07 | 成员上限并发注册只成功一个 | `test_member_cap_concurrent_registrations_yield_one` | unit(minna-core) | PASS |
| AC-SA-08 | 同会话重复紧急告警去重 | `test_repeated_emergency_in_session_dedups_alert` | unit(minna-core) | PASS |
| AC-SA-08 | acknowledged 仍抑制重复 | `test_acknowledged_alert_still_suppresses_repeats` | unit(minna-core) | PASS |
| AC-SA-08 | 归档后同会话可再触发 | `test_archived_alert_allows_new_trigger_in_same_session` | unit(minna-core) | PASS |
| AC-SA-08 | 其他会话各自告警、换原因码不抑制 | `test_other_sessions_still_get_their_own_alert`、`test_same_session_different_reason_code_still_creates` | unit(minna-core) | PASS |
| AC-SA-08 | 无会话手工告警不去重 | `test_manual_alert_without_session_is_never_deduped` | unit(minna-core) | PASS |
| AC-SA-08 | 内部报告重复触发返回既有告警 id | `test_internal_report_endpoint_returns_existing_alert_id` | unit(minna-core) | PASS |
| AC-SA-08 | 上报失败进程内重试不丢 | `test_alert_report_failure_is_retried_not_dropped` | unit(minna-core) | PASS |
| AC-SA-08 | 重试耗尽留 ERROR 不落行；无令牌 ERROR 可见 | `test_alert_report_exhausted_retries_leave_error_not_row`、`test_missing_internal_token_is_logged_not_silent` | unit(minna-core) | PASS |
| AC-SA-06 | 徽章字符串三语齐全、无裸键 | `tests/unit/aiBadgeMessages.test.ts` | unit(前端) | PASS |
| AC-SA-06 | 三语文案三页端到端 | `e2e/wp6-ai-badge.spec.ts` | e2e | PASS |
| AC-SA-01/03 | 后台端到端 | `e2e/09-emergency.spec.ts`、`10-admin.spec.ts` | e2e | PASS |
| AC-SA-09 | 汇总导出每格转义：`=`/`-` 开头学校编号落盘带 `'`、表头/9 列不变、JSON 汇总保留原始 id | `test_school_summary_csv_escapes_formula_leading_chars` | unit(minna-core) | PASS |
| AC-SA-09 | 阈值上限：10^9 → 422 `INVALID_THRESHOLD`、恰 100000 接受 | `test_threshold_upper_bound` | unit(minna-core) | PASS |
| AC-SA-09 | 人数上限：10^9 → 422 `INVALID_MEMBER_CAP`、恰 100000 接受 | `test_member_cap_upper_bound` | unit(minna-core) | PASS |
| AC-SA-09 | 上限常量钉死 = 100000（`MAX_ALERT_THRESHOLD`/`MAX_MEMBER_CAP`） | `test_upper_bound_constants_are_pinned` | unit(minna-core) | PASS |
