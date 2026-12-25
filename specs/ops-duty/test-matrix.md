# 测试矩阵（ops-duty）

| AC | 验证点 | 测试 | 层 | 状态 |
|---|---|---|---|---|
| AC-OD-01 | 损坏备份拒绝：`--restore-from` 垃圾文件 → 退出码非 0、`[FAIL] dump integrity check failed (pg_restore -l)`、临时库 `minna_drill_corrupt_test` 全程未创建（trap 无残留） | `test_restore_aborts_on_corrupt_backup` | script(subprocess) | PASS |
| AC-OD-01 | 两类失败可区分：损坏拒绝含完整性文案不含用法文案；未知旗标含 `Unknown argument` 不含完整性文案 | `test_corrupt_and_usage_failures_are_distinguishable` | script(subprocess) | PASS |
