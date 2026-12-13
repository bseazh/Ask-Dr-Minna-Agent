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
