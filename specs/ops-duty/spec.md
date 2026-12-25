# Feature：值守与备份演练（ops-duty）

需求：[REQ-ops-duty.md](../../docs/requirements/REQ-ops-duty.md)｜现状：runbook 在 `docs/22_值守手册.md`（第 8 节备份恢复演练）｜边界：飞书清单 F24 + Day-5 裁决 RF3。

> 归属说明（2026-12-25）：F24 的自动化半边（subprocess 级演练脚本测试）此前无规格集收留
> ——演练脚本是 ops 工具（`minna-core/scripts/pg_backup_restore_drill.sh`），不属于任何
> 业务域目录；值守手册与功能记录（`docs/reports/milestone-1/features/f24-备份恢复演练/`）
> 记人工五步，本目录记可自动化的验收契约。
