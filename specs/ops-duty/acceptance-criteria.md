# 验收标准（ops-duty）

- **AC-OD-01**（F24 D-F24-1 损坏备份拒绝，2026-12-25 实现）演练脚本支持 `--restore-from FILE`（跳过 dump 直接恢复）；恢复动作前先跑 `pg_restore -l` 完整性预检——损坏备份在建任何一次性临时库**之前**以专属文案 `[FAIL] dump integrity check failed (pg_restore -l)` 拒绝、退出码非 0，清理 trap 不留残留库；两类失败在值班终端上可区分（损坏拒绝≠用法错误 `Unknown argument`，两段文案互不出现）。
