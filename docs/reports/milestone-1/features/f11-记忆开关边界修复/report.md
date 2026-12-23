# F11 · 记忆开关边界修复（D-F11-1 关闭期补提交 / D-F11-4 并发无锁 / D-F11-5 宽松布尔）

## 一句话效果

家长关掉长期记忆后，关闭期间结束的会话永远不会被补进长期记忆（重开开关也不补；重开之后才结束的会话仍走「漏提交安全网」正常补提交），关开关与会话结束并发不再留下待处理任务，开关接口只接受真正的布尔值——「明明关了还被记」的三条路全部堵死。

## 改前

- **D-F11-5**：`PUT /api/v1/memory/setting` 用宽松布尔，`"false"`、`"0"`、`0`、`"off"` 都被当成 `False` 写进库并返回 200——写入值可以是任意东西。
- **D-F11-1**：开关关着时结束会话什么都不记，但后台「漏提交安全网」（补提交）的筛选条件恰好是「没有任何提交任务的已结束会话」——家长一重开开关，关闭期间结束的会话被当成漏提交，整批补进长期记忆。
- **D-F11-4**：关开关和结束会话并发无锁：结束流程先读开关（读到 ON）、后插任务，中间有人关开关时取消扑空，结束后留下一条 `pending` 任务——家长明明关了还是被记。
- 清单把「家长关闭开关→结束一段会话→不入长期记忆」标成「已覆盖」，指向的 `test_g18_return_greeting_stops_when_parent_switch_off` 全程没结束过会话、只验证回访话术——进度信号是假的（本批补了真正走完流程的测试，并在 known-issues 口径节如实登记）。

改前卡（BASE=24c9a80 真实运行采集，`_day3-evidence/capture.py`）：

![D-F11-5 改前：PUT "false" 返回 200 且写入](before/D-F11-5_put_accepts_non_boolean.png)

![D-F11-1 改前：重开后关闭期会话被补提交](before/D-F11-1_reopen_backfills_closed_period_session.png)

![D-F11-4 改前：并发结束后留下 pending 任务](before/D-F11-4_switch_off_finish_race_leaves_pending_job.png)

## 改后

- **D-F11-5**：请求字段改 `StrictBool`，只有真正的 JSON 布尔被接受；六个非法入参（`"false"`/`"0"`/`0`/`"off"`/`null`/缺字段）一律 422，且回读证实存量值原样不动。
- **D-F11-1**：新表 `parent_memory_off_periods`（迁移 `0011`，只加不改，随用户删除、带 school 索引）记录每段「关着」的时间段；补提交只挑 `ended_at` 不落在任一 `[off_at, on_at)` 关闭时段里的会话。关闭期结束的永不补；时段之前/两段之间/之后结束的照常补——安全网语义原样保留（测试带对照组）。
- **D-F11-4**：`set_memory_enabled` 与 `enqueue_commit` 都以 per-parent advisory lock（`pg_advisory_xact_lock(hashtext('memory_switch:<user_id>'))`）作为事务第一条语句，两个操作只能串行，任一顺序下「关了」的家长都不留 active 任务。
- 开关关闭仍即时取消该家长已有的待处理任务；`parent_memory_off_periods` 已进 `BUSINESS_TABLES` 与 `PURGE_TABLES`，随用户删除。

改后卡（本分支同一套场景真实运行）：

![D-F11-5 改后：PUT "false" 返回 422 且原值保留](after/D-F11-5_put_accepts_non_boolean.png)

![D-F11-1 改后：重开不补提交、对照会话照常补](after/D-F11-1_reopen_backfills_closed_period_session.png)

![D-F11-4 改后：并发串行化、无 active 任务](after/D-F11-4_switch_off_finish_race_leaves_pending_job.png)

## 怎么验证的

**本功能新增/补齐的测试**（层：minna-core 域单测，真库 `minna_test`）：

| 缺陷 | 测试 | 层 |
|---|---|---|
| D-F11-5 | `test_put_rejects_non_boolean`（6 参数）+ 守卫 `test_put_rejected_truthy_string_keeps_stored_false`（2 参数） | unit(minna-core) |
| 清单「已覆盖」补测（P1） | `test_finish_while_switch_off_leaves_no_commit_job`（真正提交、真正结束、再查任务表） | unit(minna-core) |
| D-F11-1 | `test_reopen_does_not_backfill_closed_period_sessions`、`test_off_period_boundaries_decide_backfill_eligibility`（双时段边界，含「重开后才结束仍补提交」对照） | unit(minna-core) |
| D-F11-4 | `test_concurrent_switch_off_and_finish_leaves_no_pending_job`（栅栏把两操作卡在出事时间点，不靠概率） | unit(minna-core) |
| 钉生产行 | `test_repeated_switch_off_keeps_periods_non_overlapping`、`test_open_period_still_excludes_when_the_switch_row_is_gone`、`test_purge_removes_the_parent_memory_off_periods` | unit(minna-core) |

**变异检查**（每条：改坏生产代码→测试红→复原→复绿）：

- D-F11-5：`StrictBool` 退回宽松 `bool` → `test_put_rejects_non_boolean` 4 参数红（`assert 200 == 422`）；守卫测试也红（`"true"`/`1` 把存量 False 翻回 ON）→ 复原 12 passed。
- D-F11-1(a)：`enqueue_ended_sessions` 去掉 `NOT EXISTS` 子查询 → reopen 红（`assert 1 == 0`）+ boundaries 红（`assert 5 == 3`，两条关闭期会话被补）→ 复原 3 passed。
- D-F11-1(b)：`enqueue_commit` 注释掉家长开关守卫 → `test_finish_while_switch_off_leaves_no_commit_job` 红（任务表 `['pending']`）→ 复原。
- D-F11-1 钉：(d) 关闭悬挂段的 UPDATE 只跑「开」路径 → `test_repeated_switch_off…` 红；(e) 去掉 `p.on_at IS NULL` 分支 → `test_open_period_still_excludes…` 红（`assert 1 == 0`）；(f) `purge_user_rows` 去掉 period 删除 → `test_purge_removes…` 红 → 各自复原复绿。
- D-F11-4：`set_memory_enabled` 去掉锁调用 → 并发用例红（active `assert 1 == 0`）；补做 `enqueue_commit` 去掉锁调用 → 同红 → 复原，复原后 15 连跑稳定（诊断证实改后开关侧真的阻塞在 advisory 锁上）。

**回归**（Task 15 收口时重跑）：

- 全量闸门（仓库根 `MINNA_DATABASE_URL=…minna_test ./scripts/ci.sh --full`，2026-12-23）：**exit 0，`=== CI gate: ALL GREEN ===`**——脚本 `set -euo pipefail` 任何一步红即中断，走到 ALL GREEN 即全部步骤绿（Go 引擎 vet+race、引擎单测、voice-agent、前端 type-check+vitest+build、跨服务契约、docs 索引、spec 矩阵、minna-core 全量域套件）；捕获的尾段逐行：域套件 security 步 `112 passed`、scripts 步 `30 passed`。minna-core 自 Task 10 的逐行计数（全量 869 passed / 5 skipped / 0 failed）之后零改动，本次闸内域套件重跑绿。
- 清单 10 条「已覆盖」用例聚焦重跑（映射 7 个测试函数）：`7 passed, 45 deselected in 1.11s`，逐行见下表。
- 清单 F11 的 4 条「已覆盖」行逐条重跑（映射 3 个测试函数，见下表）全部 PASS：

| 清单行（Given→When→Then） | 测试 | 结果 |
|---|---|---|
| 开关默认（缺行=开）→读取设置→enabled=true | `test_get_setting_defaults_on_and_reports_deployment_switch` | PASS |
| 家长关闭开关→结束一段会话→不入长期记忆 | `test_g18_return_greeting_stops_when_parent_switch_off`（该行原标「已覆盖」不实：此测试只验证回访话术；真正走完流程的补测 `test_finish_while_switch_off_leaves_no_commit_job` 同样 PASS） | PASS |
| 开关已关闭→新会话开场→回访话术不提已存计划 | `test_g18_return_greeting_stops_when_parent_switch_off`（1 个函数覆盖清单 2 行） | PASS |
| 开关已关闭→重新打开后新会话→回访话术恢复 | `test_put_persists_the_choice` | PASS |

- e2e 回归三件套（`wp6-ai-badge` + `wp6-account-data` + `wp6-data-requests`）：**12 passed (25.9s)**——本功能占其中 1 例：`wp6-account-data` 的「记忆开关读、翻、持久化」用例；该 spec 共 4 例，其余 3 例（删除/防重用例、账号页入口、学校汇总）分别记在 F14、wp6.1、F26 名下。

## 提交号

`03e9e30`（D-F11-5）、`e961925`（D-F11-1）、`a2a175c`（D-F11-4）、`73fc899`（评审跟进：off_periods 补 school 索引、删死封装）；规格/证据共用 `61386df`、`6839787`、`49c754f`

## 没做的已知问题

- **KI-8**：保留期清扫会误删「长得像 OFF 家长」的 `parent_memory_settings` 行 → 悬挂 open period（fail-safe 方向，不会多记；清扫默认关）。
- **KI-9**：迁移前的关闭期无记录——上线后 7 天回看窗内、结束时间落在「迁移前关闭期」的会话会被补提交一次（一次性窗口，部署说明提示即可）。
- **KI-12③**：关闭期间「没结束」的会话（家长聊完没点结束），重开后被空闲触发（2 小时闲置）收尾、`ended_at` 落在重开之后 → off 过滤放行且开关已是 ON，整场经补提交入库——本批 D-F11-1 的修复按 `ended_at` 判定，覆盖不到「开始于关闭期内」的会话；与 KI-8/KI-9 的 fail-safe 方向不同，这条会多记（关闭期内的原话入库），需要 Leader 先定口径（`session_center/service.py:76-86`、`memory_commit/service.py:602-610`）。
- **KI-14(2)**：`enqueue_commit` 持池内连接等 per-parent advisory 锁、未配 `lock_timeout`；持锁事务本身短，极端竞争下连接池占用被放大。
- **真机待验（人工验收 ACC-M7-03）**：家长在通话中切后台再回来，开关状态与回访话术一致——浏览器里无法如实模拟「切后台」，这条留真机，不冒充。
