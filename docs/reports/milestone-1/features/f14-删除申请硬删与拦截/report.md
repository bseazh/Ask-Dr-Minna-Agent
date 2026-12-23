# F14 · 删除申请硬删与拦截（C-3 执行删除 / D-F14-1 并发防重 / D-F14-2 受理后拦截）

## 一句话效果

删除申请一经受理，家长立刻被拦在所有接口外（401 `ACCOUNT_DELETING`）；运营必须在新上线的后台「数据申请」页点「执行删除」、弹窗二次确认后才真正删——删到墓碑（旧 token、引擎校验、验证码登录三条路全拒），审计记下是哪位运营执行的；并发同类型申请靠数据库唯一索引只成一条。

## 改前

- **C-3 口径是「受理即自动清理」**：运营受理后后台任务 30 秒内自动删，没有任何人再确认；清理只删对话类数据，账号行仍是正常状态、旧 token 继续可用；验证码登录不看账号状态，账号行没了还会自动重建；这条路径也从不给上游长期记忆排删除。
- **后台没有处理申请的页面**：受理只能调接口，无人复核、无人确认。
- **D-F14-2**：受理后到执行前，家长仍能登录并发消息（鉴权只看账号状态和 token 水位，不看有没有删除申请）。
- **D-F14-1**：同类型申请防重是「先查后插」、无唯一索引，并发双提交绕过 409，库里出现两条 open 申请。

改前卡与截图（BASE=24c9a80 两套真实栈采集）：

![C-3 改前：接口不存在、受理后自动清、账号行 active](before/C-3_execute_delete_confirmation_tombstone.png)

![D-F14-1 改前：并发双提交成两条](before/D-F14-1_concurrent_same_type_double_submit.png)

![D-F14-2 改前：受理后家长照常可用](before/D-F14-2_accepted_delete_parent_still_active.png)

![改前后台没有「数据申请」入口](before/c3-admin-no-data-requests-entry.png)

![改前受理后家长页照常渲染](before/df14-2-parent-page-still-loads.png)

## 改后

- **C-3 执行删除**：`POST /api/v1/admin/requests/{id}/execute`（仅 OPS）。服务端二次确认闸：`confirm` 缺失/非布尔 → 422（StrictBool），`confirm=false` → 409 `CONFIRM_REQUIRED` 且数据原样不动。执行 = 单事务 `SELECT … FOR UPDATE` 锁申请行 + 排队上游长期记忆删除 + `purge_user_rows` + 清凭证文件 + 墓碑（`users.status='deleted'`、同意版本置空、token 水位吊销全部旧 token）+ 申请置 `purged` + 审计（`actor_id`=执行运营、`confirmed=true`）；并发第二次 execute 读到 `purged` → 409（single-shot、重试安全）。
- **旧路径下线**：「受理后由后台任务自动清理」随 C-3 退役（`fetch_accepted_delete_requests` / `pending_parent_delete_count` / `mark_parent_request_purged` 与 worker 两行消费一并删除）；撤回同意路径一字未动。执行删除是唯一 accepted→purged 转移。
- **D-F14-2**：申请受理（或已执行）后，家长全部业务接口 401 `ACCOUNT_DELETING`/`ACCOUNT_DELETED`，引擎内部校验接口 401，OTP 登录 403；「只提交未受理」与「只受理导出」的家长不受影响（对照组进测试）。迁移 `0013` 给 `deletion_requests(user_id)` 补索引（拦截检查在每个已鉴权请求上跑）。
- **D-F14-1**：迁移 `0012` 部分唯一索引（`trigger='parent_request'` 且 open 状态下同家长同类型只允许一行），并发双提交 = 一个 201 + 一个 409、库里恰好一行；撤回同意路径不在约束内，完成后可重新提交。
- **后台「数据申请」页** `/admin/requests`：工作列表（KPI/状态筛选/刷新）、受理、执行删除（二次确认弹窗——取消/背景/Esc 都不动数据，唯一发 `confirm:true` 的是弹窗里的「确认执行」）、导出 JSON 下载；用户管理页墓碑行只读展示。

改后卡与截图（本分支真实运行）：

![C-3 改后：确认闸 + 墓碑 + 审计逐项](after/C-3_execute_delete_confirmation_tombstone.png)

![D-F14-1 改后：201+409、库里一行](after/D-F14-1_concurrent_same_type_double_submit.png)

![D-F14-2 改后：受理后三路全拒、对照组不受影响](after/D-F14-2_accepted_delete_parent_still_active.png)

![后台数据申请页与二次确认弹窗](after/c3-admin-requests-confirm-dialog.png)

![受理后家长访问被弹回登录页](after/df14-2-parent-locked-out.png)

## 怎么验证的

**本功能新增/补齐的测试**：

| 缺陷 | 测试 | 层 |
|---|---|---|
| D-F14-1 | `test_concurrent_same_type_requests_yield_one_row`（栅栏卡住「查完未插」，断言 `[201,409]` + 库里一行） | unit(minna-core) |
| D-F14-2 | `test_accepted_delete_blocks_new_writes`（含只提交未受理、只受理导出两个对照组） | unit(minna-core) |
| C-3 | `test_hard_delete_requires_confirm_then_blocks_login`、`test_execute_delete_is_single_shot_and_retry_safe`、`test_execute_delete_queues_upstream_memory_purge` | unit(minna-core) |
| 越权 | `tests/security/test_idor_and_isolation.py` 新增 3 条探针（家长打 worklist/accept/execute 一律 403） | security |
| C-3 前端服务 | `tests/unit/adminRequests.test.ts`（`confirm: true` 不变量） | unit(前端 vitest) |
| C-3 / D-F14-2 e2e | `e2e/wp6-data-requests.spec.ts` 2 例（受理→取消→确认执行→已删除→家长 API 401；受理即锁出、含受理前 200 对照） | e2e |
| D-F14-1 e2e | `e2e/wp6-account-data.spec.ts` 删除用例改 `dblclick()`，断言历史里恰好 1 条「待受理」 | e2e |

**变异检查**（改坏→红→复原→绿）：

- D-F14-1：`alembic downgrade 0011`（掉索引）→ 并发用例红（`[201,201]`，库里两行）→ 重新 `upgrade head` → 全文件 7 passed。迁移首跑还实证了文档承诺的「脏数据大声失败」：库里留有红跑的双行时建索引直接报 UniqueViolation 回滚。
- D-F14-2：`get_current_actor`、`verify_parent_token`、`login_with_phone` 三处拦截分别注释 → 各自红（`200 == 401` / `200 == 401` / `200 == 403`）→ 复原各绿（业务 API 鉴权、引擎校验、OTP 登录三条通道逐一有主）。
- C-3(a)：execute 路由去掉 `confirm=false → 409` 分支 → 不带确认的请求直接把删除执行掉（`assert (200 == 409)`）红；(b) 去掉 `users.status='deleted'` → `assert 'active' == 'deleted'` 红；(c) 去掉上游排队 → `assert ([])` 红 → 各自复原复绿。
- C-3 前端：`executeDataRequest` 硬编码 `confirm:false` → vitest 红（`{ confirm: false }` ≠ `{ confirm: true }`）→ 复原全量 86 passed。
- C-3 e2e：弹窗确认按钮提前 `return`（开了弹窗但不发请求）→ e2e 红（状态停在「已受理」）→ 复原 6 passed。

**回归**（Task 15 收口时重跑）：

- 全量闸门（仓库根 `MINNA_DATABASE_URL=…minna_test ./scripts/ci.sh --full`，2026-12-23）：**exit 0，`=== CI gate: ALL GREEN ===`**——脚本 fail-fast（`set -euo pipefail`），任何一步红即中断；全部步骤绿，含 minna-core 全量域套件（捕获尾段：security 步 `112 passed`、scripts 步 `30 passed`；minna-core 自 Task 10 的逐行计数 869 passed / 5 skipped / 0 failed 后零改动，本次闸内重跑绿）。
- 清单 10 条「已覆盖」用例聚焦重跑（映射 7 个测试函数）：`7 passed, 45 deselected in 1.11s`，逐行见下表。
- e2e 回归三件套（`wp6-ai-badge` + `wp6-account-data` + `wp6-data-requests`）：**12 passed (25.9s)**——本功能占其中 3 例：`wp6-data-requests` 的全部 2 例 + `wp6-account-data` 4 例中的删除用例（提交→历史→重复拦截→dblclick 只成一条）；该 spec 其余 3 例分别属 F11（记忆开关）、wp6.1（账号页入口）与 F26（学校汇总）。
- 清单 F14 的 4 条「已覆盖」行逐条重跑（映射 2 个测试函数）全部 PASS：

| 清单行（Given→When→Then） | 测试 | 结果 |
|---|---|---|
| 家长提交删除申请→运营受理→submitted→accepted | `test_delete_request_full_pipeline` | PASS |
| 已有同类型 open 申请→再次提交→409 | `test_delete_request_full_pipeline`（1 个函数覆盖清单 2 行） | PASS |
| 受理后→下载导出→200 且不含手机号/对话正文 | `test_export_payload_is_structure_only_and_gated` | PASS |
| 受理前→下载导出→409 REQUEST_NOT_ACCEPTED | `test_export_payload_is_structure_only_and_gated`（1 个函数覆盖清单 2 行） | PASS |

- e2e 明细：本功能的 3 例（`wp6-data-requests` 2 例 + `wp6-account-data` 删除用例 1 例）全部通过；三件套其余 9 例亦全绿（归属见上行）。

## 提交号

`375a911`（D-F14-1）、`84d290e`（D-F14-2）、`4f2b059`（C-3 后端 + 下线旧路径）、`d606514`（0013 索引）、`7e31f5a`（C-3 前端「数据申请」页）、`b774636`（e2e）；规格/证据共用 `61386df`、`6839787`、`49c754f`

## 没做的已知问题

- **KI-11**：密码登录路径不看删除申请，仍给「已受理删除」的家长签发新 token（第一次调用才死）；墓碑账号密码登录报 403 `ACCOUNT_SUSPENDED` 而非 `ACCOUNT_DELETED`；连带 `LoginPage` 的 `errDeleting`/`errDeleted` 文案分支今天不可达（OTP 标签页已移除）。等 Leader 定拦截位置与错误码。
- **KI-12**：①家长手写的行动计划标题/详情（`action_plans`）入库不脱敏；④18 位订单号仍按长度被当证件/银行卡脱敏；⑥家长没有撤回申请接口、运营没有驳回接口；⑦运营可用 PATCH admin users 把墓碑改回 active。
- **KI-14(3)(4)(7)(8)**：执行删除 `confirm:false` + 不存在的申请 id 返回 409 `CONFIRM_REQUIRED` 而非 404（确认检查先于存在检查，语义=「未执行任何删除」优先）；e2e 数条断言吃默认 5 秒超时（关键断言已钉 15 秒，慢机可能闪红）；用户管理页墓碑行走「非 active 即红」分支，`deleted` 标签渲染成红色、与「已停用」同色（`UsersPage.vue:262`——墓碑行已改只读展示，颜色语义未区分）；`enqueue_purge_jobs_for_user` 先 commit 排队、调用者再开执行事务——两事务之间崩溃留「已排队未删」窗口（重试幂等、最终一致）。
- **KI-15**：`suspended`（停用）家长 OTP 登录照样拿到 token——本批拦截只覆盖删除申请半边，停用半边与 KI-11 一起等口径。
- **KI-13**：后台 `.wb-table` 表格样式在 AdminLayout 的 `<style scoped>` 里，路由子页全部拿不到（既有问题，所有后台表格页同样）。
- **真机待验（人工验收 ACC-M1-11）**：家长连点「提交申请」两次只产生一条——浏览器 dblclick 已模拟通过，真机待验；「受理后家长端全接口被拦」的录屏取证同样留真机。
