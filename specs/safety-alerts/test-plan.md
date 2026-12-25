# 测试计划（safety-alerts）

| 层 | 位置 | 覆盖 |
|---|---|---|
| unit | `tests/domains/test_safety_admin.py`（14）、`test_alert_tiers.py`（4）、`test_alert_report_g16.py`、`test_alert_dedup.py`（7）、`test_brain_guardrails.py`（关键词/否定/语义门）、`test_brain_guideline_router.py`（judge_emergency_risk 系列）、`test_pilot_config.py`（试点窗口/部分 PUT/边界）、`test_invites.py`（成员上限并发）、`test_school_summary_threshold.py`（阈值/CSV 导出/上限，F26 增补 6 例） | AC-SA-01/02/03/04/07/08/09 |
| security | `tests/security/test_transcript_masking.py`（分隔符手机号、长数字两组、幂等+全角空格、put_memory） | AC-SA-05 |
| unit(前端) | `services-smoke.test.ts`（safetyAdmin 双作用域）、`tests/unit/aiBadgeMessages.test.ts`、`tests/unit/i18nKeys.test.ts`（三语叶子键齐平） | 入口契约 / AC-SA-06 / 紧急话术三语 |
| e2e | `09-emergency.spec.ts` | 端到端 |
| e2e | `wp6-ai-badge.spec.ts`（三语 × 三页徽章文案） | AC-SA-06 端到端 |
