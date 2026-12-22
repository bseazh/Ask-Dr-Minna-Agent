# 测试计划（safety-alerts）

| 层 | 位置 | 覆盖 |
|---|---|---|
| unit | `tests/domains/test_safety_admin.py`（14）、`test_alert_tiers.py`（4）、`test_alert_report_g16.py` | AC-SA-01/02/03 |
| security | `tests/security/test_transcript_masking.py` | AC-SA-05 |
| unit(前端) | `services-smoke.test.ts`（safetyAdmin 双作用域） | 入口契约 |
| e2e | `09-emergency.spec.ts` | 端到端 |
