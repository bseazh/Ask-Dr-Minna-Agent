# Known Issues（2026-12-22 基线登记）

规则：这里只登记，不修。每条都要有证据位置；修复走独立 intent / 修复批。**禁止把这里的条目当正确行为写进测试预期。**

## 来自本次基线实跑

| # | 严重度 | 现象 | 证据 | 备注 |
|---|---|---|---|---|
| KI-1 | 低 | `catalog.ts toMediaUrl` 的行为与自身 docstring 不符：只给 `/api/` 前缀的链接加 `/business-api` 前缀；裸 `/media/...` 原样返回；已带 `/business-api/` 前缀的会**双重前缀**。 | `tests/unit/catalog.test.ts`（以 KI-1 注释钉住现状） | 种子目录 e2e「zero 404s」通过 → 现网无实伤；修前先确认后端 play-url 实际返回形态 |
| KI-2 | 中 | e2e `wave10:119` / `wave16` 断言通话页状态胶囊时引用 `欢迎词` 状态，该状态已随 2026 清理（spec C6）删除；且两条用例依赖真实引擎（18080）。 | `cv-engine/frontend/e2e/wave10-full-modules.spec.ts:119` | 修法=正则去掉「欢迎词」+ e2e 栈补引擎进程（启动手册待补引擎一步）；在引擎 e2e 可跑前这两条按「环境受限」记录 |
| KI-3 | 低 | `cv-engine/voice-agent` 里裸跑 `pytest` 会拾取上级 `cv-engine/pyproject.toml` 的 `testpaths=["tests"]` → 收集的是推理测试而非 voice-agent 测试（README 的 `.venv/bin/pytest -v` 实际跑错套件）。 | 本基线运行记录（--cov 报 unrecognized arguments + rootdir 显示 cv-engine/pyproject.toml） | 修法（B4 候选）= voice-agent 下加 `pytest.ini`（空 testpaths + asyncio 配置）；显式 `pytest tests` 不受影响 |
| KI-4 | 低 | voice-agent 依赖安装用 pip ≥24 默认 resolver 会 `dependency-resolution-too-deep` 失败，需要 `--use-deprecated=legacy-resolver`。 | 本基线安装日志 | README 安装指引补一句；或后续给 requirements 加下界 |
| KI-5 | 信息 | `docs/08` 仍写 minna_run.py「111 行」，现为 107 行（历史注记）。 | `docs/08_部署与测试入口.md` | 文档漂移，B4 顺手修 |
| KI-6 | 信息 | 根 `AGENTS.md` 写「业务规则按 8 个域分目录」，实际 11 个域。 | `AGENTS.md` vs `minna-core/minna/domains/` | 文档漂移，B4 修 |

## 来自里程碑一边界清单的缺陷种子（31 条，读代码推出、未复现）

出处：飞书 wiki `MUCnw2dAti5wtCkQoemcVa8xnKh`「〇、已发现缺陷」节（只读导入，未逐条验证）。最致命几条：F18 关键词只扫每条消息末 400 字 + 词表缺「自残/不想活」；F22 带分隔符手机号不脱敏 + `put_memory` 绕过 `redact_pii`；F12 对已结束会话 tick/resume 非法跃迁；F09 直接说《书名》两道门放行（`test_brain_leak_redline.py:254` 空断言）。**处理原则：谁动那个模块，谁先用失败测试复现（RED），再修（GREEN）——不在本批动。**
**已修（2026-12-23，TDD）**：F09 三条（D-F09-1 裸书名两道门、D-F09-3 短 slug、D-F09-5 晚到 citations 回填）已按清单测试名落成 RED→GREEN，见 `specs/brain` 与 `specs/voice-trunk` 矩阵。其余 28 条仍未复现。

## 本次已修复（不属于遗留，记录备查）

- 清理分支 B3 误删 `cv-engine/frontend/package-lock.json` → commit `e704722` 恢复并 `npm ci` 验证。
- 清理 B3 重写 `sessionLaunchState.ts` 时丢失 `loadSessionLaunchState` 的 `avatar_enabled` 回读 → 新单测当场抓住，B2 已修复（保留原行为）。

## 口径变更带来的范围扩大（2026-12-23，D-F22-3）

原 P9 口径明确把「从对话提炼出的内容」排除在「原话」红线之外：`docs/plans/milestone-1-alignment/plan.md` 第 257 行写明「从对话提炼出的内容（记忆、总结、告警证据）走别的表，不在『原话』范围里」。飞书边界清单 Day 3（`docs/requirements/sources/milestone-1-boundary-checklist.md:61、263`）的 **D-F22-3 现要求 `put_memory` 写入的 facts/summary 先过 `redact_pii`**——这是相对原 P9 的口径扩大，不是原实现漏做；Task 6（分支 `feat/m1-day3-memory-privacy`）按新口径实现：`session_center.service.put_memory` 对 `facts` 过 `redact_pii_deep`（递归、键不动、非字符串原样保留）、`summary` 过 `redact_pii` 后再截断 1000 字，直接调用与内部路由 `PUT /api/v1/internal/sessions/{id}/memory` 两条路都覆盖（测试 `tests/security/test_transcript_masking.py::test_put_memory_redacts_facts_and_summary`、`::test_internal_memory_write_endpoint_is_redacted`）。本次扩大只到 `put_memory` 为止：其余「提炼后入库」的内容（告警证据中继、`action_plans` 家长手写标题/详情——后者即周三问题清单 P12-①，登记安排在 Task 13）仍按原 P9 口径不脱敏，动它们需先定口径。

同属「清单的说法与事实不符」一类（周三问题清单 P1）：边界清单 F11 的「关闭开关→结束会话→不入记忆」一行标着「已覆盖」，其指向的 `test_g18_return_greeting_stops_when_parent_switch_off` 全程没有结束任何会话、只验证了回访话术——从未测到所声称的口径。Task 2（分支 `feat/m1-day3-memory-privacy`）补了真正走完「提交→结束→查任务表」的 `test_finish_while_switch_off_leaves_no_commit_job`，矩阵现已如实登记（specs/auth-consent AC-AU-07）。

## 受理后拦截（D-F14-2）导致的既有测试预期更新（2026-12-23，Task 9）

C-3 裁决 R5（删除申请受理后家长全部接口 401 `ACCOUNT_DELETING`、OTP 登录 403、仅提交未受理与导出不受影响）使 `tests/domains/test_parent_requests.py::test_delete_request_full_pipeline` 的两处探针不再成立，Task 9（分支 `feat/m1-day3-memory-privacy`）按新口径做了最小更新，此处登记，不属静默改预期：

1. 「非运营不能受理」的 403 探针原放在 ops 受理**之后**——受理后家长 token 已被 D-F14-2 锁死，该请求如今先得到 401，403 的角色检查根本到不了。探针移到受理**之前**（申请仍为 submitted、家长未被拦截），断言保持 `== 403` 不变。
2. 第 5 步「删除完成后家长还能提交导出申请(201)」与 D-F14-2 相反（计划头注已预告此条随 C-3 改预期）：受理删除申请的家长从受理那一刻起永久锁出，不能再提交任何申请。导出独立性改用**另一位新家长**验证（受理后的导出永不被 worker 清理）——这一改法即 Task 10 计划中对 `test_delete_request_full_pipeline` 第 5 步的既定改写，Task 10 落地时剩余工作只有第 4 步的 C-3 重述（worker 不再消费 accepted 行、改由运营执行删除）。

既有行为未受影响、无需处理的：`trigger='withdraw_consent'` 的撤回行不触发拦截；`purged` 的父请求行**会**继续拦截（受理→purged→墓碑翻转之间不留窗口），墓碑（`users.status='deleted'` → `ACCOUNT_DELETED`）由 Task 10 写入，Task 9 已实现读取侧。

只登记不修（超出 Task 9 的 Interfaces）：计划 Review Focus 第 4 条说被拦截家长「用密码登录」这条路也要拒（测试归 Task 9/10），但两个任务的 brief 都没把 `admin_users.service.authenticate_password` 列进改动面，`POST /api/v1/auth/password/login` 今天仍会给受理删除的家长签发新 token（该 token 第一次使用时才被 `get_current_actor` 拒掉）。补拦截需要一个 brief 明确授权，因为密码登录是家长与员工共用入口，加检查的位置和错误码要和 R5 对齐后拍板。

## C-3 口径变更：运营执行删除 + 二次确认 + 硬删（2026-12-23，Task 10）

C-3 裁决（R2/R3）使 `tests/domains/test_parent_requests.py::test_delete_request_full_pipeline` 第 4 步预期按新口径重写（第 5 步已于 Task 9 按计划改写）：worker 跑完后申请仍是 `accepted`、计划还在、家长 token 已被拒（401）——**旧的「受理后由后台任务 30 秒内自动清理」已下线**：`fetch_accepted_delete_requests`、`pending_parent_delete_count`、worker `process_pending_once` 里消费 accepted 申请的两行，以及同一条路径的落表函数 `mark_parent_request_purged`（写 purged+审计但 actor_id=None）一并删除；撤回同意路径（`trigger='withdraw_consent'`）一字未动。执行删除现在是唯一从 accepted 到 purged 的转移：`POST /api/v1/admin/requests/{id}/execute`（仅 OPS，`confirm: StrictBool`，缺二次确认 409 `CONFIRM_REQUIRED` 且数据不动），硬删对话数据、落墓碑 `users.status='deleted'`、吊销全部 token、排队上游长期记忆删除（`reason_code='parent_request'`）、审计记录执行运营（actor_id=运营）。执行语义本身是规格要求，不是登记项；登记的是与 brief 的一处偏差：

1. brief 的 `test_hard_delete_requires_confirm_then_blocks_login` 原文断言「受理后家长打 /execute 得 403」，但 D-F14-2 的拦截在 `get_current_actor` 里先于角色检查（Task 9 既定顺序，本文件上一节第 1 条同一事实）：受理后家长的请求先得到 401 `ACCOUNT_DELETING`，403 的角色检查根本到不了；要出 403 就得改检查顺序，会破坏 Task 9 的测试。经确认按实际语义落测试：家长探针改断 401 `ACCOUNT_DELETING`，reviewer 探针保持 403 `FORBIDDEN_ROLE`；另补引擎侧 `POST /api/v1/internal/identity/verify` 在墓碑态同样 401 `ACCOUNT_DELETED` 的探针（跨服务约定：同一条规则两条通道都要有测试）。

## 周三批次延后小项集中登记（2026-12-23，Task 13）

周三批（F11/F14/F22，分支 `feat/m1-day3-memory-privacy`）12 个任务里陆续撞见、按 R12 只登记不修的小项，集中在此；每条写之前都打开文件核对过行号。**仍然禁止把这里的条目当正确行为写进测试预期。**

| # | 严重度 | 现象 | 证据 | 备注 |
|---|---|---|---|---|
| KI-7 | 信息 | `alembic check` 在本分支之前就不干净：`media_catalog_items` 组合索引、`school_invites`、`survey_participations`、`memory_commit_jobs` 的 `uq_memory_commit_jobs_active_session` 四处 drift。本批新增的两个迁移对象（`parent_memory_off_periods` 索引、`uq_deletion_requests_open_parent`）在 diff 里都不出现（drift 中性）。 | `.superpowers/sdd/plan/task-2-report.md:1207`、`task-3-report.md:581`、`task-10-report.md:105` | pre-branch 既有，非本批引入；无任何脚本/测试闸在它上面；修复走独立批 |
| KI-8 | 低 | 保留期清扫会误删「长得像 OFF 家长」的存量 `parent_memory_settings` 行：清扫按 `last_commit_at < cutoff` 挑行删，OFF 家长的 `last_commit_at` 正好停更变陈旧；行删了而 `parent_memory_off_periods` 还挂着 → 家长端读到 ON（缺行=默认开），但关闭期内结束的会话仍被补提交过滤排除在记忆外（fail-safe 方向，不会多记）。清扫默认关（`MINNA_MEMORY_RETENTION_DAYS` 未设置不清任何数据）；open period 本身就是现成的跳过信号。 | `minna-core/minna/domains/memory_commit/service.py:1381-1397` | 修法方向：清扫跳过带 open off_period 的用户，或删除时连 off_periods 一起处理；需先定口径 |
| KI-9 | 信息 | 迁移前的关闭期无记录：`parent_memory_off_periods` 从部署时刻才开始记。上线后 7 天回看窗内、结束时间落在「迁移前关闭期」的会话会被补提交一次（一次性窗口）。 | `minna-core/minna/domains/memory_commit/service.py:124`（`ENDED_LOOKBACK_DAYS = 7`）、`598-610`（off 过滤只认表数据） | 部署说明提示即可，无需代码 |
| KI-10 | 低 | 脱敏规则已知边界（2026-12-23 对 `redact_pii` 实测核实）：12–15 位与 20 位以上数字串原样保留（R6 设计如此——规则只覆盖 11 位手机/16–19 位卡/18 位证件/固话）；带空格分组的卡号只脱敏前 8 位（前两组）、尾部泄漏（`6222 0212 3456 7890` → `[已脱敏] 3456 7890`）；双分隔符（`+86  138 1234 5678`）国家前缀漏出（主体仍脱敏）；3-4-5 分组（`138 123 45678`）整体不脱敏；裸 8 位香港号码（不带 +852）与学号不可区分、一律不脱敏；反向误伤：8 位且 6/28/29 开头的号码被当澳门手机/固话脱敏（`91234567` 原样、`61234567`/`28123456` 被脱敏）。 | `minna-core/minna/shared/privacy.py:44-53`（规则表）；实测记录见 `.superpowers/sdd/plan/task-13-report.md` | 改任何一条都要先过两组对照测试（`test_long_digit_ids_not_false_positive` + `test_sensitive_numbers_stay_masked_without_long_digits` 必须同时绿） |
| KI-11 | 低 | 密码登录路径的 D-F14-2 补漏（承接上方 Task 9 节末段的登记）：`authenticate_password` 不看删除申请，仍给「已受理删除」的家长签发新 token（第一次调用才死）；墓碑账号密码登录得到 403 `ACCOUNT_SUSPENDED` 而非 `ACCOUNT_DELETED`。连带前端：`LoginPage.vue` 的 `errDeleting`/`errDeleted` 文案分支今天不可达（OTP 标签页在本批之前已移除，密码登录路径不发这两个错误码）。 | `minna-core/minna/domains/admin_users/service.py:512-566`；`cv-engine/frontend/src/pages/parent/LoginPage.vue:92-96`；文案 `cv-engine/frontend/src/i18n/messages.ts:90-91、1275-1276、2461-2462` | 补拦截需 Leader 先拍板位置与错误码（密码登录是家长与员工共用入口） |
| KI-12 | 信息 | 周三问题清单 P12 的五条登记（⑧已随 Task 6 修复不再登记）：①家长手写的行动计划标题/详情（`action_plans`）入库不脱敏（`minna-core/minna/domains/plans_reports/service.py:70-84`，title/detail 原样入库）；③开关关闭期间「没结束」的会话，重开后被空闲触发（2 小时闲置）收尾、`ended_at` 落在重开之后 → off 过滤放行且开关已 ON，整场经补提交入库（`minna-core/minna/domains/session_center/service.py:76-86` + `memory_commit/service.py:602-610`）；④18 位订单号仍按长度被当身份证/银行卡脱敏（`minna-core/minna/shared/privacy.py:50-53`）；⑥家长没有撤回申请接口、运营没有驳回接口（路由只有 submit/list/accept/execute，`minna-core/minna/domains/parent_requests/router.py:72-178`）；⑦运营可用 PATCH admin users 把 `status='deleted'` 墓碑改回 active（`minna-core/minna/domains/admin_users/router.py:175-180`）。 | 见各条内 | 每条都要 Leader 先定口径；②不在本批登记清单（其「删除申请」半边已随 D-F14-2 收口——OTP 登录现在查 `deletion_block_reason`，`minna-core/minna/domains/auth_consent/service.py:379-383`）、⑤并入 KI-10，故不单列 |
| KI-13 | 低 | 后台 scoped-CSS 样性：`AdminLayout.vue` 的 `.wb-table` 表格样式写在 `<style scoped>` 内，scoped 属性选择器只命中本组件节点，路由子页面（全部后台页）一个类都拿不到——后台所有表格页都没吃到这套表格样式。既有问题，非本批引入。 | `cv-engine/frontend/src/components/admin/AdminLayout.vue:169`（scoped）、`360-386`（.wb-table 规则） | 修法：样式移全局或子页面各自带样式；纯前端改造 |
| KI-14 | 低 | 终审 triage 九小项（逐条核过位置，都不修只登记）：(1) `tests/domains/test_school_id_indexes.py:4、20` 测试名与 docstring 还写 19 张表，集合已是 20（`EXPECTED_INDEX_COUNT = 20`）——纯改名遗留；(2) `enqueue_commit` 持有池内连接等 per-parent advisory 锁（`pg_advisory_xact_lock` 未配 lock_timeout），持锁事务本身短，极端竞争下连接池占用被放大（`minna-core/minna/domains/memory_commit/service.py:194、386-395`）；(3) 执行删除 `confirm:false` + 不存在的申请 id 返回 409 `CONFIRM_REQUIRED` 而非 404——确认检查先于存在检查（`minna-core/minna/domains/parent_requests/router.py:151-157`，语义=「未执行任何删除」优先，可接受但要知道）；(4) `e2e/wp6-data-requests.spec.ts` 数条断言吃默认 5 秒超时（`:46、:48、:53、:57、:58`），同文件关键断言钉了 15 秒（`:45、:65、:108`）——慢机可能闪红；(5) vitest `BARE_KEY = /^[a-z]+\.[a-zA-Z.]+$/` 首尾锚定，嵌在句子中间的裸 key 逃过检查（`cv-engine/frontend/tests/unit/aiBadgeMessages.test.ts:7、19`）；(6) zh-TW「文件/檔案」用词不统一：后台知识库页与本批新增的执行删除提示用「文件」，家长端其余用「檔案」（`cv-engine/frontend/src/i18n/messages.ts:3307`、`3114`）；(7) UsersPage 墓碑行走「非 active 即红」分支，`deleted` 标签渲染成红色（`cv-engine/frontend/src/pages/admin/UsersPage.vue:262`）；(8) `enqueue_purge_jobs_for_user` 先 commit 排队结果、调用者再开最终执行事务——两事务之间崩溃会留下「purge 已排队、本地未删」窗口，重试幂等、最终一致（`minna-core/minna/domains/memory_commit/service.py:1227` + `minna-core/minna/domains/parent_requests/service.py:269-325`）；(9) `redact_pii(summary)[:1000]` 在第 1000 字符截断可能把一个词切成两半（化妆级，`minna-core/minna/domains/session_center/service.py:337`）。 | 见各条内 | 修哪个都走独立 intent，不与本批任何功能绑定 |
| KI-15 | 低 | P12-② 的「停用」半边（KI-12 备注只收口了「删除申请」半边）：验证码登录不看账号状态，`status='suspended'` 的家长 OTP 登录照样拿到 token（`login_with_phone` 只拦删除申请/墓碑与非家长角色，`deletion_block_reason` 对 `suspended` 返回 None），直到第一次调用业务接口才被鉴权挡下。`docs/07_验收对照表.md` ACC-M1-11 提到的「受理后家长端全接口被拦」只覆盖删除申请路径。 | `minna-core/minna/shared/identity.py:40-62`（`deletion_block_reason` 只认 `deleted` 与删除申请）、`minna-core/minna/domains/auth_consent/service.py:379-383`（OTP 登录签发 token 前不查 `users.status` 的其余取值） | 与 KI-11（密码登录路径同款补漏）一起，等 Leader 定拦截位置与错误码后统一修 |

## 终审延后小项集中登记（2026-12-23，分支终审 fold-in）

分支 `feat/m1-day3-memory-privacy` 终审（verdict：可合并，零 Critical/Important）遗留的四条 + 两条先前批次延后项，按终审要求补登台账；每条写之前都打开文件核对过行号（与 brief 给的行号有三处漂移，已按实际修正）。**仍然禁止把这里的条目当正确行为写进测试预期。**

| # | 严重度 | 现象 | 证据 | 备注 |
|---|---|---|---|---|
| KI-16 | 低 | `/admin/requests` 执行删除二次确认弹窗无焦点陷阱/初始焦点：`role="dialog" aria-modal="true"` 但键盘 Tab 可移出弹窗、打开时也不自动聚焦取消/确认按钮。缓解：Esc 与点击遮罩均可关闭，且执行有服务端 409（缺二次确认）/403（角色不符）兜底，危害有限。 | `cv-engine/frontend/src/pages/admin/DataRequestsPage.vue:295-326`（弹窗块；`aria-modal` 在 :299） | 纯前端 a11y；修法=开弹窗聚焦取消按钮 + Tab 循环困在弹窗内 |
| KI-17 | 低 | DataRequestsPage 刷新竞态：`act()`/`confirmExecute` 成功后的 `await refresh()` 若撞上一次进行中的 refresh，会被 `refresh()` 开头的重入守卫直接吞掉（亚秒窗口），列表保持旧数据，需手动再刷一次才看到动作结果。 | `cv-engine/frontend/src/pages/admin/DataRequestsPage.vue:89`（`if (loading.value) return` 守卫）、`:116`（act 调用点）、`:155`（confirmExecute 调用点） | 自愈类 UI 竞态；修法=排队一次刷新或把吞掉改为合并标记 |
| KI-18 | 中 | `db/session.py` 的开发库兜底是根隐患：`MINNA_DATABASE_URL` 未设置时 `get_engine()`/`get_session_factory()` 默认连 `minna_dev`，框架层无任何守卫；本批证据脚本（capture.py/shots.py）各自加了白名单守卫，但任何新脚本都必须自带守卫，漏写即静默连 dev 库。 | `minna-core/minna/db/session.py:20`（`DEFAULT_SYNC_URL` 指向 `minna_dev`）、`:25`（`database_url()` 环境变量兜底）、`:31-33`（`get_engine()`） | pre-existing，非本批引入；修法方向=框架层在无显式 URL 时拒绝连 dev 库（或仅测试进程放行），动前先盘点依赖该兜底的入口 |
| KI-19 | 信息 | 全量域测试尾部有 4 条 `StarletteDeprecationWarning`，全部来自 `tests/domains/test_seed_rich_media.py` 的 `TestClient` `timeout` 参数用法——Task 1 基线即存在，与本分支无关；登记以免每次全量跑都被问。 | `minna-core/tests/domains/test_seed_rich_media.py:53、90`（`TestClient(create_app())`）；Task 1 记录 `.superpowers/sdd/plan/task-1-report.md:192` | starlette 升级时顺手改；不阻塞任何闸 |
| KI-20 | 低 | 后台删除申请端点不按 school_id 过滤：新 `/execute` 与既有 `/accept`、列表都只查角色（OPS），不校验申请所属学校。单校试点下与既有后台行为一致（全部后台端点同款），多校时这是最破坏性的后台端点（跨校硬删对话数据），需要一行 school 校验。 | `minna-core/minna/domains/parent_requests/router.py:105-175`（list :110-116 / accept :124-135 / execute :144-175，均只 `require_roles(UserRole.OPS)`） | 多校化前置项；修法=按 `actor.school_id` 校验申请行，连带盘点其余 admin 路由 |
| KI-21 | 低 | `deletion_block_reason` 每请求多两次查询：`get_current_actor`/`verify_parent_token` 都已通过 `lookup_user` 持有用户行，函数内部又 `session.get(User, user_id)` 重查同一条主键；0013 索引已兜住 DeletionRequest 查询，剩余开销为每次请求两条用户主键查询（其一冗余）。 | `minna-core/minna/shared/identity.py:40-71`（重查在 :58）；调用点 `minna-core/minna/shared/deps.py:44、50`、`minna-core/minna/domains/auth_consent/service.py:234、239` | 纯性能；修法=传入已加载的用户 status，或一次查询同时返回 status 与删除申请有无 |

## 周四批次只登记不修（2026-12-24，Task 14 · feat/m1-day4-risk-pilot-language）

审计（`docs/reports/sdd-tdd/audit-day4-f18-f19-f12-20261223.md`）N 项里 N1/N3/N13/N4 与 N8 已随本批修复（N8=无令牌静默 return → 现在 ERROR 可见，`test_missing_internal_token_is_logged_not_silent`），不再登记；其余逐条核对过行号（审计给的行号基于 76930f6，漂移处按当前 HEAD 修正）。**仍然禁止把这里的条目当正确行为写进测试预期。**

| # | 严重度 | 现象 | 证据 | 备注 |
|---|---|---|---|---|
| KI-22 | 中 | 持久化告警发件箱缺位：brain 按设计无库（D-21），进程崩溃/重启会丢掉在途的上报重试，当前只有进程内 3 次重试（2s/8s）兜底；补发件箱要么给 brain 开 DB 例外、要么走 core 侧失败回报，需 Leader 架构裁决。 | `minna/brain/app.py:489-497`（代码内已按 REGISTERED KNOWN ISSUE 注明）、`ALERT_REPORT_ATTEMPTS = 3` 在 :499 | 部署形态（腾讯云 phone 宿主无 DB env）也是约束；动前先定架构 |
| KI-23 | 低 | survey 报名窗口门仍按裸 UTC 判「今天」（pilot 门 12-24 已改 +08）：UTC 16:00–24:00 之间两道门对同一学校相差一个校历日，问卷码发放日可能与通话准入日错一天（12-24 pilot 改 +08 前实测过该分歧 live red）。 | `minna-core/minna/domains/survey_eval/service.py:70-71`（`_utcnow().date()`） | 对齐到 +08 与 Friday D-PRE 范围一起做，避免两次动同一段 |
| KI-24 | 低 | 否定守卫只看「想死」紧邻前一个字符（单字符 lookbehind）：否定词隔字或换词（「从没想死」「不存心想死」）不被豁免，仍进紧急门；此时全靠语义判定兜底，而判定超时/未启用按高风险 fail-closed——比喻句可能在判定不可用时得到紧急话术+上报。 | `minna/brain/guideline_router.py:909`（`(?<![不别])想死`）、`minna/brain/app.py:852`（fail-closed 分支） | 语义门是双保险的第二层；放宽豁免需先定口径（哪些否定词、多远距离） |
| KI-25 | 低 | 英文词表两处过匹配：`hurt myself` 命中过去时（"I hurt myself last year"）；`end my life` 是子串命中（引述/转述他人原话同样命中）——两者都会先进关键词屏、再交语义判定，判定不可用时 fail-closed 出紧急话术。 | `minna/brain/guideline_router.py:910`（`hurt myself|self-harm|end my life`） | 英文否定/时态守卫留待口径；当前方向安全（宁可误报） |
| KI-26 | 低 | 语义判定 system prompt 是中文、家长原文可能是 en/yue：跨语言判定的准确性未做 live-model 探针（RT7 人工验收项），歧义一律 fail-closed（方向安全，但 en/yue 家长可能被误拦出紧急话术）。 | `minna/brain/guideline_router.py:927-936`（中文 system prompt）、`:939-985`（judge 主体） | 真机/live 探针随部署验收（见 docs/07 ACC-M10-03） |
| KI-27 | 信息 | 判定文本窗：命中时视图=首个关键词 ±300 字，无命中兜底窗=头部 `EMERGENCY_RISK_MAX_CHARS=600`；「门与判定看同一段文本」的契约靠 `app.py` 两处都传未截断的 `user_full` 维持——换人改动入口时容易只改一处，`judge_emergency_risk` docstring 值得把这条契约写明。 | `minna/brain/guideline_router.py:918-920`（窗口常量）、`minna/brain/app.py:839-840、852`（两处都传 `user_full`） | 文档候选项；已有 `test_semantic_gate_judge_view_windows_around_the_keyword_hit` 钉窗口行为 |
| KI-28 | 低 | N2：队列晋升复过试点门时 `fetch_session_owner` 查不到 owner 行则整道门被跳过、队列头直接晋升（owner 行消失的瞬间门失效）。审计行号 ：189-194 已漂移。 | `minna/domains/sessions_ledger/router.py:214-218`（`if owner is not None:` 才过门） | 修法方向=owner 查不到时保守不晋升；需定口径（行删除是合法瞬时态还是异常） |
| KI-29 | 低 | N5：内部告警 `school_id` 双错值并存——请求模型默认 `"sz_pilot"`（不传就落到深圳试点），brain 侧引擎中继不带 `X-School-Id` 头时传 `""`；告警可能按错误学校归档。 | `minna/domains/safety_admin/router.py:51`（默认值）、`minna/brain/app.py:826`（`request.headers.get('x-school-id','')`） | 修法=去掉默认值改必填校验 + 引擎链路带头；与 N6/KI-30 同文件顺手修 |
| KI-30 | 低 | N6：紧急短路无视 `stream:false`，一律回 SSE 流（对答路径的三处 `stream is False` 分支与 summary 出口都守约）；非流式客户端命中关键词时拿到错误契约的响应。 | `minna/brain/app.py:857`（无条件 `_sse_answer_stream`）；对答分支在 :950/:961/:970、summary 出口 :1404 | 修法=紧急分支同样按 `stream` 分叉；小改但要补两条契约测试 |
| KI-31 | 中 | N7：紧急正则在 `is_summary` 分支之前跑——总结请求携带的转写行（每行截 2000 字、最多 200 行）里出现「想死」会把整场总结变成紧急话术并多报一条告警（D-F10-4 的大脑半边）。 | `minna/brain/app.py:840`（gate）先于 `:865`（`is_summary` 分支）、`minna/domains/plans_reports/summary_service.py:122`（转写行随请求进大脑） | 修法=summary 通道跳过紧急门或改按「最后一条家长原话」判；需与 D-F10-4 的 core 半边一起定 |
| KI-32 | 低 | N10：`billable_seconds` 无上限无负数校验（模型默认 0 后直取入库），`-500` 会写出正 delta 的怪行且不产生对应账本扣减；对照：凭证侧有 12h 上限。 | `minna/domains/sessions_ledger/router.py:102、:721`（模型字段）、`:590、:950`（直取入库） | 修法=上限+非负校验（对照凭证侧口径）；内部面是受信调用方，风险低但脏行难清 |
| KI-33 | 低 | N11：`append_session_deduct` 的 `balance_before` 在写事务外读（advisory 锁只护准入并发数），同一家长跨会话并发 finish 两行同基数、后者覆盖前者余额——一笔扣减「消失」（同会话竞态已有幂等键，跨会话没有）。 | `minna/domains/sessions_ledger/persistence.py:512`（事务外读）、`:199`（准入锁不是余额锁） | 修法=行锁重算或 `INSERT ... SELECT` 原子取基数；动前先定并发模型 |
| KI-34 | 低 | N12：余额解析按 `created_at desc, id desc` 取最新行，`id` 是 uuid4 随机串——同刻并列时取行随机，与 N11 叠加放大余额不确定性。 | `minna/shared/ledger.py:30`（order_by）、`new_id` 为 uuid4 | 修法=单调序列列或 `(created_at, inserted_at)` 复合排序；与 N11 一起修 |
| KI-35 | 低 | 引擎幂等重 admit 在试点暂停期现在同样 403（与家长面同形状，有意为之的 parent-parity）——外部 hook（voice-agent/引擎）对 403 的重试策略未约定，合并报告需向 Leader 标注：hook 侧若盲目重试会在暂停期空转。 | `minna/domains/sessions_ledger/router.py:786-791`（引擎面同 403 形状）、`tests/domains/test_pilot_config.py:632`（`test_engine_admit_respects_pilot_gate`） | 非缺陷；外部契约注记，随合并汇报 |
| KI-36 | 低 | voice-agent `ledger_client` 的上报方法（first_utterance/pause/tick/finish）`raise_for_status()` 抛出的非 2xx 异常没有消费方测试——现有测试只有 `fetch_conversation_owner` 一条 http-error 用例，hub 调用方对上报失败的真实行为未钉。 | `cv-engine/voice-agent/ledger_client.py:82、:202`（两处 raise_for_status）、`cv-engine/voice-agent/tests/test_ledger_client.py:222`（唯一 http-error 用例只覆盖 owner 拉取） | 补每条上报方法的 500/超时用例；与 KI-35 的重试口径一起看 |
| KI-37 | 低 | 家长前端对 pause/resume 新 409（`INVALID_SESSION_STATE`）无容错：工具箱 helpers 与页面调用点没有针对「会话已结束再暂停」的分支（当前家长页走 WS 中继、HTTP helper 未接线，属部署前待验证项而非现行 bug）。 | `cv-engine/frontend/src/services/sessionHooks.ts:143-160`（pause/resume/tick helper 无 409 分支）、新行为 `minna-core/tests/domains/test_sessions_ledger.py:67-97` | deploy-gate 前手工过一遍工具箱暂停/恢复；接线时补 UI 分支 |
| KI-38 | 信息 | G-16 最终失败日志的 `attempts=` 恒为常量 3（`ALERT_REPORT_ATTEMPTS`）：客户端构造/回收本身失败时一次都没尝试也记 3，排障时不能据此推断真实尝试次数。 | `minna/brain/app.py:552-556`（`logger.error(..., ALERT_REPORT_ATTEMPTS, ...)`） | 修法=记录真实 `attempt` 计数；一行改动，随下次动该函数顺手修 |
| KI-39 | 信息 | 去重抑制的重复触发不留审计痕迹：只有实际建行的路径写 `alert_created` 审计，被 0014 部分唯一索引吞掉的重复（如同会话第五次「想死」）在审计流里不可见，排障只能靠应用日志。 | `minna/domains/safety_admin/persistence.py:143-156`（docstring 明示只有 created 行写审计） | 是否给抑制事件记一行 `alert_suppressed` 审计需定口径（审计量 vs 可追溯性） |
| KI-40 | 低 | 语言别名表缺繁体「粵語」：pin 别名表只有简体「粤语」→ yue，家长用繁体「粵語」钉制会回落默认 pin。 | `minna/brain/prompts.py:425-442`（别名表；:433 仅简体） | 一行补别名 + 对应检测用例；随下次动语言块顺手修 |
| KI-41 | 低 | N9/RT6：brain 告警 `reason_code` 本批仍硬编码 `self_harm_or_abuse`——语义判定细化分类（如儿童风险走 `child_at_risk`）需要第二条码从 brain 一路接到 core 的合法码集；细分口径未拍板前分类粒度粗（与现状一致，方向安全）。 | `minna/brain/app.py:538`（payload 硬编码）、`:851`（RT6 注记）；合法码集 `minna/domains/safety_admin/persistence.py:71` | 细分口径拍板后补 brain→REASON_CODES 接线 + 去重键影响评估（换码会绕开同会话去重） |

## 周五批次只登记不修（2026-12-25，Task 4D · feat/m1-day5-ops-eval）

周五三轨（F25/F26/前后测/F24）评审与审计新发现，逐条打开文件核对过行号后登记；本批已修的同类项（F26 CSV 序列化脆弱→csv.writer+逐格转义、EvalDataPage 导出连点→in-flight 守卫、演练脚本 mapfile bash≥4 依赖→read 循环、「仅运营」过时文案→运营/审核员+openapi 已重刷）不在此列。**仍然禁止把这里的条目当正确行为写进测试预期。**

| # | 严重度 | 现象 | 证据 | 备注 |
|---|---|---|---|---|
| KI-42 | 低 | 问卷码**首发**并发双击竞态：两路 `SELECT … FOR UPDATE` 都看不到尚不存在的行，双双越过冷却检查；`ON CONFLICT` 让第二路转为更新而非报错——两次都 200，第二个码覆盖第一个（首个家长展示的码静默失效），且首发双击不触发 429。窗口亚毫秒级、pre-existing（0009 UPSERT 起），0016 冷却未改首发插入路径。 | `minna-core/minna/domains/survey_eval/service.py:178-210`（:181 FOR UPDATE、:192-210 INSERT … ON CONFLICT (user_id, kind) DO UPDATE——该语句下不存在未捕获 IntegrityError/500 路径，实证两并发线程一次 `regenerated=False`、一次 `regenerated=True` 无异常） | 主防线=前端防连点（EvalDataPage/AccountDataPage 模式）+ 重生成路径冷却；修法=接受 second-wins 口径或插入后复检冷却（不是捕 IntegrityError——该异常在此语句下不可能发生） |
| KI-43 | 低 | 评估导出审计行归属歧义：导出跨全校但审计 `school_id=None`，`record_audit` 的 `school_id or "sz_pilot"` 兜底把这条跨校动作记到深圳试点名下。 | `minna-core/minna/domains/knowledge/service.py:381`、`minna-core/minna/domains/survey_eval/router.py:94`（传 None） | 单校试点下无害；多校化前置项，修法=审计层区分「跨校」语义或导出审计带真实学校集 |
| KI-44 | 低 | `/survey/*` 的「仅家长」对员工令牌不设防：`require_consented_parent` 只给 PARENT 加同意门，ops/reviewer 令牌直通——员工可给自己的 user_id 签发/重生成前后测参与码（试点口径下员工不该有参与码；评审 RF1 放行的是 admin 评估面，不是这条）。 | `minna-core/minna/shared/deps.py:101-113`（:105 仅 PARENT 分支）、`minna-core/minna/domains/survey_eval/router.py:36、:48`（依赖它守 survey 面） | 修法=survey 面改显式 `require_roles(PARENT)` 或在 deps 里加 parent-only 守卫；动前先盘点 require_consented_parent 其余使用点 |
| KI-45 | 低 | 学校级运营写入面零审计：`alert-threshold` PATCH、试点 PUT（阈值/人数上限/暂停/窗口）成功路径都不写 audit_logs（`safety_admin/router.py` 整个路由无 record_audit 调用）——对照：问卷码签发与评估导出都有审计。运营改了谁的阈值/上限目前不可追溯。 | `minna-core/minna/domains/safety_admin/router.py:523-549`（阈值 PATCH 无审计）、`:628`（试点 PUT 同） | 修法=两处成功路径补 record_audit（actor+school+前后值）；量小但要先定 detail 形状 |
| KI-46 | 信息 | `eval_summary(school_id=...)` 是死参数：唯一两个调用点都不传参，`:264-265` 的过滤分支永不生效——按需单校导出时不要误以为参数已接线。 | `minna-core/minna/domains/survey_eval/service.py:219、:264-265`；调用点 `survey_eval/router.py:74`、`survey_eval/service.py:302`（export_eval_csv 内部） | 修法=删参数或接线路由 query 参数；纯清理 |
| KI-47 | 信息 | 话术宣称词正则变体缺口：`CLAIM_PHRASE_RE` 枚举 已报警/已通知/已联系/已经通知/已经联系/已上报（+英文），仍漏「已经报警/已经上报」「（已）报警了」等时态/口语变体——当前钉住的常量都不含这些词（绿），但将来改稿时正则覆盖面比审稿人的语感窄。 | `minna-core/tests/domains/test_fixed_copy_pins.py:31-34` | 修法=扩正则或改「禁词表+人工审」双保险；随下次动话术钉制顺手扩 |

## 访客入口只登记不修（2026-12-25，feat/guest-entry）

访客入口（`specs/auth-consent` AC-AU-09）按契约落地时带出的一条，三面都是契约本身决定的、不是实现漏做；行号逐个打开文件核对过。**禁止把这里的条目当正确行为写进测试预期。**

| # | 严重度 | 现象 | 证据 | 备注 |
|---|---|---|---|---|
| KI-48 | 中 | ① **访客账号只增不减，且计入学校 `member_cap` 的人数**：每次进入都是一个新的家长行，没有任何过期 / 清理路径；`member_cap` 的计数按 `users.role='parent'` 数人头，访客照样算——而访客入口自己**不查** `member_cap`（契约只定了 404 / 429 两种拒绝），默认每日上限 100 又大于 `member_cap` 的默认值 50。学校一旦设了人数上限，访客可以把名额占满，之后邀请码注册被 403 `PILOT_MEMBER_CAP_REACHED` 拒掉，而访客仍能源源不断进入。每个访客还各带一条 1200 秒欢迎额度的 append-only 账本行（`minute_ledger` 有触发器，不能 UPDATE/DELETE）。② **访客无法再次登录**：账号没有 `phone` / `password_hash` / `username` 任何一种可登录身份，令牌 12 小时过期后账号即成孤儿——设计如此（演示用），但访客在令牌有效期内同意过的对话 / 记忆 / 计划会一直留在库里。③ **访客数据清理策略待产品拍板**：没有保留期、没有批量清理入口，`data_purge` worker 只处理 `deletion_requests`，不认识访客。另外后台用户列表里访客与真实家长混在一起，没有「访客」标识，只能靠手机号为空（显示「—」）辨认。 | ① `minna-core/minna/domains/admin_users/service.py:706-717`（`_count_school_parents` 按 role 数人头）、`:782-793`（只有邀请码注册查上限）；`minna-core/minna/domains/auth_consent/service.py:501-551`（`create_guest_account` 不查 `member_cap`）、`:438`（默认每日上限 100）；`minna-core/alembic/versions/20261213_0010_member_cap_default_50.py`（`member_cap` 默认 50，且只对之后新建的学校行生效）。② `minna-core/minna/domains/admin_users/service.py:512-567`（密码登录要 phone 或 username + password_hash）；`minna-core/minna/shared/security.py:17`（`JWT_TTL_SECONDS = 12 * 3600`）。③ `minna-core/minna/worker/data_purge.py`（只消费 `deletion_requests`）；`minna-core/minna/domains/admin_users/service.py:598-609`（用户列表不带访客标记）、`cv-engine/frontend/src/pages/admin/UsersPage.vue:241`（空手机号显示「—」） | 待产品拍板：访客保留期（如 N 天后级联删除）与是否让访客入口也过 `member_cap`；拍板前演示环境请把 `MINNA_GUEST_DAILY_LIMIT` 压到学校剩余名额以内，演示后手工清理 |
