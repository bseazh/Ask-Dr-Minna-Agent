# 测试矩阵（survey-eval）

> 归属说明（2026-12-25）：本域测试全部在 `minna-core/tests/domains/test_survey_eval.py`；
> AC-SE-03 的共享 helper 单元行在 `tests/shared/test_csv_safety.py`（helper 由本域与
> safety_admin 两个导出共用，单元行登记在首个消费方）。

| AC | 验证点 | 测试 | 层 | 状态 |
|---|---|---|---|---|
| AC-SE-01 | 窗内签发：hash=SHA256(明文)、status 永不回明文、签发状态回读 | `test_status_and_issue_code_in_window` | unit(minna-core) | PASS |
| AC-SE-01 | 窗外/未配置 403 `SURVEY_WINDOW_CLOSED` 且不落行 | `test_issue_code_outside_window_403` | unit(minna-core) | PASS |
| AC-SE-01 | 重生成使旧码失效：单行只存最新 hash、两 kind 独立 | `test_regenerate_invalidates_previous_code` | unit(minna-core) | PASS |
| AC-SE-01 | kind 非法 422、无令牌 401/403 | `test_survey_code_kind_validation_and_auth` | unit(minna-core) | PASS |
| AC-SE-02 | 汇总数值齐全、家长 403 | `test_eval_data_numbers_and_permissions` | unit(minna-core) | PASS |
| AC-SE-02 | 导出 CSV 无 user_id/手机号/原文/哈希、审计只含 school_count | `test_eval_export_csv_deidentified_and_audited` | unit(minna-core) | PASS |
| AC-SE-03 | helper：`=`/`+`/`-`/`@` 前缀转义、中文/整数/None/空原样 | `test_escape_csv_cell`（参数化 8 例） | unit(minna-core) | PASS |
| AC-SE-03 | helper：Tab/CR 前缀同样转义 | `test_escape_csv_cell_tab_and_cr_prefix` | unit(minna-core) | PASS |
| AC-SE-03 | 导出每格过转义：`=HYPERLINK(...)` 与 `-` 开头校名落盘带 `'` | `test_csv_escapes_formula_leading_chars` | unit(minna-core) | PASS |
| AC-SE-04 | 三角色矩阵：reviewer 双端点 200、ops 保持 200、家长保持 403 | `test_reviewer_can_read_eval_summary_and_export` | unit(minna-core) | PASS |
| AC-SE-05 | 0 活动=每校一行全 0；schools 清空=仅表头 + 审计 school_count=0 | `test_export_empty_school_list` | unit(minna-core) | PASS |
| AC-SE-06 | 四日边界：起/止当日 in_window、前/后一日拦（today= 缝锚点无关）+ 生产锚点 UTC+8（冻结 17:00 UTC 窗内首日可签发） | `test_survey_window_day_boundaries` | unit(minna-core) | PASS |
| AC-SE-07 | 首次豁免 + 冷却内 429 `REGEN_RATE_LIMITED`（不写审计）+ 冷却后重生成审计 `regenerated=True`、首发 `regenerated=False`、跨 kind 不冷却 | `test_regenerate_rate_limited_and_audited_truthfully` | unit(minna-core) | PASS |
| AC-SE-07 | 参与码明文永不入审计 | `test_survey_code_issue_audited_without_code` | unit(minna-core) | PASS |
