# 测试计划（ops-duty）

| 层 | 位置 | 覆盖 |
|---|---|---|
| script(subprocess) | `minna-core/tests/scripts/test_backup_drill.py`（2，真跑本机 PG14 bash） | AC-OD-01 |
| 实操 | `minna-core/scripts/pg_backup_restore_drill.sh` 完整演练（2026-12-25 PASS 25/25 表，见 `docs/reports/milestone-1/features/f24-备份恢复演练/drill-20261225.md`） | AC-OD-01 正常路径 + runbook |
| 证据 | `docs/reports/milestone-1/features/_day5-evidence/`（D-F24-1 键 × 改前改后） | AC-OD-01 实跑对照 |
| 人工 | ACC-M15-01（docs/07_验收对照表.md，12-25 登记）：值守五步真机演练 | runbook 第 8 节 |
