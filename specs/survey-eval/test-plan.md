# 测试计划（survey-eval）

| 层 | 位置 | 覆盖 |
|---|---|---|
| unit | `tests/domains/test_survey_eval.py`（12） | AC-SE-01/02/03/04/05/06/07 |
| unit | `tests/shared/test_csv_safety.py`（2，共享 helper） | AC-SE-03 |
| 证据 | `docs/reports/milestone-1/features/_day5-evidence/`（D-F25-1 / reviewer / empty-export / D-PRE-1 / D-PRE-3 五键 × 改前改后） | AC-SE-03/04/05/06/07 实跑对照 |
| 人工 | ACC-M1-12 / ACC-M13-02（docs/07_验收对照表.md，12-25 登记） | 前后测明文一次性展示（真机）；导出防连点（前端 in-flight 守卫，真机） |
