# 里程碑一 · 周三（记忆与隐私合规 F11 / F14 / F22）TDD 修复 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 把飞书边界清单里排在 12-23（周三）的 10 条待办（9 条「待改」+ 1 条「待写」）按 RED→GREEN→REFACTOR 修完，回归 10 条已覆盖用例，并为每条留下真实运行的改前/改后对比图。

**Architecture:** 全部后端改动在 `minna-core/`（FastAPI + PostgreSQL，业务规则在 `minna/domains/`），前端只有两处：新增后台「数据申请」页（C-3 的「运营点执行删除 + 二次确认」）和若干文案/测试。两条数据库迁移都是「只加不改」。旧的「受理后由后台任务 30 秒内自动清理」路径随 C-3 下线（见 Task 10 下线清单）。

**Tech Stack:** Python 3.11（`cv-engine/.venv`）、FastAPI、Pydantic 2、SQLAlchemy 2、Alembic、PostgreSQL 14、pytest（真库 `minna_test`）；Vue 3 + vue-i18n、vitest、Playwright。

**Spec:**
- 飞书边界清单只读快照 `docs/requirements/sources/milestone-1-boundary-checklist.md`（Day 3 一节，第 190–272 行）——测试名与口径以它为准。
- `specs/auth-consent/`（F11、F14 落这里）、`specs/safety-alerts/`（F22）、`specs/brain/acceptance-criteria.md` 的 AC-BR-07（F14 硬删的旧占位）。
- 仓库铁律 `AGENTS.md`「TDD 强制流程」与「Conventions」。

---

## 〇、待你确认的裁决（没收到回答，我按推荐项先做；全部只在本分支，随时可推翻）

| # | 需要拍板的事 | 我取的默认 | 取错了的代价 |
|---|---|---|---|
| R1 | 代码落哪 | 新分支 `feat/m1-day3-memory-privacy`（基于 `chore/sdd-tdd-baseline`），当前目录就地切换，**不 push** | 换分支重放即可 |
| R2 | C-3「硬删」删到什么程度 | 该家长全部对话/计划/报告/记忆/凭证照现有清理范围全删；**上游长期记忆排队删除**（现在这条路径根本没排）；账号行保留但标 `status='deleted'`（墓碑），手机号仍占用，登录/再注册一律被拒；账本流水、告警记录、审计日志保留 | 若要「连账号行也物理删」，需再改外键和验证码登录重建逻辑，约半天 |
| R3 | 「二次确认」长什么样 | 服务端必须收到 `confirm: true`，否则 409 `CONFIRM_REQUIRED` 且数据不动；页面点「执行删除」先弹确认框，框里点「确认执行」才发请求 | 改成「输入手机号后四位」只动前端 |
| R4 | 运营在哪点 | **新建**后台「数据申请」页 `/admin/requests`（今天后台根本没有处理申请的页面，受理只能调接口） | 约 1 个任务的前端工作量 |
| R5 | D-F14-2 拦到什么程度 | 删除申请**受理后**，家长端全部接口 401 `ACCOUNT_DELETING`，验证码登录 403；只是「已提交未受理」不受影响；导出申请不受影响 | 若只想拦写接口，需要逐个接口分类 |
| R6 | D-F22-2 新规则 | 去掉「≥7 位全脱敏」；**新增**银行卡（16–19 位）、澳门手机（6 开头 8 位）、澳门固话（28/29 开头 8 位）、带 +852/+853 前缀的号码；其余长数字（学号/订单号）原样保留 | 规则是几行正则，改规则只动 `privacy.py` |
| R7 | D-F11-1 怎么修 | 新表 `parent_memory_off_periods` 记录每位家长开关「关着」的时间段；补提交只挑不落在关闭时段里的会话（保留「漏提交安全网」原语义） | 若接受「重开后划一条线、线前一律不补」，可换成加一列，少一张表 |
| R8 | 对比图怎么做 | 页面看得见的：同一套 Playwright 脚本分别跑改前/改后两套代码，截真实页面；纯后端的：同一个证据脚本分别跑两套代码，把真实接口/数据库结果渲染成对比卡；每条附 RED→GREEN 测试输出 | 只是采图方式，重采即可 |
| R9 | 成果放哪 | 全部落仓库 `docs/reports/milestone-1/features/`（沿用 `before/` `after/` 目录惯例）+ 本文件的问题清单；**不写飞书**，等你看完再定往哪份 wiki 汇总 | 搬运即可 |
| R10 | 3 条人工验收 | 只做能在浏览器里如实模拟的第 2 条（连点两次只成一条）；第 1 条（切后台）、第 3 条（通话报手机号）留真机，不冒充 | 无 |
| R11 | 清单「已覆盖」不实 | F11「关闭开关→结束会话→不入记忆」对应的测试其实没结束过会话；补一条真正走完流程的测试，并在给 Leader 的清单里如实标注 | 无 |
| R12 | 清单外的新发现 | 只登记 `known-issues.md` + 写进问题清单，今天不改 | 无 |

---

## 一、周三问题清单（给 Leader 汇总用：是什么、为什么要这么测）

> 每条都打开代码核实过。清单里写的测试名与飞书边界清单一致。

| # | 问题（代码核实） | 为什么要这么设测试 | 对应测试 |
|---|---|---|---|
| P1 | **清单把一条标成「已覆盖」，其实没测到。** F11「家长关闭开关→结束一段会话→这段会话不入长期记忆」指向 `test_g18_return_greeting_stops_when_parent_switch_off`，该测试全程没有结束任何会话，只验证了回访话术 | 「已覆盖」是给 Leader 看的进度信号，标错了会让进度虚高。补一条真正提交、真正结束、再看任务表的测试 | `test_finish_while_switch_off_leaves_no_commit_job`（补） |
| P2 | **D-F11-1 关闭期间结束的会话，重开后被补进长期记忆。** 开关关着时结束会话什么都不记；后台每轮补提交的筛选条件恰好是「没有任何记录的已结束会话」，一重开就被当成漏提交的 | 补提交是「漏提交的安全网」，不能为了修这个缺陷把安全网整个关掉。所以测试里必须同时放一条对照：**重开之后才结束的会话仍要能被补提交**。只有对照也绿，才证明修的是边界而不是把功能关了 | `test_reopen_does_not_backfill_closed_period_sessions` + `test_off_period_boundaries_decide_backfill_eligibility` |
| P3 | **D-F11-5 PUT 开关接受非布尔。** 请求模型是宽松布尔，`"false"`、`"0"`、`0`、`"off"` 都会被当成 False 写进去（`null` 和缺字段今天已是 422） | 只测 `"false"` 不够，宽松转换的写法有一串，逐个参数化；把今天已经正确的 `null`/缺字段也放进参数，防止以后有人把模型改成 Optional 又放开。还要断言「被拒后原值不变」，否则「返回 422 但其实写了」也能过 | `test_put_rejects_non_boolean` |
| P4 | **D-F11-4 关开关和会话结束并发无锁。** 结束流程先读开关、后插任务，中间若有人关开关，关开关时没东西可取消，结束后却留下一条待处理任务，家长明明关了还是被记了 | 并发缺陷靠「多跑几次碰运气」测不出来。测试必须把两个操作卡在出事的时间点上：先让结束流程读完开关就暂停，再让关开关跑完，再放行。这样修复前必红、修复后必绿，不靠概率 | `test_concurrent_switch_off_and_finish_leaves_no_pending_job` |
| P5 | **C-3 口径变更：受理即自动清理、无人确认、账号还在。** 现状是运营受理后后台任务 30 秒内自动删，没有任何人再确认；后台**没有处理申请的页面**；清理只删对话类数据，账号行仍是正常状态、旧 token 继续可用；验证码登录不看账号状态，账号行没了还会自动重建；这条路径也从不给上游长期记忆排删除 | 测试要一次回答五件事：没受理不能执行、不是运营不能执行、不带二次确认不能执行**且数据原样不动**（防止有人把「拒绝」做成「其实已经删了」）、执行后旧 token/引擎校验/重新验证码登录三条路都被拒、审计里记下是哪位运营执行的 | `test_hard_delete_requires_confirm_then_blocks_login` + `test_execute_delete_is_single_shot_and_retry_safe` + `test_execute_delete_queues_upstream_memory_purge` |
| P6 | **D-F14-2 受理后到执行前，家长仍能登录并发消息。** 鉴权只看账号状态和 token 水位，不看有没有删除申请 | 必须有对照组：只提交未受理的家长不受影响、只受理了「导出」申请的家长不受影响。否则一个「一刀切全拒」的实现也能过 | `test_accepted_delete_blocks_new_writes` |
| P7 | **D-F14-1 并发同类型双提交绕过 409。** 先查后插，没有唯一索引（当时交付记录里已知并延后） | 并发测试必须强制两个请求都「查完还没插」再同时插入（用栅栏卡住），否则单机跑一百遍也碰不上竞态。断言的是一个 201 + 一个 409 + 库里恰好一行，不能只看状态码 | `test_concurrent_same_type_requests_yield_one_row` |
| P8 | **D-F22-1 带分隔符手机号不脱敏。** `138-1234-5678`、`138 1234 5678`、`+86 138 1234 5678` 原样入库 | 分隔符有三种常见写法，逐个列；同时放一条「不带分隔符的 11 位」，防止改规则时把原来会脱敏的改坏 | `test_mask_phone_with_separators` |
| P9 | **D-F22-2 长数字被误伤，但不能直接删规则。** `≥7 位全脱敏` 今天同时是银行卡（没有专门规则）和**澳门 8 位手机/固话**的唯一防线（试点学校在澳门）；`+853 6123 4567` 现在就已经漏 | 这条最容易修过头。测试分两组：一组证明学号/订单号不再被误伤，另一组证明银行卡、澳门手机/固话、带区号号码照旧脱敏。**两组必须同时绿** | `test_long_digit_ids_not_false_positive` + `test_sensitive_numbers_stay_masked_without_long_digits` |
| P10 | **D-F22-3 `put_memory` 绕过脱敏。** facts 里的 `core_issue`、`key_facts` 是家长原话片段，可能带手机号；原 P9 口径明确把「提炼内容」排除在外，清单现在要求脱敏，属于口径扩大 | facts 是嵌套结构（字典套列表套字典），测试要打到最里层；并断言不含隐私的值和非字符串值（数字）原样保留——否则「把所有值都替换掉」也能过 | `test_put_memory_redacts_facts_and_summary` |
| P11 | **F22 AI 徽章只测了简体。** 三页徽章的 e2e 全部写死中文 | 缺翻译时页面会直接显示 key（例如 `parent.aiBadge.label`），肉眼看是乱码。所以断言用「文案完全等于预期」+「不含裸 key」，三种语言 × 三个页面 | `AI badge copy is correct in {locale} on all three session pages`（e2e）+ `tests/unit/aiBadgeMessages.test.ts` |
| P12 | **清单外的新发现（今天只登记不改）：** ①家长手写的计划标题/详情（`action_plans`）入库不脱敏；②验证码登录不看账号状态，被停用的家长能拿到 token、第一次调用才失败；③开关关闭期间「没结束」的会话，重开后仍可能被空闲触发整体入库；④18 位订单号仍会被当成身份证；⑤不带区号的 8 位香港号码与学号无法区分；⑥家长提交申请后没有撤回接口，运营也没有驳回接口；⑦运营可以通过接口把已删除账号改回正常；⑧`test_transcript_masking.py` 的 docstring 说接口回显脱敏文本，实际回显原话（交付记录写的是对的） | 这些都不在今天的清单里，改任何一条都需要 Leader 先定口径；先摆出来，避免下次又被当成「新发现」 | 登记在 `docs/reports/sdd-tdd/known-issues.md` |

**另有一条既有测试会随 C-3 改预期**（按仓库规矩必须登记，不能悄悄改）：`test_delete_request_full_pipeline` 现在断言「受理后由后台任务清理」和「删除完成后家长还能提交导出申请(201)」，两条都与 C-3 相反。

---

## Global Constraints（每个任务都受这些约束，照抄自 AGENTS.md / 规格）

- 没有先看到失败的测试，不写任何生产代码；修复后要故意改坏一行确认测试会红，再复原，过程写进任务报告。
- 规格与代码冲突时登记 `docs/reports/sdd-tdd/known-issues.md`，不许悄悄改测试预期让红的变绿。
- 日志不落对话正文，只能有问题指纹、原因码和耗时。
- 所有业务表都带 `school_id`。
- 业务规则放 `minna-core/minna/domains/`，不进引擎、不进路由；路由保持薄。
- 替换一条路径时，合并说明里必须写明这次下线什么，并在合并前删掉旧入口。
- 跨服务的约定每条通道配一条测试（D-F14-2 的拦截要同时覆盖业务 API 鉴权和引擎用的内部校验接口）。
- 改了接口要刷新 `docs/api/openapi.json`（`minna-core/scripts/export_openapi.py`，`--check` 是只读闸）。
- 迁移只加不改；新增的业务表要加进 `minna-core/tests/conftest.py` 的 `BUSINESS_TABLES`，并随用户删除（`purge_user_rows` + `PURGE_TABLES`）。
- 文档里写文件路径和行号之前，先打开文件核对。
- 不 push；不写飞书；不部署。

## Review Focus（规格隐含、但没有任务直接测到、最可能伤到人的五类输入）

1. 家长关了又开、又关又开（多个关闭时段）：只排除落在任一关闭时段内的会话，两个时段之间结束的仍可补提交 → 测试在 Task 2（`test_off_period_boundaries_decide_backfill_eligibility` 加第二个时段）。
2. 带全角空格的手机号（`138　1234　5678`）以及脱敏后再脱敏应当不变 → 测试在 Task 4（幂等 + 全角空格）。
3. 运营对「没有任何数据」的账号点执行删除：必须正常完成而不是报错（否则空账号永远删不掉）→ 测试在 Task 10。
4. 家长被受理拦截后换一条路：用密码登录、用旧 token 打引擎内部校验接口 → 测试在 Task 9 和 Task 10（两条路都拒）。
5. 审核员（reviewer）角色点「执行删除」：必须 403，和普通家长一样 → 测试在 Task 10。

## 通用命令

```bash
# —— 单测（minna-core，真库 minna_test；本机没有 postgres 角色，必须用 Apple）——
cd /Users/Apple/Documents/Project/Ask-Dr-Minna-Agent/github-repo/minna-core
export PYTHONPATH="$PWD" MINNA_DATABASE_URL='postgresql+psycopg://Apple@127.0.0.1:5432/minna_test'
../cv-engine/.venv/bin/pytest -v tests/domains/<文件>.py -k <测试名>
# —— 加了迁移后先升级测试库，否则夹具清表时报 relation 不存在 ——
../cv-engine/.venv/bin/alembic upgrade head
# —— 全量后端（约 8 分钟）——
./scripts/run_domain_tests.sh all
# —— 快闸 / 全闸（仓库根）——
./scripts/ci.sh
MINNA_DATABASE_URL='postgresql+psycopg://Apple@127.0.0.1:5432/minna_test' ./scripts/ci.sh --full
# —— 前端 ——
cd cv-engine/frontend && npm test && npm run type-check
```

**禁止**：裸跑 `minna-core/scripts/verify_stage.sh`；对 `minna_dev` 跑任何测试；`git push`。

## e2e 栈（由总控起停，实现者只负责跑 spec）

- 业务 API：`uvicorn minna.api.app:app --host 127.0.0.1 --port 18118`，库 `minna_e2e`，cwd `minna-core`，环境变量来自仓库旁 `private-workspace/bailian.env`，另给 `MINNA_STORE_BACKEND=postgres`、`MINNA_DATABASE_URL` 与 `MINNA_E2E_DATABASE_URL`（都指 `minna_e2e`）、`MINNA_CORE_INTERNAL_TOKEN`。
- brain 18100 已在跑（旧进程，徽章和账号页用不到它，不动）。
- 前端由 Playwright 自己起在 5199。**后端代码每改一次，18118 必须重启**才跑的是新代码（uvicorn 没开 reload）。
- 跑法：`cd cv-engine/frontend && npx playwright test e2e/<spec>`。

## 文件地图

| 文件 | 职责 | 动它的任务 |
|---|---|---|
| `minna-core/minna/shared/privacy.py` | 脱敏规则唯一出处 | 4、5、6 |
| `minna-core/minna/domains/session_center/service.py` | `put_memory`（会话记忆落库） | 6 |
| `minna-core/minna/domains/memory_commit/{router,service}.py` | 记忆开关 API 与提交管线 | 1、2、3 |
| `minna-core/minna/db/models.py`、`minna-core/alembic/versions/` | 表结构与迁移 | 2、8 |
| `minna-core/minna/worker/data_purge.py`、`domains/safety_admin/persistence.py` | 用户数据清理 | 2、10 |
| `minna-core/minna/shared/{identity,deps}.py`、`domains/auth_consent/service.py` | 鉴权、登录 | 9、10 |
| `minna-core/minna/domains/parent_requests/{router,service}.py` | 删除/导出申请 | 8、9、10 |
| `cv-engine/frontend/src/services/adminRequests.ts`、`pages/admin/DataRequestsPage.vue`、`router/index.ts`、`components/admin/AdminLayout.vue`、`i18n/messages.ts` | 后台「数据申请」页 | 9、11 |
| `cv-engine/frontend/e2e/wp6-ai-badge.spec.ts`、`e2e/wp6-data-requests.spec.ts` | 端到端 | 7、12 |
| `specs/auth-consent/`、`specs/safety-alerts/`、`specs/brain/`、`docs/requirements/REQ-*.md`、`docs/reports/sdd-tdd/known-issues.md` | 规格回填 | 13 |

---

### Task 1: F11 · PUT 开关只接受真正的布尔值（D-F11-5）

**Files:**
- Modify: `minna-core/minna/domains/memory_commit/router.py`
- Test: `minna-core/tests/domains/test_memory_setting_api.py`

**Interfaces:**
- Consumes: `PUT /api/v1/memory/setting`（现有）。
- Produces: `MemorySettingUpdate.memory_enabled` 为严格布尔；OpenAPI 形状不变。

- [ ] **Step 1: 写失败的测试**（加在 `test_put_persists_the_choice` 之后）

```python
@pytest.mark.parametrize(
    "payload",
    [
        {"memory_enabled": "false"},
        {"memory_enabled": "0"},
        {"memory_enabled": 0},
        {"memory_enabled": "off"},
        {"memory_enabled": None},
        {},
    ],
    ids=["str-false", "str-zero", "int-zero", "str-off", "null", "missing"],
)
def test_put_rejects_non_boolean(client, payload):
    """D-F11-5: only a real JSON boolean may flip the memory switch."""
    _, headers = login_and_consent(client, phone="+8613800177706")

    res = client.put("/api/v1/memory/setting", json=payload, headers=headers)

    assert res.status_code == 422, res.text
    # A rejected write leaves the stored choice untouched.
    assert client.get("/api/v1/memory/setting", headers=headers).json()["memory_enabled"] is True
```

- [ ] **Step 2: 跑一遍确认是红的，且红的原因对**

Run: `../cv-engine/.venv/bin/pytest -v tests/domains/test_memory_setting_api.py -k test_put_rejects_non_boolean`
Expected: 6 个参数里 **4 个 FAIL**（str-false / str-zero / int-zero / str-off 返回 200），null 与 missing 已是 422。

- [ ] **Step 3: 最小实现**

`router.py`：`from pydantic import BaseModel, StrictBool`；`MemorySettingUpdate.memory_enabled: StrictBool`。不动别的。

- [ ] **Step 4: 跑一遍确认是绿的，且原测试没坏**

Run: `../cv-engine/.venv/bin/pytest -v tests/domains/test_memory_setting_api.py`
Expected: 全部 PASS。

- [ ] **Step 5: 验证会红（变异检查）**

把 `StrictBool` 改回 `bool` → Step 2 的 4 个重新变红 → 改回 `StrictBool` → 复绿。把这段输出贴进任务报告。

- [ ] **Step 6: 接口文档没漂移**

Run: `cd minna-core && ../cv-engine/.venv/bin/python scripts/export_openapi.py --check`
Expected: 退出码 0。

- [ ] **Step 7: 全量 + 提交**

Run: `./scripts/run_domain_tests.sh all`
Expected: 0 failed（红一个都要在报告里点名）。

```bash
git add minna-core/minna/domains/memory_commit/router.py minna-core/tests/domains/test_memory_setting_api.py
git commit -m "fix(memory_commit): F11 D-F11-5 — memory switch PUT accepts only a real boolean (StrictBool), via TDD"
```

---

### Task 2: F11 · 关闭期间结束的会话不再被补提交（D-F11-1）+ 补一条真实流程测试

**Files:**
- Create: `minna-core/alembic/versions/20261223_0011_parent_memory_off_periods.py`
- Modify: `minna-core/minna/db/models.py`（新增 `ParentMemoryOffPeriod` 与索引）
- Modify: `minna-core/minna/domains/memory_commit/service.py`（`set_memory_enabled`、`enqueue_ended_sessions`）
- Modify: `minna-core/minna/domains/safety_admin/persistence.py`（`purge_user_rows`）、`minna-core/minna/worker/data_purge.py`（`PURGE_TABLES`）
- Modify: `minna-core/tests/conftest.py`（`BUSINESS_TABLES` 加新表）
- Test: `minna-core/tests/domains/test_memory_setting_api.py`；`minna-core/tests/domains/test_phase5_session_baseline.py`（`PURGE_TABLES` 全等断言）

**Interfaces:**
- Produces: 表 `parent_memory_off_periods(id VARCHAR(40) PK, school_id VARCHAR(40) NOT NULL DEFAULT 'sz_pilot', user_id VARCHAR(40) NOT NULL REFERENCES users(id), off_at TIMESTAMPTZ NOT NULL, on_at TIMESTAMPTZ NULL, created_at TIMESTAMPTZ NOT NULL DEFAULT now())` + 索引 `ix_parent_memory_off_periods_user_off (user_id, off_at)`。
- Produces: `service.set_memory_enabled(user_id, school_id, enabled)` 在**一个事务**里完成：写开关行、记录时段（关闭=先合上未合的时段再插一行 `on_at IS NULL`；打开=把未合的时段 `on_at` 置为当前时间）、关闭时取消该家长活跃提交任务。
- Produces: `enqueue_ended_sessions` 的筛选多一个条件——`ended_at` 不落在该家长任何一段 `[off_at, on_at)` 里。
- 迁移 revision `0011_parent_memory_off_periods`，`down_revision = "0010_member_cap_default_50"`。

- [ ] **Step 1: 写失败的测试**（`test_memory_setting_api.py`；顶部补 `from datetime import timedelta`、`from db_helpers import db_execute, db_rows`、`from minna.domains.memory_commit import service as mcs`、`from minna.worker import memory_commit as worker`）

```python
def _finish_conversation(client, headers) -> str:
    sid = client.post("/api/v1/sessions/admit", json={"mode": "text"}, headers=headers).json()["session_id"]
    res = client.post(f"/api/v1/sessions/{sid}/finish", json={}, headers=headers)
    assert res.status_code == 200, res.text
    return sid


def _commit_job_statuses(session_id: str) -> list[str]:
    rows = db_rows("memory_commit_jobs", where="session_id = :sid AND kind = 'commit'", params={"sid": session_id})
    return [row["status"] for row in rows]


def test_finish_while_switch_off_leaves_no_commit_job(client, monkeypatch):
    """The checklist row marked 已覆盖 (switch off -> finish a conversation ->
    not committed) but no existing test finishes a conversation."""
    monkeypatch.setenv("MINNA_LONGTERM_MEMORY_ENABLED", "1")
    _, headers = login_and_consent(client, phone="+8613800177710")
    assert client.put("/api/v1/memory/setting", json={"memory_enabled": False}, headers=headers).status_code == 200

    sid = _finish_conversation(client, headers)

    assert _commit_job_statuses(sid) == [] and mcs.pending_count() == 0
    worker.process_pending_once()  # a beat inside the closed period must not pick it up either
    assert _commit_job_statuses(sid) == []


def test_reopen_does_not_backfill_closed_period_sessions(client, monkeypatch):
    """D-F11-1: a conversation that ENDED while the switch was off is never
    committed to long-term memory, not even after the parent turns it back on."""
    monkeypatch.setenv("MINNA_LONGTERM_MEMORY_ENABLED", "1")
    _, headers = login_and_consent(client, phone="+8613800177707")
    assert client.put("/api/v1/memory/setting", json={"memory_enabled": False}, headers=headers).status_code == 200

    closed_sid = _finish_conversation(client, headers)  # ends inside the closed period
    assert _commit_job_statuses(closed_sid) == []

    assert client.put("/api/v1/memory/setting", json={"memory_enabled": True}, headers=headers).status_code == 200
    assert mcs.enqueue_ended_sessions() == 0, "the closed-period conversation must not be backfilled"
    assert _commit_job_statuses(closed_sid) == []

    # Control: trigger 4 still works for a conversation that ends AFTER the
    # reopen — otherwise the fix could pass by disabling the safety net.
    open_sid = _finish_conversation(client, headers)
    db_execute("DELETE FROM memory_commit_jobs WHERE session_id = :sid", {"sid": open_sid})  # a missed commit
    assert mcs.enqueue_ended_sessions() == 1
    assert _commit_job_statuses(open_sid) == ["pending"]


def _ended_conversation_at(client, headers, when) -> str:
    sid = client.post("/api/v1/sessions/admit", json={"mode": "text"}, headers=headers).json()["session_id"]
    db_execute(
        "UPDATE chat_sessions SET status = 'ended', ended_at = :when WHERE id = :sid",
        {"when": when, "sid": sid},
    )
    return sid


def test_off_period_boundaries_decide_backfill_eligibility(client, monkeypatch):
    """ended_at is compared against every closed [off_at, on_at) period:
    inside -> never backfilled; before / between / after -> still eligible."""
    monkeypatch.setenv("MINNA_LONGTERM_MEMORY_ENABLED", "1")
    _, headers = login_and_consent(client, phone="+8613800177708")

    client.put("/api/v1/memory/setting", json={"memory_enabled": False}, headers=headers)
    client.put("/api/v1/memory/setting", json={"memory_enabled": True}, headers=headers)
    client.put("/api/v1/memory/setting", json={"memory_enabled": False}, headers=headers)
    client.put("/api/v1/memory/setting", json={"memory_enabled": True}, headers=headers)
    first, second = db_rows("parent_memory_off_periods", order_by="off_at")
    assert second["off_at"] >= first["on_at"]

    sids = {
        "before": _ended_conversation_at(client, headers, first["off_at"] - timedelta(seconds=1)),
        "inside_first": _ended_conversation_at(client, headers, first["off_at"]),
        "between": _ended_conversation_at(client, headers, first["on_at"]),
        "inside_second": _ended_conversation_at(client, headers, second["off_at"]),
        "after": _ended_conversation_at(client, headers, second["on_at"]),
    }

    assert mcs.enqueue_ended_sessions() == 3
    queued = {row["session_id"] for row in db_rows("memory_commit_jobs", where="kind = 'commit'")}
    assert queued == {sids["before"], sids["between"], sids["after"]}
```

- [ ] **Step 2: 跑一遍确认是红的，且红的原因对**

Run: `../cv-engine/.venv/bin/pytest -v tests/domains/test_memory_setting_api.py -k "finish_while_switch_off or reopen_does_not_backfill or off_period_boundaries"`
Expected: `test_finish_while_switch_off_leaves_no_commit_job` **PASS**（行为本来就对，这条是补测，靠 Step 7 的变异检查证明它会红）；`test_reopen_…` FAIL 在 `assert mcs.enqueue_ended_sessions() == 0`（实际 1）；`test_off_period_…` FAIL 在 `parent_memory_off_periods` 表不存在。

- [ ] **Step 3: 迁移 + 模型**

迁移文件照 `20261213_0010_member_cap_default_50.py` 的写法：模块级常量 SQL + `op.execute`，`upgrade` 建表与索引（`IF NOT EXISTS`），`downgrade` 删表。docstring 写清为什么：补提交按关闭时段排除，必须有时段记录。
`models.py` 在 `ParentMemorySetting` 之后加 `ParentMemoryOffPeriod`（列同上），底部加 `Index("ix_parent_memory_off_periods_user_off", ParentMemoryOffPeriod.user_id, ParentMemoryOffPeriod.off_at)`。

- [ ] **Step 4: 升级测试库**

Run: `../cv-engine/.venv/bin/alembic upgrade head && ../cv-engine/.venv/bin/alembic heads`
Expected: `0011_parent_memory_off_periods (head)`。

- [ ] **Step 5: 最小实现**

`service.py`：
- 新增 `_record_switch_period(session, user_id: str, school_id: str | None, enabled: bool, now: datetime) -> None`，SQL 见 Interfaces。
- 新增 `_cancel_active_jobs(session, user_id: str, reason_code: str) -> int`（把现有 `cancel_jobs_for_user` 的 UPDATE 搬进来）；`cancel_jobs_for_user` 保留原签名，内部开 session 调它（当前没有别的调用方，保留只为不破坏外部引用）。
- `set_memory_enabled` 改成一个事务：upsert 开关行 → `_record_switch_period` → 关闭时 `_cancel_active_jobs` → commit。
- `enqueue_ended_sessions` 的 SELECT 加：

```sql
AND NOT EXISTS (
  SELECT 1 FROM parent_memory_off_periods p
  WHERE p.user_id = s.user_id AND s.ended_at >= p.off_at
  AND (p.on_at IS NULL OR s.ended_at < p.on_at)
)
```

- `persistence.purge_user_rows` 末尾加 `counts["parent_memory_off_periods"]`（删该家长的时段行）；`data_purge.PURGE_TABLES` 末尾加 `"parent_memory_off_periods"`；`tests/conftest.py` 的 `BUSINESS_TABLES` 加新表；`test_phase5_session_baseline.py::test_purge_list_leads_with_session_memory` 的全等断言补上最后一项（这是「新表随用户删除」带来的预期更新，在任务报告里写明）。

- [ ] **Step 6: 跑一遍确认是绿的**

Run: `../cv-engine/.venv/bin/pytest -v tests/domains/test_memory_setting_api.py tests/domains/test_phase5_session_baseline.py`
Expected: 全部 PASS。

- [ ] **Step 7: 验证会红（变异检查，两处）**

(a) 去掉 Step 5 的 `NOT EXISTS` 子句 → `test_reopen_…` 与 `test_off_period_…` 红 → 复原复绿。
(b) 把 `enqueue_commit` 里的 `if not memory_enabled_for_user(user_id): return None` 注掉 → `test_finish_while_switch_off_leaves_no_commit_job` 红 → 复原复绿。
两段输出都贴进任务报告。

- [ ] **Step 8: 全量 + 提交**

Run: `./scripts/run_domain_tests.sh all`　Expected: 0 failed。若有测试对 `purge_user_rows` 的 counts 做全等断言，按「新表随用户删除」更新预期并在报告里点名。

```bash
git add minna-core/alembic/versions/20261223_0011_parent_memory_off_periods.py minna-core/minna/db/models.py \
  minna-core/minna/domains/memory_commit/service.py minna-core/minna/domains/safety_admin/persistence.py \
  minna-core/minna/worker/data_purge.py minna-core/tests/conftest.py \
  minna-core/tests/domains/test_memory_setting_api.py minna-core/tests/domains/test_phase5_session_baseline.py
git commit -m "fix(memory_commit): F11 D-F11-1 — record switch-off periods; ended-session backfill skips conversations ended while the parent had memory off (via TDD)"
```

---

### Task 3: F11 · 关开关与会话结束并发加锁（D-F11-4）

**Files:**
- Modify: `minna-core/minna/domains/memory_commit/service.py`
- Test: `minna-core/tests/domains/test_memory_setting_api.py`

**Interfaces:**
- Produces: `_lock_parent_memory(session, user_id: str) -> None` — `SELECT pg_advisory_xact_lock(hashtext(:key))`，key 为 `f"memory_switch:{user_id}"`，事务结束自动释放。
- `set_memory_enabled` 与 `enqueue_commit` 都在**拿到这把锁之后**才读/写开关；`enqueue_commit` 读开关必须在拿到锁之后（现在是开事务之前读）。

- [ ] **Step 1: 写失败的测试**（顶部补 `import threading`、`from concurrent.futures import ThreadPoolExecutor`、`from db_helpers import db_scalar`）

```python
def _wait_until_switch_off_settled(future) -> None:
    """Return once the switch-off either finished (no lock: the defective
    behaviour) or is blocked on our advisory lock (the fix)."""
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        if future.done():
            return
        waiting = db_scalar("SELECT count(*) FROM pg_locks WHERE locktype = 'advisory' AND NOT granted")
        if waiting:
            return
        time.sleep(0.05)


def test_concurrent_switch_off_and_finish_leaves_no_pending_job(client, monkeypatch):
    """D-F11-4: a finish racing a switch-off. Whichever wins, afterwards no
    active commit job may exist for a parent who turned memory off."""
    monkeypatch.setenv("MINNA_LONGTERM_MEMORY_ENABLED", "1")
    uid, _ = login_and_consent(client, phone="+8613800177709")

    read_done, go = threading.Event(), threading.Event()
    real_read = mcs.memory_enabled_for_user

    def paused_read(user_id):
        allowed = real_read(user_id)
        read_done.set()            # the finish has read the switch …
        assert go.wait(timeout=10)  # … and is paused right before it would insert
        return allowed

    monkeypatch.setattr(mcs, "memory_enabled_for_user", paused_read)

    with ThreadPoolExecutor(max_workers=2) as pool:
        finish = pool.submit(
            mcs.enqueue_commit, "ses_w16_memset_race",
            reason_code=mcs.REASON_EXPLICIT_FINISH, user_id=uid, school_id="sz_pilot",
        )
        assert read_done.wait(timeout=10)
        switch_off = pool.submit(mcs.set_memory_enabled, uid, "sz_pilot", False)
        _wait_until_switch_off_settled(switch_off)
        go.set()
        finish.result(timeout=10)
        switch_off.result(timeout=10)

    active = db_scalar(
        "SELECT count(*) FROM memory_commit_jobs WHERE user_id = :uid "
        "AND kind = 'commit' AND status IN ('pending', 'accepted')",
        {"uid": uid},
    )
    assert active == 0, "the race left a pending job behind"
```

- [ ] **Step 2: 跑一遍确认是红的，且红的原因对**

Run: `../cv-engine/.venv/bin/pytest -v tests/domains/test_memory_setting_api.py -k test_concurrent_switch_off_and_finish`
Expected: FAIL 在 `assert active == 0`（实际 1：关开关先跑完、没东西可取消，结束后才插入任务）。

- [ ] **Step 3: 最小实现**

- 新增 `_lock_parent_memory`。
- `set_memory_enabled`：开 session 后第一句加锁。
- `enqueue_commit`：把「读家长开关」挪到 `with get_session_factory()() as session:` 里面、加锁之后；开关关着就 `session.rollback()` 后 `return None`（日志那行保留）。其余不动。

- [ ] **Step 4: 跑一遍确认是绿的**

Run: `../cv-engine/.venv/bin/pytest -v tests/domains/test_memory_setting_api.py tests/domains/test_memory_commit.py tests/domains/test_memory_isolation.py`
Expected: 全部 PASS。

- [ ] **Step 5: 验证会红（变异检查）**

去掉 `set_memory_enabled` 里的加锁那一行 → Step 1 的测试红 → 复原复绿。输出贴进报告。

- [ ] **Step 6: 全量 + 提交**

Run: `./scripts/run_domain_tests.sh all`　Expected: 0 failed。

```bash
git add minna-core/minna/domains/memory_commit/service.py minna-core/tests/domains/test_memory_setting_api.py
git commit -m "fix(memory_commit): F11 D-F11-4 — per-parent advisory lock serializes switch-off against commit enqueue (via TDD)"
```

---

### Task 4: F22 · 带分隔符的手机号也脱敏（D-F22-1）

**Files:**
- Modify: `minna-core/minna/shared/privacy.py`
- Test: `minna-core/tests/security/test_transcript_masking.py`

**Interfaces:**
- Produces: 规则 `mobile` 改为 `(?<!\d)(?:\+?86[\s-]?)?1[3-9]\d(?:[\s-]?\d{4}){2}(?!\d)`（整个号码连同 `+86` 一起替换成 `[已脱敏]`）。其余四条规则本任务不动。

- [ ] **Step 1: 写失败的测试**

```python
@pytest.mark.parametrize(
    "utterance,expected",
    [
        ("回拨 138-1234-5678", "回拨 [已脱敏]"),
        ("回拨 138 1234 5678", "回拨 [已脱敏]"),
        ("回拨 +86 138 1234 5678", "回拨 [已脱敏]"),
        ("回拨+8613812345678", "回拨[已脱敏]"),
        ("电话 13812345678。", "电话 [已脱敏]。"),  # guard: the plain form keeps working
    ],
    ids=["hyphen", "space", "plus86-space", "plus86-contiguous", "plain"],
)
def test_mask_phone_with_separators(client, utterance, expected):
    """D-F22-1: a mobile number typed with separators must not reach the DB."""
    _, headers = login_and_consent(client, phone="+8617770088010")
    sid = _create_session(client, headers)

    res = client.post(
        f"/api/v1/sessions/{sid}/messages",
        json={"role": "parent", "content": utterance},
        headers=headers,
    )
    assert res.status_code == 200
    assert _stored_contents(sid)[-1] == expected
```

- [ ] **Step 2: 跑一遍确认是红的，且红的原因对**

Run: `../cv-engine/.venv/bin/pytest -v tests/security/test_transcript_masking.py -k test_mask_phone_with_separators`
Expected: hyphen / space / plus86-space FAIL（原样入库），plus86-contiguous FAIL（实际 `回拨+[已脱敏]`），plain PASS。

- [ ] **Step 3: 最小实现**：只改 `mobile` 那一行正则，并把文件头注释里的规则说明补一句「号码内的空格/横线与 +86 前缀一并替换」。

- [ ] **Step 4: 跑一遍确认是绿的，且同文件原测试没坏**

Run: `../cv-engine/.venv/bin/pytest -v tests/security/test_transcript_masking.py`
Expected: 全部 PASS。

- [ ] **Step 5: 验证会红（变异检查）**：把 `[\s-]?` 改成 `-?` → space / plus86-space 红 → 复原复绿。

- [ ] **Step 6: 全量 + 提交**

Run: `./scripts/run_domain_tests.sh all`　Expected: 0 failed（报告生成、计划、大脑护栏里凡断言 `[已脱敏]` 的测试都要还绿）。

```bash
git add minna-core/minna/shared/privacy.py minna-core/tests/security/test_transcript_masking.py
git commit -m "fix(privacy): F22 D-F22-1 — mask mobile numbers typed with hyphens/spaces/+86 prefix (via TDD)"
```

---

### Task 5: F22 · 学号/订单号不再被误伤，敏感号码补专门规则（D-F22-2）

**Files:**
- Modify: `minna-core/minna/shared/privacy.py`
- Test: `minna-core/tests/security/test_transcript_masking.py`

**Interfaces:**
- Produces: `_PII_RULES` 顺序固定为 `mobile` → `macau_mobile` → `macau_landline` → `hk_intl` → `landline` → `id_card` → `email` → `bank_card`；`long_digits` 删除。各规则正则：
  - `macau_mobile`: `(?<!\d)(?:\+?853[\s-]?)?6\d{3}[\s-]?\d{4}(?!\d)`
  - `macau_landline`: `(?<!\d)(?:\+?853[\s-]?)?2[89]\d{2}[\s-]?\d{4}(?!\d)`
  - `hk_intl`: `(?<!\d)\+?852[\s-]?[2-9]\d{3}[\s-]?\d{4}(?!\d)`（必须带区号：不带区号的 8 位香港号码与学号无法区分，登记 known-issue）
  - `bank_card`: `(?<!\d)\d{16,19}(?!\d)`

- [ ] **Step 1: 写失败的测试**

```python
@pytest.mark.parametrize(
    "utterance",
    [
        "孩子学号 20250101，在三年级。",
        "订单号 123456789012 已付款。",
        "书单编号 860123456789012，下周到。",
    ],
    ids=["student-id-8", "order-12", "order-15"],
)
def test_long_digit_ids_not_false_positive(client, utterance):
    """D-F22-2: long digit runs that are not a phone / ID / card stay verbatim."""
    _, headers = login_and_consent(client, phone="+8617770088011")
    sid = _create_session(client, headers)

    res = client.post(
        f"/api/v1/sessions/{sid}/messages",
        json={"role": "parent", "content": utterance},
        headers=headers,
    )
    assert res.status_code == 200
    assert _stored_contents(sid)[-1] == utterance


@pytest.mark.parametrize(
    "utterance,expected",
    [
        ("卡号 6222020200112233445", "卡号 [已脱敏]"),  # 19 digits — used to rely on long_digits
        ("卡号 6222020200112233", "卡号 [已脱敏]"),    # 16 digits
        ("澳门手机 66123456", "澳门手机 [已脱敏]"),       # 8-digit Macau mobile
        ("澳门固话 28123456", "澳门固话 [已脱敏]"),       # 8-digit Macau landline
        ("+853 6123 4567", "[已脱敏]"),
        ("85361234567", "[已脱敏]"),
        ("香港 +852 9123 4567", "香港 [已脱敏]"),
    ],
    ids=["card-19", "card-16", "mo-mobile", "mo-landline", "mo-plus-space", "mo-contiguous", "hk-plus"],
)
def test_sensitive_numbers_stay_masked_without_long_digits(utterance, expected):
    """The other half of D-F22-2: dropping long_digits must not expose the
    numbers it was catching by accident (bank cards, Macau numbers)."""
    from minna.shared.privacy import redact_pii

    assert redact_pii(utterance) == expected


def test_redact_pii_is_idempotent_and_accepts_fullwidth_space():
    from minna.shared.privacy import redact_pii

    once = redact_pii("回拨 138\u30001234\u30005678")
    assert once == "回拨 [已脱敏]"
    assert redact_pii(once) == once
```

- [ ] **Step 2: 跑一遍确认是红的，且红的原因对**

Run: `../cv-engine/.venv/bin/pytest -v tests/security/test_transcript_masking.py -k "long_digit_ids or stay_masked or idempotent"`
Expected: `test_long_digit_ids_…` 3 个全 FAIL（被替换成 `[已脱敏]`）；`test_sensitive_…` 里 `mo-plus-space` FAIL（原样），其余 PASS；`idempotent` 的全角空格用例 FAIL。

- [ ] **Step 3: 最小实现**：按 Interfaces 重排 `_PII_RULES`，删 `long_digits`，更新文件头注释（银行卡、澳门/带区号号码现在有专门规则）。

- [ ] **Step 4: 跑一遍确认是绿的，且同文件原测试没坏**

Run: `../cv-engine/.venv/bin/pytest -v tests/security/test_transcript_masking.py`
Expected: 全部 PASS（含 `BANK_CARD` 19 位仍被脱敏的那两条老测试）。

- [ ] **Step 5: 验证会红（变异检查，两处）**

(a) 临时删掉 `bank_card` 规则 → `card-19` / `card-16` 两个参数红；(b) 复原后临时删掉 `macau_landline` 规则 → `mo-landline` 红。两处都复原后整文件复绿。三段输出都贴进报告。

- [ ] **Step 6: 全量 + 提交**

Run: `./scripts/run_domain_tests.sh all`　Expected: 0 failed。

```bash
git add minna-core/minna/shared/privacy.py minna-core/tests/security/test_transcript_masking.py
git commit -m "fix(privacy): F22 D-F22-2 — drop the >=7-digit catch-all; add bank-card / Macau / +852-prefix rules so student and order ids stay verbatim (via TDD)"
```

---

### Task 6: F22 · `put_memory` 写入前脱敏（D-F22-3）

**Files:**
- Modify: `minna-core/minna/shared/privacy.py`、`minna-core/minna/domains/session_center/service.py`
- Test: `minna-core/tests/security/test_transcript_masking.py`
- Modify: `docs/reports/sdd-tdd/known-issues.md`（登记口径扩大）

**Interfaces:**
- Produces: `privacy.redact_pii_deep(value: Any) -> Any` — `str` 过 `redact_pii`；`dict` 逐值递归（键不动）；`list`/`tuple` 逐元素递归（保持原类型）；其余类型原样返回。
- `put_memory`：`facts` 先过 `redact_pii_deep` 再 `json.dumps`；`summary` 先 `redact_pii` 再截断 1000 字。

- [ ] **Step 1: 写失败的测试**（文件顶部补 `import json`、`from minna.domains.session_center import service as center`）

```python
def test_put_memory_redacts_facts_and_summary(client):
    """D-F22-3: facts are literal parent-word fragments; nothing reaches
    session_memory until it has been through the same rule set as transcripts."""
    _, headers = login_and_consent(client, phone="+8617770088012")
    sid = _create_session(client, headers)

    center.put_memory(
        session_id=sid,
        stage="stage_4_advice",
        facts={
            "core_issue": "回拨 13812345678",
            "key_facts": ["电话 138-1234-5678", "孩子5岁"],
            "slots": {"child_age": "5岁", "relation_context": "妈妈 13912345678"},
            "turn_count": 3,
        },
        summary="家长留下手机号 13812345678",
    )

    memory = center.get_memory(sid)
    flat = json.dumps(memory, ensure_ascii=False)
    for raw in ("13812345678", "138-1234-5678", "13912345678"):
        assert raw not in flat, f"raw {raw} reached session_memory"
    assert memory["facts"]["core_issue"] == "回拨 [已脱敏]"
    assert memory["facts"]["key_facts"] == ["电话 [已脱敏]", "孩子5岁"]   # non-PII values stay verbatim
    assert memory["facts"]["slots"]["relation_context"] == "妈妈 [已脱敏]"
    assert memory["facts"]["turn_count"] == 3                               # non-string values untouched
    assert memory["summary"] == "家长留下手机号 [已脱敏]"


def test_internal_memory_write_endpoint_is_redacted(client, monkeypatch):
    """The brain reaches put_memory over the internal route; it gets the same treatment."""
    monkeypatch.setenv("MINNA_CORE_INTERNAL_TOKEN", "core-internal-token")
    _, headers = login_and_consent(client, phone="+8617770088013")
    sid = _create_session(client, headers)

    res = client.put(
        f"/api/v1/internal/sessions/{sid}/memory",
        json={"stage": "stage_4_advice", "facts": {"core_issue": "回拨 13812345678"}, "summary": "留 13812345678"},
        headers={"X-Internal-Token": "core-internal-token"},
    )
    assert res.status_code == 200, res.text
    assert "13812345678" not in json.dumps(center.get_memory(sid), ensure_ascii=False)
```

（内部路由的请求体形状以 `minna/domains/session_center/router.py` 的 `MemoryWriteRequest` 为准，动手前打开核对。）

- [ ] **Step 2: 跑一遍确认是红的，且红的原因对**

Run: `../cv-engine/.venv/bin/pytest -v tests/security/test_transcript_masking.py -k "put_memory or internal_memory_write"`
Expected: 两条都 FAIL 在「原号出现在 session_memory」。

- [ ] **Step 3: 最小实现**：按 Interfaces。`put_memory` 的 docstring 补一句「facts/summary 入库前脱敏」。

- [ ] **Step 4: 跑一遍确认是绿的**

Run: `../cv-engine/.venv/bin/pytest -v tests/security/test_transcript_masking.py tests/domains/test_session_center.py tests/domains/test_memory_commit.py`
Expected: 全部 PASS。

- [ ] **Step 5: 验证会红（变异检查）**：把 `redact_pii_deep(facts)` 改回 `facts` → 第一条红；把 `summary` 的 `redact_pii` 去掉 → 两条都红。复原复绿。

- [ ] **Step 6: 登记口径扩大**

`docs/reports/sdd-ttd/known-issues.md` 新增一节「口径变更带来的范围扩大」：原 P9（`docs/plans/milestone-1-alignment/plan.md` 约 257 行）把「从对话提炼出的内容」排除在原话范围外；飞书边界清单 D-F22-3 现要求 `put_memory` 脱敏，本任务按清单实现。**同时把 `test_transcript_masking.py` 文件头与 `test_text_chat_transcript_is_masked_before_persist` 的 docstring 里「回显脱敏文本」的错误描述改正为「回显原话、库里是脱敏文本」**（打开 `sessions_ledger/router.py` 的 `append_session_message` 核对后再改）。

- [ ] **Step 7: 全量 + 提交**

Run: `./scripts/run_domain_tests.sh all`　Expected: 0 failed。

```bash
git add minna-core/minna/shared/privacy.py minna-core/minna/domains/session_center/service.py \
  minna-core/tests/security/test_transcript_masking.py docs/reports/sdd-tdd/known-issues.md
git commit -m "fix(session_center): F22 D-F22-3 — put_memory redacts facts and summary before persisting (via TDD)"
```

---

### Task 7: F22 · AI 徽章三语文案（en-US / zh-TW 补测）

**Files:**
- Modify: `cv-engine/frontend/e2e/wp6-ai-badge.spec.ts`
- Create: `cv-engine/frontend/tests/unit/aiBadgeMessages.test.ts`

**Interfaces:**
- Consumes: `baseMessages`（`src/i18n/messages.ts`，纯数据，零依赖）；三个 locale 键 `'zh-CN'` / `'en-US'` / `'zh-TW'`。
- Produces: e2e 新增 describe `AI badge trilingual copy`，每个 locale 一条用例，名如 `AI badge copy is correct in en-US on all three session pages`。

- [ ] **Step 1: 写失败的 vitest**

```ts
// tests/unit/aiBadgeMessages.test.ts
import { describe, expect, it } from 'vitest'
import { baseMessages } from '../../src/i18n/messages'

const LOCALES = ['zh-CN', 'zh-TW', 'en-US'] as const
const KEYS = ['label', 'generated', 'note'] as const
const BARE_KEY = /^[a-z]+\.[a-zA-Z.]+$/

describe('parent.aiBadge copy', () => {
  for (const locale of LOCALES) {
    it(`has every aiBadge string filled in for ${locale}`, () => {
      const block = (baseMessages as Record<string, Record<string, unknown>>)[locale] as {
        parent: { aiBadge: Record<string, unknown> }
      }
      for (const key of KEYS) {
        const value = block.parent.aiBadge[key]
        expect(typeof value).toBe('string')
        expect((value as string).trim().length).toBeGreaterThan(0)
        expect(value).not.toMatch(BARE_KEY)
      }
    })
  }

  it('keeps the three locales distinct where the languages differ', () => {
    const pick = (locale: string, key: string) =>
      ((baseMessages as Record<string, unknown>)[locale] as { parent: { aiBadge: Record<string, string> } }).parent.aiBadge[key]
    expect(pick('zh-CN', 'label')).not.toBe(pick('en-US', 'label'))
    expect(pick('zh-CN', 'label')).not.toBe(pick('zh-TW', 'label'))
    expect(pick('en-US', 'generated')).toBe('AI-generated')
  })
})
```

- [ ] **Step 2: 跑一遍**　Run: `npm test -- tests/unit/aiBadgeMessages.test.ts`　Expected: PASS。这条是对现有文案的锁定测试，首次即绿属正常；验证它会红的办法在 Step 5。

- [ ] **Step 3: 写 e2e**

把现有第三条用例里合成 launch state 的那段提成文件内函数 `openAvatarCall(page, sessionId)`。新增：

```ts
const TRILINGUAL = [
  { storage: 'zh-CN', label: 'AI 数字人', generated: 'AI 生成', note: '不是 Dr Minna 本人' },
  { storage: 'zh-TW', label: 'AI 數位人', generated: 'AI 生成', note: '不是 Dr Minna 本人' },
  { storage: 'en-US', label: 'AI digital human', generated: 'AI-generated', note: 'Not Dr Minna in person' },
] as const
const BARE_KEY = /\b(?:common|locale|parent|admin|chat|u|auth)\.[a-zA-Z][a-zA-Z0-9]*(?:\.[a-zA-Z][a-zA-Z0-9]*)+/

test.describe('AI badge trilingual copy', () => {
  for (const locale of TRILINGUAL) {
    test(`AI badge copy is correct in ${locale.storage} on all three session pages`, async ({ page, request }) => {
      const { token } = await createConsentedParent(request)
      // Set the locale ourselves: setParentToken pins zh-CN.
      await page.addInitScript(([k, v]) => window.localStorage.setItem(k!, v!), ['minna_parent_token', token])
      await page.addInitScript(([k, v]) => window.localStorage.setItem(k!, v!), ['cyberverse.locale', locale.storage])

      for (const path of ['/parent/chat', '/parent/voice']) {
        await page.goto(path)
        const badge = page.getByTestId('ai-badge')
        await expect(badge).toBeVisible({ timeout: 15_000 })
        await expect(badge).toHaveText(locale.label)
        await expect(page.locator('body')).not.toContainText(BARE_KEY)
      }

      await openAvatarCall(page, `ai-badge-${locale.storage}-${Date.now()}`)
      await expect(page.getByTestId('avatar-call-ai-badge')).toHaveText(`${locale.label} ${locale.note}`)
      await expect(page.getByTestId('avatar-call-ai-tag')).toHaveText(locale.generated)
      await expect(page.locator('body')).not.toContainText(BARE_KEY)
    })
  }
})
```

- [ ] **Step 4: 跑 e2e**（18118 已由总控换成新代码）　Run: `npx playwright test e2e/wp6-ai-badge.spec.ts`　Expected: 原 3 条 + 新 3 条全过。若 `toHaveText` 因模板空白与拼接不符，只允许调整断言两端的空白处理，不许改文案或放宽成「包含」。

- [ ] **Step 5: 验证会红**：临时把 `messages.ts` 里 `en-US` 的 `aiBadge.label` 改成空串 → vitest 红；改成删掉该键 → `npm run type-check` 红。复原复绿。

- [ ] **Step 6: 前端闸 + 提交**

Run: `npm test && npm run type-check`　Expected: 0 失败、0 类型错误。

```bash
git add cv-engine/frontend/e2e/wp6-ai-badge.spec.ts cv-engine/frontend/tests/unit/aiBadgeMessages.test.ts
git commit -m "test(frontend): F22 AI badge — lock en-US / zh-TW copy on all three session pages (e2e + vitest)"
```

---

### Task 8: F14 · 并发同类型申请只成一条（D-F14-1）

**Files:**
- Create: `minna-core/alembic/versions/20261223_0012_deletion_request_open_unique.py`
- Modify: `minna-core/minna/db/models.py`（`DeletionRequest.__table_args__`）、`minna-core/minna/domains/parent_requests/service.py`
- Test: `minna-core/tests/domains/test_parent_requests.py`

**Interfaces:**
- Produces: 部分唯一索引 `uq_deletion_requests_open_parent ON deletion_requests (user_id, request_type) WHERE trigger = 'parent_request' AND status IN ('submitted', 'accepted')`；ORM 侧声明同一条 `Index(..., unique=True, postgresql_where=sa_text(...))`。
- Produces: `service._has_open_request(session, user_id: str, request_type: str) -> bool`（把现有的 SELECT 搬进来；测试靠替换它来卡住时间点）。
- `submit_request`：插入撞唯一索引时（`IntegrityError`）回滚并返回 `None`（路由照旧映射 409）。
- 迁移 revision `0012_deletion_open_unique`，`down_revision = "0011_parent_memory_off_periods"`。（注：完整名字 `0012_deletion_request_open_unique` 33 字符超出 Alembic 的 revision 长度上限，故文件名保留全名、revision 用截短形式——迁移文件头部注释有说明。）

- [ ] **Step 1: 写失败的测试**（顶部补 `import threading`、`from concurrent.futures import ThreadPoolExecutor`、`from db_helpers import db_rows`、`from minna.domains.parent_requests import service as parent_requests_service`）

```python
def test_concurrent_same_type_requests_yield_one_row(client, monkeypatch):
    """D-F14-1: two same-type submissions that both pass the open-check before
    either inserts. The partial unique index is what forbids the second row."""
    _, headers = login_and_consent(client, phone="+8613800177109")
    real_check = parent_requests_service._has_open_request
    both_checked = threading.Barrier(2)

    def checked_together(session, user_id, request_type):
        found = real_check(session, user_id, request_type)
        both_checked.wait(timeout=10)  # neither request inserts before both have looked
        return found

    monkeypatch.setattr(parent_requests_service, "_has_open_request", checked_together)

    def submit() -> int:
        return client.post("/api/v1/requests", json={"request_type": "delete"}, headers=headers).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        statuses = sorted(f.result(timeout=20) for f in [pool.submit(submit) for _ in range(2)])

    assert statuses == [201, 409]
    rows = db_rows("deletion_requests", where="trigger = 'parent_request'")
    assert len(rows) == 1 and rows[0]["status"] == "submitted"
```

- [ ] **Step 2: 跑一遍确认是红的，且红的原因对**

Run: `../cv-engine/.venv/bin/pytest -v tests/domains/test_parent_requests.py -k test_concurrent_same_type`
Expected: 先因为 `_has_open_request` 不存在而报 `AttributeError`——这不算有效的红。**先做 Step 3 里「抽出 `_has_open_request`」这一步纯重构**（不改行为），再跑：FAIL 在 `statuses == [201, 201]`、库里 2 行。

- [ ] **Step 3: 最小实现**

(a) 纯重构：把 SELECT 抽成 `_has_open_request`，`submit_request` 调它。(b) 迁移建索引 + ORM `__table_args__`。(c) `submit_request` 的 INSERT 包 `try/except IntegrityError: session.rollback(); return None`。迁移 docstring 写明：若线上已有重复的 open 申请，建索引会直接失败——这是有意的，先人工合并再上线。

- [ ] **Step 4: 升级测试库并确认绿**

Run: `../cv-engine/.venv/bin/alembic upgrade head && ../cv-engine/.venv/bin/pytest -v tests/domains/test_parent_requests.py`
Expected: 全部 PASS。

- [ ] **Step 5: 验证会红（变异检查）**：`alembic downgrade -1` 去掉索引 → Step 1 的测试红；`alembic upgrade head` 复原复绿。输出贴进报告。

- [ ] **Step 6: 全量 + 提交**

Run: `./scripts/run_domain_tests.sh all`　Expected: 0 failed（`tests/domains/test_school_id_indexes.py` 等索引相关测试要还绿）。

```bash
git add minna-core/alembic/versions/20261223_0012_deletion_request_open_unique.py minna-core/minna/db/models.py \
  minna-core/minna/domains/parent_requests/service.py minna-core/tests/domains/test_parent_requests.py
git commit -m "fix(parent_requests): F14 D-F14-1 — partial unique index on open parent requests; concurrent same-type submissions yield one row (via TDD)"
```

---

### Task 9: F14 · 删除申请受理后拦截家长（D-F14-2）

**Files:**
- Modify: `minna-core/minna/shared/identity.py`、`minna-core/minna/shared/deps.py`、`minna-core/minna/domains/auth_consent/service.py`
- Modify: `cv-engine/frontend/src/pages/parent/LoginPage.vue`、`cv-engine/frontend/src/i18n/messages.ts`（三个 locale 都要加）
- Test: `minna-core/tests/domains/test_parent_requests.py`

**Interfaces:**
- Produces: `identity.deletion_block_reason(user_id: str) -> str | None` — 账号 `status == 'deleted'` 返回 `"ACCOUNT_DELETED"`；存在 `trigger='parent_request' AND request_type='delete' AND status IN ('accepted','purged')` 的申请返回 `"ACCOUNT_DELETING"`；否则 `None`。
- `deps.get_current_actor`：查到用户后、状态检查之前，若 `role` 是家长且 `deletion_block_reason` 非 `None` → 401 `{"code": <reason>}`。
- `auth_consent.service.verify_parent_token`：同样的检查 → `ServiceError(401, reason)`。
- `auth_consent.service.login_with_phone`：找到已有账号后，若 `deletion_block_reason(row.id)` 非 `None` → `ServiceError(403, reason)`。
- 前端：`LoginPage.friendlyError` 增加 `ACCOUNT_DELETING` → `parent.login.errDeleting`、`ACCOUNT_DELETED` → `parent.login.errDeleted`；两个键三语文案：`删除申请已受理，账号停用中，如有疑问请联系学校。` / `此账号已删除，无法登录。`，繁体对应，英文 `Your deletion request has been accepted and the account is on hold. Contact your school if you have questions.` / `This account has been deleted and can no longer sign in.`

- [ ] **Step 1: 写失败的测试**

```python
def test_accepted_delete_blocks_new_writes(client, monkeypatch):
    """D-F14-2: once a delete request is accepted the parent can neither use
    an existing token nor sign in again; other parents are untouched."""
    monkeypatch.setenv("MINNA_CORE_INTERNAL_TOKEN", "core-internal-token")
    token = login_and_consent(client, phone="+8613800177110")[1]["Authorization"].removeprefix("Bearer ")
    headers = {"Authorization": f"Bearer {token}"}
    rid = _submit(client, headers, "delete").json()["id"]

    # Submitted but not accepted: the parent keeps using the app.
    assert _save_one_plan_ok(client, headers, "ses_w16_preq_open") == 200

    _, ops_headers = login_and_consent(client, phone="+8613800177111", role="ops")
    assert client.post(f"/api/v1/admin/requests/{rid}/accept", headers=ops_headers).status_code == 200

    # Every parent endpoint refuses the old token, with a code the UI can explain.
    blocked = client.post("/api/v1/plans", json=_plan_body("ses_w16_preq_blocked"), headers=headers)
    assert blocked.status_code == 401 and blocked.json()["detail"]["code"] == "ACCOUNT_DELETING"
    assert client.get("/api/v1/plans", headers=headers).status_code == 401
    assert client.get("/api/v1/requests/me", headers=headers).status_code == 401
    # The engine-facing verification refuses the same token.
    verify = client.post("/api/v1/internal/identity/verify", json={"token": token},
                         headers={"X-Internal-Token": "core-internal-token"})
    assert verify.status_code == 401
    # A fresh OTP sign-in is refused too.
    otp = client.post("/api/v1/auth/sms/verify",
                      json={"phone_e164": "+8613800177110", "otp_code": "123456"})
    assert otp.status_code == 403 and otp.json()["detail"]["code"] == "ACCOUNT_DELETING"

    # Controls: only-submitted and export-only parents are not affected.
    _, submitted_headers = login_and_consent(client, phone="+8613800177115")
    _submit(client, submitted_headers, "delete")
    assert client.get("/api/v1/plans", headers=submitted_headers).status_code == 200
    _, export_headers = login_and_consent(client, phone="+8613800177116")
    exp_id = _submit(client, export_headers, "export").json()["id"]
    client.post(f"/api/v1/admin/requests/{exp_id}/accept", headers=ops_headers)
    assert client.get("/api/v1/plans", headers=export_headers).status_code == 200
```

`_plan_body(session_id)` 返回现有 `_save_one_plan` 用的那个字典（把它改成接 `session_id` 参数），`_save_one_plan_ok` 返回状态码。内部校验接口的请求体形状以 `auth_consent/router.py` 的 `/api/v1/internal/identity/verify` 为准（动手前打开核对）。

- [ ] **Step 2: 跑一遍确认是红的，且红的原因对**

Run: `../cv-engine/.venv/bin/pytest -v tests/domains/test_parent_requests.py -k test_accepted_delete_blocks`
Expected: FAIL 在 `blocked.status_code == 401`（实际 200：申请保存成功）。

- [ ] **Step 3: 最小实现**：按 Interfaces 三处后端 + 前端两处文案。`verify_parent_token` 的 docstring 里「与 get_current_actor 同规则」这句保持为真。

- [ ] **Step 4: 跑一遍确认是绿的**

Run: `../cv-engine/.venv/bin/pytest -v tests/domains/test_parent_requests.py tests/domains/test_auth_consent.py tests/security/`
Expected: 全部 PASS（撤回同意的既有用例、越权用例都不能坏）。

- [ ] **Step 5: 验证会红（变异检查，三处各一次）**：分别去掉 `get_current_actor`、`verify_parent_token`、`login_with_phone` 里的检查 → 对应断言红。复原复绿，三段输出都贴进报告。

- [ ] **Step 6: 全量 + 前端闸 + 提交**

Run: `./scripts/run_domain_tests.sh all`；`cd ../cv-engine/frontend && npm test && npm run type-check`　Expected: 0 failed、0 类型错误。

```bash
git add minna-core/minna/shared/identity.py minna-core/minna/shared/deps.py minna-core/minna/domains/auth_consent/service.py \
  minna-core/tests/domains/test_parent_requests.py cv-engine/frontend/src/pages/parent/LoginPage.vue cv-engine/frontend/src/i18n/messages.ts
git commit -m "fix(auth): F14 D-F14-2 — an accepted delete request locks the parent out of every endpoint, the engine verify route and OTP sign-in (via TDD)"
```

---

### Task 10: F14 · 「执行删除」+ 二次确认 + 硬删（C-3 后端）

**Files:**
- Modify: `minna-core/minna/domains/parent_requests/{router,service}.py`、`minna-core/minna/domains/memory_commit/service.py`（新原因码）、`minna-core/minna/worker/data_purge.py`
- Modify: `minna-core/tests/domains/test_parent_requests.py`、`minna-core/tests/security/test_idor_and_isolation.py`
- Modify: `docs/api/openapi.json`（用脚本重导出）、`docs/reports/sdd-tdd/known-issues.md`
- Test: `minna-core/tests/domains/test_parent_requests.py`

**Interfaces:**
- Produces: `POST /api/v1/admin/requests/{request_id}/execute`，`require_roles(UserRole.OPS)`。
  - 请求体 `ExecuteRequest { confirm: StrictBool }`；响应 `ExecuteResponse { request: RequestEntry, purged_rows: dict[str, int], proof_files_removed: int }`。
  - 申请不存在 / 不是家长的删除申请 → 404 `REQUEST_NOT_FOUND`；状态不是 `accepted` → 409 `REQUEST_NOT_ACCEPTED`；`confirm` 为 `false` → 409 `CONFIRM_REQUIRED`（数据不动）；`confirm` 不是布尔或缺失 → 422。
- Produces: `service.execute_delete_request(request_id: str, *, actor_id: str) -> dict[str, Any]` — 抛 `LookupError`（→404）或 `ValueError`（→409）；成功返回 `{"request": <row dict>, "purged_rows": counts, "proof_files_removed": n}`。步骤顺序固定：
  1. 一个事务里 `SELECT … FOR UPDATE` 锁住申请行并复核 `status == 'accepted'`；
  2. `enqueue_purge_jobs_for_user(user_id, school_id, reason_code=REASON_PARENT_REQUEST)`（必须在删会话行之前，它要读 `chat_sessions`）；
  3. `fetch_user_proof_keys` → `purge_user_rows` → 删凭证文件；
  4. 同一事务里：`users.status='deleted'`、`consent_version=NULL`；`revoke_all_user_tokens`；申请置 `purged` + `completed_at`；写一条 `AuditLog(action='data_purge_completed', actor_id=<运营>, target_id=<家长>, detail={"purged_rows": counts, "trigger": "parent_request", "confirmed": True})`；commit。
- Produces: `memory_commit.service.REASON_PARENT_REQUEST = "parent_request"`。
- **下线清单（C-3）**：`parent_requests.service.fetch_accepted_delete_requests`、`parent_requests.service.pending_parent_delete_count`、`data_purge.process_pending_once` 里消费 accepted 申请的两行；相关 docstring 同步改掉。撤回同意路径（`trigger='withdraw_consent'`）一字不动。

- [ ] **Step 1: 写失败的测试**

```python
def _user_status(user_id: str) -> str:
    return db_scalar("SELECT status FROM users WHERE id = :uid", {"uid": user_id})


def _execute(client, request_id, ops_headers, confirm=True):
    return client.post(f"/api/v1/admin/requests/{request_id}/execute", json={"confirm": confirm}, headers=ops_headers)


def test_hard_delete_requires_confirm_then_blocks_login(client):
    """C-3: ops must execute explicitly, with a second confirmation; the
    account becomes a tombstone that no token, engine check or fresh OTP can get past."""
    uid, headers = login_and_consent(client, phone="+8613800177112")
    ops_uid, ops_headers = login_and_consent(client, phone="+8613800177113", role="ops")
    _, reviewer_headers = login_and_consent(client, phone="+8613800177114", role="reviewer")
    _save_one_plan(client, headers)
    rid = _submit(client, headers, "delete").json()["id"]

    # Not accepted yet: nothing can execute.
    assert _execute(client, rid, ops_headers).status_code == 409
    client.post(f"/api/v1/admin/requests/{rid}/accept", headers=ops_headers)

    # The worker no longer drains an accepted request — a human must execute it.
    data_purge.process_pending_once()
    assert _request_row(rid)["status"] == "accepted" and _plan_rows_for(uid) == 1

    # Only ops, and only with an explicit second confirmation.
    assert _execute(client, rid, headers).status_code == 403
    assert _execute(client, rid, reviewer_headers).status_code == 403
    refused = _execute(client, rid, ops_headers, confirm=False)
    assert refused.status_code == 409 and refused.json()["detail"]["code"] == "CONFIRM_REQUIRED"
    assert _plan_rows_for(uid) == 1 and _request_row(rid)["status"] == "accepted"   # refused => nothing happened
    assert client.post(f"/api/v1/admin/requests/{rid}/execute", json={"confirm": "true"}, headers=ops_headers).status_code == 422

    done = _execute(client, rid, ops_headers)
    assert done.status_code == 200, done.text
    assert done.json()["request"]["status"] == "purged" and done.json()["purged_rows"]["action_plans"] == 1
    assert _plan_rows_for(uid) == 0

    # Hard delete: the account is a tombstone. Old token, engine verify and a fresh OTP are all refused.
    assert _user_status(uid) == "deleted"
    gone = client.get("/api/v1/plans", headers=headers)
    assert gone.status_code == 401 and gone.json()["detail"]["code"] == "ACCOUNT_DELETED"
    otp = client.post("/api/v1/auth/sms/verify", json={"phone_e164": "+8613800177112", "otp_code": "123456"})
    assert otp.status_code == 403 and otp.json()["detail"]["code"] == "ACCOUNT_DELETED"

    # The audit trail names the ops who executed it.
    with get_session_factory()() as db:
        actor_id, detail = db.execute(
            text("SELECT actor_id, detail FROM audit_logs WHERE action = 'data_purge_completed' "
                 "AND target_id = :uid ORDER BY created_at DESC LIMIT 1"), {"uid": uid}).one()
    assert actor_id == ops_uid and detail["trigger"] == "parent_request" and detail["confirmed"] is True


def test_execute_delete_is_single_shot_and_retry_safe(client):
    uid, headers = login_and_consent(client, phone="+8613800177117")
    _, ops_headers = login_and_consent(client, phone="+8613800177118", role="ops")
    rid = _submit(client, headers, "delete").json()["id"]
    client.post(f"/api/v1/admin/requests/{rid}/accept", headers=ops_headers)

    assert _execute(client, rid, ops_headers).status_code == 200          # account had no data: still completes
    again = _execute(client, rid, ops_headers)
    assert again.status_code == 409 and again.json()["detail"]["code"] == "REQUEST_NOT_ACCEPTED"
    assert db_scalar("SELECT count(*) FROM audit_logs WHERE action = 'data_purge_completed' AND target_id = :uid",
                     {"uid": uid}) == 1


def test_execute_delete_queues_upstream_memory_purge(client):
    uid, headers = login_and_consent(client, phone="+8613800177119")
    _, ops_headers = login_and_consent(client, phone="+8613800177120", role="ops")
    client.post("/api/v1/sessions/admit", json={"mode": "text"}, headers=headers)
    rid = _submit(client, headers, "delete").json()["id"]
    client.post(f"/api/v1/admin/requests/{rid}/accept", headers=ops_headers)

    assert _execute(client, rid, ops_headers).status_code == 200
    purge_jobs = db_rows("memory_commit_jobs", where="user_id = :uid AND kind = 'purge'", params={"uid": uid})
    assert purge_jobs and all(row["status"] == "pending" and row["reason_code"] == "parent_request" for row in purge_jobs)
```

同时把 `test_delete_request_full_pipeline` 按 C-3 改写：第 4 步改为「worker 跑完后状态仍是 accepted、计划还在、家长 token 已被拒（401）」；第 5 步「导出申请独立」改用**另一位新家长**来验证（受理后永不被 worker 清理）。`test_legacy_withdraw_pipeline_untouched_by_parent_requests` 里对 `fetch_accepted_delete_requests` 的调用改成直接查库断言「撤回行不在 `trigger='parent_request'` 集合里」。

- [ ] **Step 2: 跑一遍确认是红的，且红的原因对**

Run: `../cv-engine/.venv/bin/pytest -v tests/domains/test_parent_requests.py -k "hard_delete or single_shot or queues_upstream"`
Expected: 三条都 FAIL 在 404（`/execute` 路由不存在）。

- [ ] **Step 3: 最小实现**：按 Interfaces。`data_purge._remove_proof_files` 从 `parent_requests.service` 调用时用函数内局部 import（`data_purge` 已经 import 了 `parent_requests.service`，顶层互相 import 会成环）。

- [ ] **Step 4: 跑一遍确认是绿的**

Run: `../cv-engine/.venv/bin/pytest -v tests/domains/test_parent_requests.py tests/domains/test_auth_consent.py`
Expected: 全部 PASS。

- [ ] **Step 5: 验证会红（变异检查，三处）**

(a) 路由里去掉 `confirm is False → 409` 那个分支 → `CONFIRM_REQUIRED` 断言红；(b) 去掉第 4 步的 `users.status='deleted'` → `ACCOUNT_DELETED` 断言红；(c) 去掉第 2 步排队 → `queues_upstream` 红。各自复原复绿，输出贴进报告。

- [ ] **Step 6: 越权清单 + 接口文档 + 登记**

- `tests/security/test_idor_and_isolation.py` 的 `_ADMIN_PROBES` 补三条（普通家长必须 403 `FORBIDDEN_ROLE`）：`("GET", "/api/v1/admin/requests", None)`、`("POST", "/api/v1/admin/requests/preq_fake/accept", None)`、`("POST", "/api/v1/admin/requests/preq_fake/execute", {"confirm": True})`。
- Run: `cd minna-core && ../cv-engine/.venv/bin/python scripts/export_openapi.py`（重导出），再跑 `--check` 应为 0。
- `docs/reports/sdd-tdd/known-issues.md` 登记：C-3 口径变更导致 `test_delete_request_full_pipeline` 第 4、5 步预期更新；旧的「受理后自动清理」已下线。

- [ ] **Step 7: 全量 + 提交**

Run: `./scripts/run_domain_tests.sh all`；仓库根 `./scripts/ci.sh`　Expected: 0 failed，契约闸（含 openapi `--check`）绿。

```bash
git add minna-core/minna/domains/parent_requests/router.py minna-core/minna/domains/parent_requests/service.py \
  minna-core/minna/domains/memory_commit/service.py minna-core/minna/worker/data_purge.py \
  minna-core/tests/domains/test_parent_requests.py minna-core/tests/security/test_idor_and_isolation.py \
  docs/api/openapi.json docs/reports/sdd-tdd/known-issues.md
git commit -m "feat(parent_requests): F14 C-3 — ops executes a parent delete with explicit confirmation; hard delete leaves a tombstone that refuses login; retire the auto-purge path (via TDD)"
```

---

### Task 11: F14 · 后台「数据申请」页 + 二次确认弹窗（C-3 前端）

**Files:**
- Create: `cv-engine/frontend/src/services/adminRequests.ts`、`cv-engine/frontend/src/pages/admin/DataRequestsPage.vue`
- Modify: `cv-engine/frontend/src/router/index.ts`、`src/components/admin/AdminLayout.vue`、`src/i18n/messages.ts`（三个 locale）、`src/pages/admin/UsersPage.vue`、`src/pages/parent/LoginPage.vue`
- Test: `cv-engine/frontend/tests/unit/adminRequests.test.ts`

**Interfaces:**
- Consumes: `request<T>(path, init)` 与 `AdminApiError`（`src/services/adminKnowledge.ts`）；Task 10 的三个接口。
- Produces（`adminRequests.ts`）：

```ts
export interface DataRequestRow { id: string; school_id: string; user_id: string; request_type: string; trigger: string; status: string; requested_at: string | null; completed_at: string | null }
export function listDataRequests(): Promise<{ requests: DataRequestRow[] }>            // GET /admin/requests
export function acceptDataRequest(id: string): Promise<DataRequestRow>                 // POST /admin/requests/{id}/accept
export function executeDataRequest(id: string, confirm: boolean): Promise<ExecuteResult> // POST /admin/requests/{id}/execute  body {confirm}
export function exportDataRequest(id: string): Promise<Record<string, unknown>>        // GET /admin/requests/{id}/export
```

- Produces: 路由 `/admin/requests`（name `admin-requests`，meta `admin.requests.kicker` / `admin.requests.title`）；侧栏在「用户管理」之后加一项 `admin.workbench.navRequests`，图标复用 `users`。
- 页面 `data-testid`：行 `dr-row-{id}`、状态 `dr-status-{id}`、受理 `dr-accept-{id}`、执行删除 `dr-execute-{id}`、下载导出 `dr-export-{id}`、弹窗 `dr-confirm-dialog`、确认按钮 `dr-confirm-execute`、取消 `dr-confirm-cancel`、结果提示 `dr-note`。**只有弹窗里的「确认执行」会发 `confirm: true`**；点「执行删除」只开弹窗。
- `UsersPage.vue`：`status === 'deleted'` 显示 `admin.users.deleted`（已删除），且不显示「启用/停用」「重置密码」「补分钟」三组操作。
- `LoginPage.friendlyError`：`ACCOUNT_DELETED` → `parent.login.errDeleted`（Task 9 已加键）。

- [ ] **Step 1: 写失败的 vitest**（照 `tests/unit/services-smoke.test.ts` 里 `vi.stubGlobal('fetch', …)` + `localStorage.setItem('minna_admin_token', …)` 的写法）

```ts
// tests/unit/adminRequests.test.ts
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

let fetchMock: ReturnType<typeof vi.fn>
beforeEach(() => {
  fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify({ requests: [] }), { status: 200 }))
  vi.stubGlobal('fetch', fetchMock)
  localStorage.setItem('minna_admin_token', 'ops-token')
})
afterEach(() => vi.unstubAllGlobals())

describe('adminRequests', () => {
  it('executeDataRequest posts an explicit confirm flag', async () => {
    fetchMock.mockResolvedValueOnce(new Response(JSON.stringify({ request: { id: 'preq_1', status: 'purged' }, purged_rows: {}, proof_files_removed: 0 }), { status: 200 }))
    const { executeDataRequest } = await import('../../src/services/adminRequests')
    await executeDataRequest('preq_1', true)
    const [url, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit]
    expect(url).toMatch(/\/admin\/requests\/preq_1\/execute$/)
    expect(init.method).toBe('POST')
    expect(JSON.parse(String(init.body))).toEqual({ confirm: true })
  })
  it('list and accept hit the documented paths with the admin token', async () => {
    fetchMock.mockResolvedValueOnce(new Response(JSON.stringify({ id: 'preq_1', status: 'accepted' }), { status: 200 }))
    const mod = await import('../../src/services/adminRequests')
    await mod.listDataRequests()
    await mod.acceptDataRequest('preq_1')
    const [listUrl, listInit] = fetchMock.mock.calls[0] as unknown as [string, RequestInit]
    const [acceptUrl, acceptInit] = fetchMock.mock.calls[1] as unknown as [string, RequestInit]
    expect(listUrl).toMatch(/\/admin\/requests$/)
    expect((listInit.headers as Record<string, string>).Authorization).toBe('Bearer ops-token')
    expect(acceptUrl).toMatch(/\/admin\/requests\/preq_1\/accept$/)
    expect(acceptInit.method).toBe('POST')
  })
})
```

- [ ] **Step 2: 跑一遍确认是红的**　Run: `npm test -- tests/unit/adminRequests.test.ts`　Expected: FAIL（模块不存在）。

- [ ] **Step 3: 实现 service + 页面 + 路由 + 侧栏 + 三语文案**

页面结构照 `UsersPage.vue`（`kpi-card` 汇总 + `wb-table`）；弹窗照 `ParentHeader.vue` 的撤回同意 sheet（`role="dialog" aria-modal="true"`、点遮罩或 Esc 关闭）。`admin.requests.*` 文案（三语）：侧栏「数据申请」；标题「数据申请」；副标题「家长提交的删除 / 导出申请。删除必须由运营执行，执行前需再次确认。」；列：家长 / 类型 / 状态 / 申请时间 / 操作；状态：待受理 / 已受理 / 已完成 / 已删除；按钮：受理 / 执行删除 / 下载导出；弹窗标题「确认执行删除？」，正文「将删除该家长的对话、计划、报告与记忆，并把账号标记为已删除。此操作不可撤销。」，按钮「取消」「确认执行」；成功提示「已执行删除（凭证文件 {n} 个已清除）。」；错误提示「操作失败：{msg}」「只有运营可以执行该操作。」

- [ ] **Step 4: 跑一遍确认是绿的**

Run: `npm test && npm run type-check`　Expected: 0 失败、0 类型错误。

- [ ] **Step 5: 验证会红**：把 service 里的 `confirm` 改成恒 `false` → vitest 红；把页面「确认执行」按钮改成直接调用 `executeDataRequest(id, false)` 不会让单测红（页面不在 vitest 范围）——所以这条由 Task 12 的 e2e 兜住，在报告里写明。

- [ ] **Step 6: 提交**

```bash
git add cv-engine/frontend/src/services/adminRequests.ts cv-engine/frontend/src/pages/admin/DataRequestsPage.vue \
  cv-engine/frontend/src/router/index.ts cv-engine/frontend/src/components/admin/AdminLayout.vue \
  cv-engine/frontend/src/i18n/messages.ts cv-engine/frontend/src/pages/admin/UsersPage.vue \
  cv-engine/frontend/src/pages/parent/LoginPage.vue cv-engine/frontend/tests/unit/adminRequests.test.ts
git commit -m "feat(admin): F14 C-3 — data-requests worklist with an explicit execute-delete confirmation dialog"
```

---

### Task 12: F14 · e2e：受理 → 执行删除 → 二次确认 → 家长被拦

**Files:**
- Create: `cv-engine/frontend/e2e/wp6-data-requests.spec.ts`
- Modify: `cv-engine/frontend/e2e/wp6-account-data.spec.ts`（补「连点两次只成一条」）

**Interfaces:**
- Consumes: `e2e/helpers.ts` 的 `createConsentedParent` / `staffLogin` / `setAdminToken` / `setParentToken`、常量 `BUSINESS`。
- Produces: 三条用例：`ops worklist accepts and executes a delete only after confirmation`、`parent is locked out once the delete request is accepted`、`double-clicking the delete request creates exactly one request`。

- [ ] **Step 1: 写 e2e**

```ts
// wp6-data-requests.spec.ts（要点；BUSINESS 等按 helpers.ts 实际导出名）
test('ops worklist accepts and executes a delete only after confirmation', async ({ page, request }) => {
  const parent = await createConsentedParent(request)
  const submitted = await request.post(`${BUSINESS}/requests`, { headers: { Authorization: `Bearer ${parent.token}` }, data: { request_type: 'delete' } })
  const rid = (await submitted.json()).id
  const opsToken = await staffLogin(request, 'ops')
  await setAdminToken(page, opsToken)
  await page.goto('/admin/requests')

  const row = page.getByTestId(`dr-row-${rid}`)
  await expect(row).toBeVisible({ timeout: 15_000 })
  await expect(page.getByTestId(`dr-status-${rid}`)).toHaveText('待受理')
  await page.getByTestId(`dr-accept-${rid}`).click()
  await expect(page.getByTestId(`dr-status-${rid}`)).toHaveText('已受理')

  await page.getByTestId(`dr-execute-${rid}`).click()
  await expect(page.getByTestId('dr-confirm-dialog')).toBeVisible()
  await page.getByTestId('dr-confirm-cancel').click()                       // cancel: nothing happens
  await expect(page.getByTestId('dr-confirm-dialog')).toBeHidden()
  await expect(page.getByTestId(`dr-status-${rid}`)).toHaveText('已受理')
  await expect(page.getByTestId(`dr-execute-${rid}`)).toBeEnabled()

  await page.getByTestId(`dr-execute-${rid}`).click()
  await page.getByTestId('dr-confirm-execute').click()
  await expect(page.getByTestId(`dr-status-${rid}`)).toHaveText('已删除', { timeout: 15_000 })
  await expect(page.getByTestId('dr-note')).toContainText('已执行删除')

  // The parent's token is dead.
  const gone = await request.get(`${BUSINESS}/plans`, { headers: { Authorization: `Bearer ${parent.token}` } })
  expect(gone.status()).toBe(401)
})
```

另两条：`parent is locked out once the delete request is accepted`（受理后家长带 token 打开 `/parent/account-data`，`ad-memory-card` 不再出现，`/requests/me` 返回 401 `ACCOUNT_DELETING`）；在 `wp6-account-data.spec.ts` 的 delete 用例里把单击改成 `dblclick()`，断言列表里只有一条「待受理」。

- [ ] **Step 2: 跑 e2e**（18118 已由总控换成含 Task 8–11 的代码）　Run: `npx playwright test e2e/wp6-data-requests.spec.ts e2e/wp6-account-data.spec.ts`　Expected: 全过。

- [ ] **Step 3: 验证会红**：临时把页面「确认执行」改成不发请求 → 第一条红在 `已删除`；复原复绿。

- [ ] **Step 4: 提交**

```bash
git add cv-engine/frontend/e2e/wp6-data-requests.spec.ts cv-engine/frontend/e2e/wp6-account-data.spec.ts
git commit -m "test(e2e): F14 C-3/D-F14-2/D-F14-1 — execute-delete confirmation flow, parent lock-out, double-click yields one request"
```

---

### Task 13: 规格与文档回填

**Files:**
- Modify: `specs/auth-consent/{acceptance-criteria,test-plan,test-matrix}.md`、`specs/safety-alerts/{acceptance-criteria,test-plan,test-matrix}.md`、`specs/brain/{acceptance-criteria,test-matrix}.md`
- Modify: `docs/requirements/REQ-auth-consent.md`、`docs/requirements/REQ-safety-alerts.md`、`docs/07_验收对照表.md`、`docs/reports/sdd-tdd/known-issues.md`

**Interfaces:**
- 新增 AC：
  - `specs/auth-consent`：**AC-AU-07**（F11 记忆开关：关闭期结束的会话不入长期记忆且重开后不补；PUT 只收布尔；关开关与结束并发不留任务）；**AC-AU-08**（F14 删除/导出申请：并发同类型只成一条；受理后家长全拒；运营执行删除须二次确认，硬删后登录被拒并留审计）。
  - `specs/safety-alerts`：**AC-SA-05** 改写为覆盖分隔符、长数字不误伤且敏感号仍脱敏、`put_memory` 脱敏；新增 **AC-SA-06**（AI 标识三语文案正确、无裸 key）。
  - `specs/brain` 的 **AC-BR-07**：去掉 F14 那一项，改为指向 AC-AU-08。
- 测试矩阵每行写真实测试名与层级；状态 PASS（e2e 行写 `e2e/<spec>`）。

- [ ] **Step 1: 写 AC 与矩阵**（上面的编号与内容）。
- [ ] **Step 2: 跑规格闸**　Run: `python3 scripts/check_spec_matrix.py --markdown`　Expected: 退出码 0，新增行全部解析到真实测试名。
- [ ] **Step 3: 验收对照表登记人工项**　在 `docs/07_验收对照表.md` 对应模块（账号与数据 / 安全与 AI 标识所在的小节）追加三条，状态 ⬜ 真机待验：「F11 通话中切后台再回来，开关与回访话术一致」「F14 连点两次提交申请只产生一条（浏览器模拟已过，真机待验）」「F22 通话页报手机号后归档转写无完整号码」。
- [ ] **Step 4: known-issues 补 P12 的八条新发现**（每条带证据位置 `文件:行号`，写之前打开核对）。
- [ ] **Step 5: 文档闸 + 提交**　Run: `./scripts/ci.sh`　Expected: 绿。

```bash
git add specs docs/requirements docs/07_验收对照表.md docs/reports/sdd-tdd/known-issues.md
git commit -m "docs(specs): milestone-1 day-3 boundary fixes — ACs, test matrices, known issues, manual acceptance rows"
```

---

### Task 14: 改前 / 改后对比图（真实运行）

**Files:**
- Create: `docs/reports/milestone-1/features/_day3-evidence/capture.py`、`docs/reports/milestone-1/features/_day3-evidence/render.py`、`docs/reports/milestone-1/features/_day3-evidence/README.md`
- Create: `docs/reports/milestone-1/features/{f11-记忆开关边界修复,f14-删除申请硬删与拦截,f22-入库遮蔽规则与AI标识}/{before,after}/*.png`

**Interfaces:**
- `capture.py`：用 `TestClient(create_app())` 对**它所在 `PYTHONPATH` 指向的那套代码**跑固定场景，结果以 JSON 打到 stdout。场景键固定：`D-F11-1` `D-F11-5` `D-F11-4` `D-F14-1` `D-F14-2` `C-3` `D-F22-1` `D-F22-2` `D-F22-3`。每个场景输出「输入 / 状态码或返回 / 库里的结果」三样，不含任何对话正文以外的敏感信息（测试数据均为假号段 `+86138/139/177xxxx`）。
- 「改前」= 基线提交 `24c9a80` 的独立 worktree `/tmp/minna-base` + 独立库 `minna_base_evidence`（在该 worktree 里 `alembic upgrade head` 到它自己的 head 0010）；「改后」= 本分支工作区 + 独立库 `minna_evidence`。两边各跑一次：`PYTHONPATH=<那套>/minna-core MINNA_DATABASE_URL=<那个库> cv-engine/.venv/bin/python capture.py > before.json`。
- 页面类（C-3 后台页、D-F14-2 家长被拦）用 Playwright 分别对着两套栈截图：改前栈 = `/tmp/minna-base` 的前端（`node_modules` 软链到主工作区）+ 18138 端口的后端；改后栈 = 主工作区 + 18118。视口：后台 1280×720，家长 375×812。
- `render.py`：把 `before.json` / `after.json` 渲染成每缺陷一张的对比卡 HTML，再用 Chrome headless 出 PNG：`"/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" --headless --disable-gpu --screenshot=<png> --window-size=1360,<高> file://<html>`。

- [ ] **Step 1: 写 `capture.py`**，先在「改后」这套跑通，逐场景核对输出与对应测试的断言一致。
- [ ] **Step 2: 建「改前」worktree 与库，跑出 `before.json`**；把两份 JSON 的差异逐条列进 README（哪几项从坏变好、哪几项本来就对）。
- [ ] **Step 3: 页面截图**（两套栈、同一脚本）。
- [ ] **Step 4: 渲染对比卡**，按缺陷分拣进三个功能目录的 `before/`、`after/`；每张图配一行图注（README 里）。
- [ ] **Step 5: 自检**：随机挑两张卡，用 `psql` 到对应的库复核卡片上的数字。提交：

```bash
git add docs/reports/milestone-1/features
git commit -m "docs(evidence): milestone-1 day-3 — before/after evidence for F11/F14/F22 (API+DB cards and page screenshots from real runs)"
```

---

### Task 15: 全量闸门、变异检查汇总、功能记录

**Files:**
- Create: `docs/reports/milestone-1/features/f11-记忆开关边界修复/report.md`、`…/f14-删除申请硬删与拦截/report.md`、`…/f22-入库遮蔽规则与AI标识/report.md`
- Modify: `docs/reports/milestone-1/report.md`（总表加三行）

- [ ] **Step 1: 全闸**　Run（仓库根）: `MINNA_DATABASE_URL='postgresql+psycopg://Apple@127.0.0.1:5432/minna_test' ./scripts/ci.sh --full`　Expected: 全绿；任何红都点名写进报告，不许略过。
- [ ] **Step 2: 清单 10 条「已覆盖」用例回归**：逐条跑并记录结果到三份 report 的「怎么验证的」栏（测试名照清单）。
- [ ] **Step 3: 三份六栏记录**（一句话效果 / 改前 / 改后 / 怎么验证的 / 提交号 / 没做的已知问题），「改前」「改后」各引用对应对比图文件名。
- [ ] **Step 4: 总表加三行**，状态如实（自动化完成；人工验收三条待真机）。
- [ ] **Step 5: 提交**　`git commit -m "docs(milestone-1): day-3 feature records (F11/F14/F22) with before/after evidence"`。

---

## 自检记录（写完计划后对照清单过一遍）

1. **清单覆盖**：周三 9 条「待改」→ Task 1–6、8–10 各一条；1 条「待写」→ Task 7；口径 C-3 → Task 10–12；清单外发现 → Task 13 的 known-issues。3 条人工验收 → Task 13 登记验收表（其中 1 条在 Task 12 做了浏览器模拟）。无遗漏。
2. **步骤可执行性**：每个测试步骤给了测试名与断言；每个代码步骤给了签名/SQL/状态码；每个验证步骤给了命令与预期输出。
3. **类型一致**：`_has_open_request`、`deletion_block_reason`、`execute_delete_request`、`redact_pii_deep`、`REASON_PARENT_REQUEST` 在定义任务与使用任务里名字一致；迁移链 0010 → 0011 → 0012。
4. **Review Focus**：五条各落到了具体任务的测试里。
5. **比例**：计划比代码长，是因为周三横跨后端三域、两条迁移、一个新后台页和 e2e；没有把实现正文抄进来。
