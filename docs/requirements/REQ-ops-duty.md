# REQ：值守与备份演练（ops-duty）

来源：docs/22_值守手册.md（第 8 节备份恢复演练）、里程碑一 F24 + Day-5 裁决 RF3。

| # | 需求 | 出处 |
|---|---|---|
| OD-1 | 备份恢复演练有可执行 runbook（五步：pg_dump custom 备份 → 恢复到一次性演练库 → 逐表计数对比 → schema 版本校验 → 收尾清理），只碰测试库不碰生产 | F24（2026-12-13 交付，docs/22 第 8 节） |
| OD-2 | 演练脚本支持 `--restore-from FILE` 且恢复前 `pg_restore -l` 完整性预检：损坏备份在建临时库前拒绝、无残留库、与用法错误两类失败可区分（2026-12-25 实现） | Day-5 RF3/D-F24-1 `[测试:test_restore_aborts_on_corrupt_backup]、[测试:test_corrupt_and_usage_failures_are_distinguishable]` |
