# M4 备份恢复演练报告（pg_backup_restore_drill.sh）

- 执行时间：2026-11-30 11:30:05
- 执行环境：本机开发库，`minna-core/scripts/pg_backup_restore_drill.sh`（无参数，另加 `--report` 生成本文件）
- 源库：`minna_dev` @ 127.0.0.1:5432，用户 `postgres`，服务器版本 **16.15 (Homebrew)**，pg_dump 版本 16.15（与服务器同版本，无跨版本导出风险）
- dump 格式：`pg_dump -Fc`（custom，供 pg_restore 使用），大小 **41025 bytes**，dump 耗时 0s
- 还原库：`minna_restore_test`（临时库，演练结束已 `dropdb` 清理并复查不存在）
- 还原表数：19 / 源 19，extension 仅 plpgsql（无 pgvector 等外部扩展依赖）

## 结论

**PASS 19 / FAIL 0（共 19 表，逐表行数全部一致）**，还原表数与源库相等，临时库清理复查通过（`pg_database` 计数 = 0）。

## 逐表行数对比（源库 vs 还原库）

| 表名 | 源库行数 | 还原库行数 | 结果 |
| --- | --- | --- | --- |
| action_plans | 0 | 0 | PASS |
| alembic_version | 1 | 1 | PASS |
| audit_logs | 0 | 0 | PASS |
| chat_messages | 0 | 0 | PASS |
| chat_sessions | 1 | 1 | PASS |
| consent_records | 32 | 32 | PASS |
| deletion_requests | 0 | 0 | PASS |
| job_queue | 0 | 0 | PASS |
| knowledge_assets | 4 | 4 | PASS |
| knowledge_reviews | 5 | 5 | PASS |
| knowledge_versions | 4 | 4 | PASS |
| media_catalog_items | 12 | 12 | PASS |
| minute_ledger | 32 | 32 | PASS |
| payment_proofs | 0 | 0 | PASS |
| safety_alerts | 0 | 0 | PASS |
| schools | 2 | 2 | PASS |
| session_reports | 0 | 0 | PASS |
| user_identities | 32 | 32 | PASS |
| users | 32 | 32 | PASS |

## 演练步骤与实跑记录

1. **Preflight**：检查 pg_dump/pg_restore/psql/createdb/dropdb 五个工具存在于 `/opt/homebrew/opt/postgresql@16/bin/`；确认源库可连（`SHOW server_version` = 16.15）；若存在残留 `minna_restore_test` 提前告知将被清理。
2. **源表清单**：`pg_tables` 枚举 public schema，得 19 张表。
3. **pg_dump**：`pg_dump -Fc -d minna_dev -f <tmp>`，41025 bytes。
4. **重建临时库**：`dropdb --if-exists minna_restore_test`（残留防御，本次输出 NOTICE：原本不存在）→ `createdb -T template0 minna_restore_test`。
5. **pg_restore**：`pg_restore -d minna_restore_test --no-owner <dump>`，成功。
6. **逐表对比**：对 19 张表逐一 `SELECT count(*)` 对比（见上表），并核对还原库表总数 19 == 源 19。
7. **清理复查**：`dropdb minna_restore_test` 后查 `pg_database WHERE datname='minna_restore_test'` 计数 = 0，确认不存在；临时 dump 文件由 trap 清理，已复查无残留。

## 边界

- 演练对象是本地开发库 `minna_dev`（数据量小，最大表 32 行）；生产库 `minna`（腾讯云服务器）的定期备份与异地恢复演练**尚未建设**，本脚本未在生产执行。
- 当前只验证「备份可还原 + 行数一致」，未校验索引、约束、序列当前值等结构细节（`pg_restore` 成功本身已覆盖结构重建，但未逐项断言）。
- `NFR-R-01`（每日全量备份、加密、保留 14 天，docs/01:477）在本地开发环境无定时任务实现，属规划承诺。
