# F24 备份恢复演练、值守培训 · 备份演练半边关单

- **所属里程碑**:Milestone 1 对齐 · 收尾核对批
- **对应功能**:F24(备份恢复演练、值守培训)的「备份恢复演练」半边;值守培训半边(docs/22_值守手册.md)见 [wp6.2a](../wp6.2a-入库遮蔽与值守手册/report.md)
- **完成日期**:2026-12-13

## 六栏记录

| 栏 | 内容 |
| --- | --- |
| 一句话效果 | 「有备份」从口头变成验证过的事实:pg_dump custom 格式备份 minna_e2e 库(1.0MB)→ 恢复到一次性演练库 → 14 张关键表计数全部一致、试点配置内容抽查一致、恢复库 schema 版本与源库同为 `0010_member_cap_default_50`;完整步骤(备份/恢复/逐表计数校验/版本校验/收尾清理)写进值守手册第 8 节,生产演练(01-15)照单执行即可。 |
| 改前 | 值守手册只有告警处理流程,没有任何备份恢复步骤;「数据库能恢复吗」没有实测证据。 |
| 改后 | `docs/22_值守手册.md` 新增第 8 节「备份恢复演练」:五步 runbook(custom 格式 pg_dump → createdb 一次性演练库 + pg_restore → 14 张关键表逐表 count 对比 → alembic current 版本校验 → dropdb 收尾),标注「演练只碰测试库与一次性临时库,不碰生产」与「role does not exist 可忽略」两个实操注意点;记录了 2026-12-13 本机实测结果。 |
| 怎么验证的 | 本机实测(PostgreSQL 16.15):①`pg_dump -Fc minna_e2e` → 1.0MB dump;②`createdb minna_drill_restore` + `pg_restore` 成功;③14 张关键表(schools 2/users 4106/user_identities 6478/consent_records 5425/chat_sessions 1387/chat_messages 33/minute_ledger 3916/school_invites 2362/deletion_requests 2262/memory_commit_jobs 2055/safety_alerts 2/survey_participations 1/audit_logs 698/job_queue 250)源库与恢复库 count **14/14 OK、0 MISMATCH**;④内容抽查:`schools` 两行试点配置(sz_pilot 2026-12-01~2027-03-31 cap 9999)两侧一致;⑤恢复库 `alembic current` = `0010_member_cap_default_50 (head)` 与源库一致;⑥收尾:演练库已 drop(复查库名清单无 drill 残留),dump 留任务临时目录随任务清理。 |
| 提交号 | docs:`待回填`(手册第 8 节+本记录+总表一起提交) |
| 没做的已知问题 | ①本批在本地测试库(minna_e2e)演练;**生产库演练不在 WP0-WP7 范围**(不部署不上服务器),排在上线后 01-15;②「恢复后应用能连上」的应用级冒烟(brain/engine 起在演练库配置跑一轮)手册里已注明是生产演练时要补的步骤,本批未做(本地起全套服务超出核对范围);③备份归档策略(保留几份、放哪里、是否加密)是运维制度,不在代码库内,手册只写「按保留策略归档」占位;④PITR/WAL 归档等持续备份方案未启用——当前只有手动 pg_dump,要不要上 WAL 归档待负责人裁决。 |

## 测试入口

- 演练步骤:`docs/22_值守手册.md` 第 8 节(命令可直接复制执行)
- 演练库名:`minna_drill_restore`(一次性,演练后删除)

## 2026-12-25 追加:D-F24-1 `--restore-from` + 完整性预检 + 损坏备份拒绝 + 完整复跑

**改动**(本机 PG14 环境复核后纠偏,TDD 全程):

| 项 | 内容 |
| --- | --- |
| 演练脚本升级 | `minna-core/scripts/pg_backup_restore_drill.sh` 新增 `--restore-from FILE`(跳过 dump 阶段直接恢复);恢复前先跑 `pg_restore -l` 完整性预检,损坏备份以专属文案 `[FAIL] dump integrity check failed (pg_restore -l)` 在建临时库**之前**拒绝(不产生残留库,trap 清理语义保持);另把 `mapfile` 换成等价 read 循环(本机 bash 3.2.57 无 mapfile,脚本此前在本机根本跑不起来);其余逻辑(set -euo pipefail、trap、动态表清单、计数对比、--report)原样保留。 |
| 环境纠偏 | 脚本默认 `PG_BIN=postgresql@16`/`PG_USER=postgres` 与本机不符;本机为 PostgreSQL 14.20(Homebrew postgresql@14)、超级用户 `Apple`、bash 3.2.57。演示/测试统一经 env 传入 `PG_BIN=/opt/homebrew/opt/postgresql@14/bin PG_USER=Apple`。 |
| 完整复跑(RF3) | 2026-12-25 11:11 真跑:minna_e2e(25 张表,动态清单)→ dump 320683 bytes → 恢复到一次性库 `minna_drill_c_test` → **25/25 表计数全部一致** → 临时库清理复查不存在,RESULT: PASS;恢复库 schema 版本与源库同为 `0015_users_nickname`。逐表结果见 [drill-20261225.md](drill-20261225.md)。 |
| --restore-from 正常路径 | 同一份真实 dump 走 `--restore-from` 入口:预检通过(不误杀有效备份)、恢复 25/25 一致、清理完成,RESULT: PASS。 |
| 损坏备份拒绝(新测试) | `minna-core/tests/scripts/test_backup_drill.py`(subprocess 级):672 字节垃圾文件跑 `--restore-from` → 退出码非 0、stderr 含 `[FAIL] dump integrity check failed (pg_restore -l)`、`minna_drill_corrupt_test` 全程未创建;并断言该文案与用法错误(`Unknown argument`)两类失败可区分。变异检查:去掉预检后损坏用例红在 `[FAIL] pg_restore failed`(阶段 5/7),两段文案可区分;复原后回归绿。 |
| 值守手册纠偏 | `docs/22_值守手册.md` 四处:§6 删除 G-16「失败不落日志」缺口段(已上线:失败重试 3 次并留 ERROR 日志);§2 删除不存在的 `POST /api/v1/admin/alerts/trigger` 段;§2/§4 各补一句 0014 同会话同原因未归档去重说明;§8 固定 14 表清单改为以演练脚本动态清单为准(迁移新增表自动纳入),并给出脚本一键跑法与 `--restore-from` 用法。 |
| 提交号 | feat：7e77446（分支 feat/m1-day5-c，并入 feat/m1-day5-ops-eval=9ffbb8a）；docs：`待回填`（手册四处纠偏随本批文档提交） |

**没做的已知问题**:①默认 `PG_BIN`/`PG_USER` 常量仍是 16/postgres 未改——属主环境各异,统一走 env 覆盖,如需改默认值待负责人裁决;②「恢复后应用能连上」的应用级冒烟仍是生产演练步骤(见手册第 8 节),本批未做;③备份归档策略、PITR/WAL 维持原状(前次记录已注明,待运维裁决);④值守五步的真机人工复验登记 ACC-M15-01(docs/07 v19)待验。

**证据（2026-12-25 补）**:`docs/reports/milestone-1/features/_day5-evidence/` 的 `D-F24-1` 键——对改前 6440dfb(脚本无 `--restore-from`,Unknown argument 退出)与改后 9ffbb8a(672 字节垃圾文件被 `pg_restore -l` 预检在建临时库前拒绝、`[FAIL]` 完整性文案、无残留库、与用法错误两类文案互不混入)各真跑一次 subprocess,改后观测值与 `tests/scripts/test_backup_drill.py` 断言逐条核对;对比卡在 `f24-备份恢复演练/{before,after}/D-F24-1_*.png`。规格半边:`specs/ops-duty/`(新建,AC-OD-01)。
