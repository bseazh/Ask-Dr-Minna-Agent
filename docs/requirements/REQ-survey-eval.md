# REQ：前后测入口与评估数据（survey-eval）

来源：specs/06、里程碑一 spec（F25 + 新增项「前后测入口」，WP6.2c P5/P10）+ Day-5 裁决 RF1/RF2/RF5。

| # | 需求 | 出处 |
|---|---|---|
| SE-1 | 参与码匿名发放：窗内一键生成/重生成 12 位随机码（避易混字符），明文仅生成时展示一次、库存 SHA-256、重生成旧码失效；窗外/未配置 403 | WP6.2c P5/Q-4 `[测试:test_status_and_issue_code_in_window]、[测试:test_issue_code_outside_window_403]、[测试:test_regenerate_invalidates_previous_code]` |
| SE-2 | 评估数据仅后台可见：各校计数汇总 + 去标识化 CSV 导出（无 user_id/原话），每次导出写审计 | WP6.2c P10/Q-12 `[测试:test_eval_data_numbers_and_permissions]、[测试:test_eval_export_csv_deidentified_and_audited]` |
| SE-3 | 导出每格过公式注入转义（`=`/`+`/`-`/`@`/Tab/CR 开头加 `'` 中和前缀），共享 helper `escape_csv_cell`（2026-12-25 实现） | Day-5 F25/D-F25-1 `[测试:test_escape_csv_cell]、[测试:test_csv_escapes_formula_leading_chars]` |
| SE-4 | `/admin/eval-data` 与 `/export` 放行 reviewer 只读（OPS+REVIEWER 双角色），家长保持 403（2026-12-25 实现） | Day-5 RF1 `[测试:test_reviewer_can_read_eval_summary_and_export]` |
| SE-5 | 空schools表导出=仅表头 + 审计 school_count=0，与零活动可区分（2026-12-25 钉住） | Day-5 `test_export_empty_school_list` |
| SE-6 | 问卷窗「今天」固定 UTC+8 校历日（与试点门同锚），窗口含起止当日、前后一日拦（2026-12-25 实现） | Day-5 RF2/KI-23 `[测试:test_survey_window_day_boundaries]` |
| SE-7 | 重生成 30 秒冷却（429 `REGEN_RATE_LIMITED`，首发豁免、跨 kind 独立），审计 `regenerated` 记真实插入/更新值，明文永不入审计（2026-12-25 实现，迁移 0016_survey_updated_at） | Day-5 RF5 `[测试:test_regenerate_rate_limited_and_audited_truthfully]、[测试:test_survey_code_issue_audited_without_code]` |
