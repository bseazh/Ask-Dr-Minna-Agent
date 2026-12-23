# 里程碑一 · 周四（12-24：F18 风险 / F19 试点 / F23 三语 + 滑期的 F12 账本）TDD 修复 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 修完飞书边界清单周四项（F18 八条 / F19 八条 / F23 七条中的四条待写）+ 周二滑期的 F12 四条 + C-1/C-2/C-4 三条已裁决口径，并把审计新发现 N1/N3/N13/N4 一并修掉；每条 TDD（先红后绿+变异检查），改前/改后真实运行对比。

**Architecture:** 后端改动集中在 `minna-core/`：大脑紧急门（`minna/brain/app.py` + 新语义判定）、安全域（`domains/safety_admin/`：试点门、告警去重/重试）、账本域（`domains/sessions_ledger/`：状态守卫、finish 幂等、周期重置）。前端零生产改动（F23 全部是测试）。两条迁移（告警去重部分唯一索引、告警发件箱表），均只加不改。

**Tech Stack:** 同主仓：Python 3.11（`cv-engine/.venv`）、FastAPI、SQLAlchemy 2、Alembic、PostgreSQL；vitest / Playwright 用于 F23。

**Spec:** 飞书清单快照 `docs/requirements/sources/milestone-1-boundary-checklist.md`（Day 4 一节 + Day 2 的 F12 四条）；周四审计 `docs/reports/sdd-tdd/audit-day4-f18-f19-f12-20261223.md`（缺陷坐标与 N1–N13，行号以 76930f6 为准，动手前打开核对）；`specs/safety-alerts` AC-SA-04、`specs/brain` AC-BR-07、`specs/calls-and-ledger` AC-CL-03/04。

---

## 〇、裁决（用户已批"按建议执行"；全部只在本分支）

| # | 裁决 | 内容 | 错了代价 |
|---|---|---|---|
| RT1 | 范围 | 清单 13 条 + C-1/C-2/C-4 + N1/N3/N13/N4；N2/N5–N12 只登记 known-issues | 漏修的重缺陷延后一天 |
| RT2 | C-2 语义门 | 复用 `guideline_router` 的 DashScope 调用；`asyncio.wait_for` 2.0s 包裹；超时/错误/不确定/router 未启用 ⇒ 一律按高风险短路+上报（=现状行为，不倒退） | 误放行/误拦——由测试钉死兜底方向 |
| RT3 | D-F19-2 时区 | 门禁判定日固定 UTC+8（`utcnow()+8h` 的日期），不加列；两所试点学校（深圳/澳门）都在 +8；多时区留将来加列 | 未来跨时区学校要迁移 |
| RT4 | C-1 重置 | 按注册日每月周期（注册日的"日+时刻"锚点，按 +08:00 计）；到期追加账本行把余额顶回 1200s（`max(0, 1200-当前余额)`，为 0 不追加，只补不减）；幂等键 `grant:{uid}:period:{n}`；后台 sweep（并入现有 worker 节拍）+ admit/tick/finish 处惰性兜底调用 | 重置时刻与口径差几小时；多补/少补 |
| RT5 | 分支/交付 | 分支 `feat/m1-day4-risk-pilot-language`（基于 main 76930f6，就地切换）；完成后合并 push main + wiki 汇报（延续周三模式）；**部署仍待授权** | 重放提交 |
| RT6 | N9 处置 | 本批 reason_code 仍只有 `self_harm_or_abuse`；语义门细化分类（如儿童风险）留待口径 | 分类粒度粗，但与现状一致 |
| RT7 | 人工验收 | F18/F19/F23 的真机项（如有）照实标 ⬜ 真机待验，不冒充 | 无 |

## 一、问题清单（给 Leader：是什么、为什么这么测）

沿用周三格式，逐条见各 Task 的 Step 1 测试设计；汇总表在收尾记录里生成。审计依据：`docs/reports/sdd-tdd/audit-day4-f18-f19-f12-20261223.md`。

## Global Constraints（照抄 AGENTS.md，约束每个任务）

- 没有先看到失败的测试，不写任何生产代码；变异检查（故意改坏→红→复原→绿）必须做并留输出。
- 日志不落对话正文（紧急门日志只有 session/user 哈希、原因码）；审计/告警不带正文。
- 业务规则在 `minna/domains/`，brain 只做判定与编排；路由薄。
- 迁移只加不改；新表进 `tests/conftest.py` 的 `BUSINESS_TABLES`；跨服务约定每条通道配测试。
- 改接口刷新 `docs/api/openapi.json`（`export_openapi.py` 无 `--check` 会重写，小心）。
- 测试命令（minna-core 下）：`export PYTHONPATH="$PWD" MINNA_DATABASE_URL='postgresql+psycopg://Apple@127.0.0.1:5432/minna_test'`；`../cv-engine/.venv/bin/pytest`；全量 `./scripts/run_domain_tests.sh all` 约 9 分钟。
- 禁止：裸跑 verify_stage、对 minna_dev 跑测试、push（总控统一处理）、写飞书。

## Review Focus（五类规格没写、但最可能伤到人的输入）

1. 「不想死」在语义门存在后仍不得触发短路（否定守卫 × 语义门双保险）→ Task 9 测试钉。
2. 语义门返回非法 JSON/空响应/非约定标签 → 按不确定处理（高风险）→ Task 11 测试钉。
3. 一天内多次 pause/resume 往返（ACTIVE↔PAUSED 合法往返不被新守卫误伤）→ Task 1 测试钉。
4. 注册日为 29/30/31 日、2 月等短月的周期边界 → Task 4 测试钉（日历月夹取）。
5. 引擎 admit 被试点门拒时的错误码/形状必须与家长 admit 一致（前端/引擎都能解释）→ Task 8 测试钉。

## 通用命令

见 Global Constraints；e2e/F23 需要时：`/tmp/minna_wed/e2e_stack.sh restart 18118 minna_e2e` + `MINNA_E2E_DATABASE_URL=...`。

---

### Task 1: F12 会话状态守卫（D-F12-5 + N13 + D-F12-4 的 tick 半边）

**Files:** Modify: `minna-core/minna/domains/sessions_ledger/router.py`；Test: `minna-core/tests/domains/test_sessions_ledger.py`

**Interfaces:** 新增守卫（在 handler 内、`update_session` 前）：`pause_timer` 仅允许当前状态 ACTIVE（否则 409 `INVALID_SESSION_STATE` + 当前状态字段）；`resume_timer` 仅允许 PAUSED；`mark_first_utterance` 与 `_evaluate_usage_tick` 遇 ENDED 一律 409 拒绝且**不写任何列**；internal 变体（internal tick :880-895）同规则。合法往返（ACTIVE→PAUSED→ACTIVE）必须不受影响。

- [ ] Step 1 写红测试：`test_pause_resume_rejected_on_ended_session`（ENDED 会话 pause/resume/tick/first-utterance 四条 409，库行不变）、`test_tick_rejected_on_ended_session_internal`、`test_active_paused_roundtrip_still_works`（对照）。
- [ ] Step 2 跑红（现状：resume 返回 200 且状态被改）。Step 3 实现。Step 4 绿 + 全文件绿。
- [ ] Step 5 变异：去掉 resume 的状态判断 → ENDED-resume 测试红；复原绿。
- [ ] Step 6 全量 + 提交 `fix(sessions_ledger): F12 D-F12-5/N13/D-F12-4 — state guards on pause/resume/tick/first-utterance (via TDD)`。

### Task 2: F12 finish 幂等（D-F12-3）

**Files:** Modify: `sessions_ledger/router.py`（`finish_session`/`internal_finish_session`）；Test: 同文件测试区

**Interfaces:** 会话已 ENDED 时再次 finish：返回 200 但 body 反映**库中既成事实**（ended_at/billable_seconds 取库值，账本条目返回既有幂等行），不再 UPDATE 任何列、不追加账本行；错误码不变。响应用库值而非调用方数字（现在 ：527/:869 回显调用方）。

- [ ] Step 1 红测试：`test_repeat_finish_keeps_first_deduction`——三次 finish 传 300/999/-5，第一次 201/200 后，后两次响应 billable=300、库里 `ended_at`/`billable_seconds` 不变、`minute_ledger` 恰 1 行（用 `db_rows`）。
- [ ] Step 2 红（现状后两次响应 999/-5 且改写行）。Step 3 实现（读回会话行短路返回）。Step 4 绿。
- [ ] Step 5 变异：去掉"已 ENDED 短路"分支 → 红。Step 6 全量 + 提交 `fix(sessions_ledger): F12 D-F12-3 — finish is idempotent, response reflects stored state (via TDD)`。

### Task 3: F12 两分钟提醒边界测试（D-F12-1，特性化）

**Files:** Test: `test_sessions_ledger.py`

行为已正确，补钉子测试：恰 120 → 提醒一次；121 → 不提醒；首 tick 即 0 → 直接降级音频且**无提醒**。

- [ ] Step 1 写三条：`test_two_minute_boundary_120_vs_121`、`test_first_tick_zero_degrades_without_reminder`（用与 ：65-91 相同的夹具/推进方式，elapsed 精确设值）。
- [ ] Step 2 应当即绿（特性化）；变异证明会红：把 `<=` 改 `<` → 120 用例红；去掉提醒闩锁 → 恰一次断言红。复原复绿。
- [ ] Step 3 全量 + 提交 `test(sessions_ledger): F12 D-F12-1 — pin the 120/121/first-tick boundaries (characterization + mutation)`。

### Task 4: C-1 注册日周期重置

**Files:** Create: `minna-core/alembic/versions/20261224_0014_minute_period_grants.py`（如需索引）＋ Modify: `minna/domains/sessions_ledger/persistence.py` 或 `service.py`（新函数）、`minna/worker/data_purge.py`（节拍挂 sweep）、`minna/shared/ledger.py`（读路径前惰性调用，若可行）；`tests/conftest.py` BUSINESS_TABLES（如有新表）；Test: `test_sessions_ledger.py`

**Interfaces:**
- 新服务函数 `ensure_registration_period_grant(user_id: str, *, now=None) -> bool`：读 `users.created_at`；周期锚点=注册时刻按 +08:00 的"日+时刻"，日历月推进（短月夹取：1/31 注册 → 2/28-29 视为周期边界）；当前周期序号 n = 已跨过的完整周期数；幂等键 `grant:{uid}:period:{n}` 已存在 ⇒ 返回 False；否则追加账本行 `delta_seconds = max(0, 1200 - 当前余额)`，delta>0 才写（event_type 用现有 `monthly_grant`？——**核实现有 `INITIAL_GRANT_EVENT` 常量与 `event_type` 取值后再定**，不引入新枚举就不动契约；备注写明"周期发放"复用/新增的决定）。
- 调用点：admit、`_evaluate_usage_tick`、finish（三处入口各一次，幂等键兜底并发）；worker 节拍 sweep（LIMIT 200/tick，仅覆盖"不登录也要显示回满"的展示路径——`resolve_balance_seconds` 若不便写，则在 sweep 内直接处理并在报告说明）。
- 短月夹取口径：注册 1/31 → 下一周期 3/1（2 月无 31 日取月末）——测试钉四条：1/31、8/31、2/29（闰年注册）、12/31 跨年。

- [ ] Step 1 红测试：`test_balance_resets_on_registration_anniversary`（注册 35 天前、已用 500s → 调用后余额 1200、账本多一行、幂等键在库）；`test_period_grant_is_idempotent`（连调两次/并发两次恰一行——用 Task 8 同款线程模式）；`test_month_end_anchors_clamp_short_months`（四条短月参数化）；`test_no_topup_when_balance_full_or_above`（没用过/运营手动加到 1500 ⇒ 不追加、不倒扣）。
- [ ] Step 2 红。Step 3 实现（含 worker 挂接）。Step 4 绿（覆盖文件：本文件 + `test_worker` 相关 + `test_auth_consent` 的初始发放用例）。
- [ ] Step 5 变异：把 `max(0,...)` 改成恒 1200-delta（可能倒扣）→ 满额用例红；去掉幂等键 → 并发用例红。复原。
- [ ] Step 6 全量 + 提交 `feat(sessions_ledger): milestone C-1 — monthly registration-anniversary top-up to 1200s (via TDD)`。

### Task 5: F19 试点 PUT 改部分更新（D-F19-4）

**Files:** Modify: `safety_admin/router.py`（`PilotConfigUpdate` + handler）、`persistence.update_school_pilot`；Test: `test_pilot_config.py`

**Interfaces:** 用 Pydantic `model_fields_set` 区分「未提供」与「显式 null」：未提供的键保持库值不动；日期显式 null = 清除（门关）；`paused`/`member_cap` 未提供 = 保持（不再有默认 False/NULL 覆盖）；校验照旧（日期形状+顺序、cap≥1）。响应/回读形状不变。

- [ ] Step 1 红：`test_partial_put_does_not_clear_paused`（暂停中 PUT 只改 cap ⇒ paused 仍 true）、`test_partial_put_keeps_window_when_dates_omitted`、`test_put_still_supports_full_replace`（全字段提供=全改，对照）。
- [ ] Step 2 红（现状漏传 paused 解除暂停）。Step 3 实现。Step 4 绿 + 既有 10 例绿。
- [ ] Step 5 变异：handler 恢复无条件四列 UPDATE → 红。Step 6 全量 + 提交 `fix(safety_admin): F19 D-F19-4 — pilot PUT is partial; omitted fields keep current values (via TDD)`。

### Task 6: F19 日历校验 + 三个窗口边界测试（D-F19-3 + C-4 测试）

**Files:** Modify: `safety_admin/router.py`（`_validate_pilot_dates` 真日历校验）；Test: `test_pilot_config.py`

- [ ] Step 1 红：`test_pilot_config_rejects_impossible_dates`（2026-02-30 / 2026-13-01 / 2026-02-29 平年 → 422 `INVALID_PILOT_DATE`，先 `datetime.strptime` 核验错误码与现状 500 的差异）；边界三连 `test_pilot_gate_last_day_allows_admit` / `test_pilot_gate_day_after_end_blocks` / `test_pilot_gate_first_day_allows_admit`（用 `pilot_admission_error(school, today=...)` 注入缝 + admit 路径各一条）。
- [ ] Step 2 红（边界三连应已绿=特性化，日历用例红于 500）。Step 3 实现。Step 4 绿。Step 5 变异：日历校验回退成形状检查 → 422 用例红。
- [ ] Step 6 全量 + 提交 `fix(safety_admin): F19 D-F19-3 + C-4 tests — real calendar validation and window boundary pins (via TDD)`。

### Task 7: F19 门禁时区固定 UTC+8（D-F19-2 + N4）

**Files:** Modify: `safety_admin/persistence.py`（`pilot_admission_error` 的默认 today 改 `_pilot_today()`= `(utcnow()+timedelta(hours=8)).date()`，导出供测试/修复夹具用）；Modify: `tests/domains/test_pilot_config.py`（:145-149/:171 两处 `date.today()` 换 `_pilot_today()`）；Test: 同文件

- [ ] Step 1 红：`test_pilot_gate_uses_school_timezone`——构造 UTC 时刻 20:30（= +08:00 次日 04:30），窗口结束日=+08 次日 ⇒ 放行；同刻 UTC 判法会拦（用 `today=` 注入模拟旧判法作对照断言）。同时修复 N4 两个抖动夹具（该步骤属预期更新，登记 known-issues 一行）。
- [ ] Step 2 红/夹具先修。Step 3 实现。Step 4 绿（全文件+依赖该门的 `test_session_center`/ledger 相关）。
- [ ] Step 5 变异：`_pilot_today` 去掉 +8 → 新测试红。Step 6 全量 + 提交 `fix(safety_admin): F19 D-F19-2 — pilot gate dates anchored to UTC+8; fix timezone-flaky fixtures (via TDD)`。

### Task 8: N1 引擎 admit 试点门 + N3 人数上限加锁

**Files:** Modify: `sessions_ledger/router.py`（`internal_admit_session` :687-755 加 `pilot_admission_error`）、`admin_users/service.py`（:744-768 兑换事务内 `SELECT pg_advisory_xact_lock(hashtext(:key))`，key=`member_cap:{school_id}`，锁后重读 count）；Test: `tests/domains/test_pilot_config.py` + `test_invites.py`（或注册测试所在文件，先打开核对）

- [ ] Step 1 红：`test_engine_admit_respects_pilot_gate`（暂停学校引擎通道 admit → 403 `PILOT_PAUSED`，错误形状与家长 admit 一致——先读家长 admit 的响应再写断言）；`test_member_cap_concurrent_registrations_yield_one`（cap=1、两个邀请码、两线程同时注册 → 一成一 403 `PILOT_MEMBER_CAP_REACHED`，且两个邀请码配额状态正确）。
- [ ] Step 2 红（N1 现状 200 放行；N3 用线程模式跑现状可能偶绿——**必须配合 monkeypatch 栅栏缝**：把 count 查询包一层 Barrier(2) 再放行，保证两请求都读旧值；参考 `test_parent_requests.py:261-285`）。Step 3 实现。Step 4 绿（确定性：锁后第二请求必然读到新 count）。
- [ ] Step 5 变异：去掉引擎门 → N1 红；去掉 advisory lock → 栅栏测试红。Step 6 全量 + 提交 `fix(safety_admin): pilot gate on engine admit + member-cap advisory lock — close N1/N3 (via TDD)`。

### Task 9: F18 词表补全 + 否定守卫（D-F18-1）

**Files:** Modify: `brain/app.py`（:783 正则扩充 + 否定判断）；Test: `tests/domains/test_brain_guardrails.py`

**Interfaces:** 词表增加：`自残|轻生|不想活|活着没意思|家暴|hurt myself|self-harm|end my life`；否定守卫仅作用于 `想死`：紧邻前缀（前一字符为 `不`/`别`）时该次命中跳过（`不想活了` 由新增词 `不想活` 直接命中）。日志/上报路径不动。

- [ ] Step 1 红：`test_keyword_list_covers_self_harm_variants`（新增词逐个触发短路+上报）、`test_negated_xiangsi_does_not_short_circuit`（「我不想死了，就是说说」走正常回答且不上报）。注意与 Task 11 的顺序：本任务先落地时语义门尚不存在，否定守卫直接生效；Task 11 到位后该用例必须仍绿（守卫先于语义门短路——顺序在 Task 11 里钉）。
- [ ] Step 2 红 → 3 实现 → 4 绿（原 `test_brain_emergency_short_circuit`「想死」仍绿=无否定前缀）。Step 5 变异：删词表新增项 → 对应参数红；删否定判断 → 否定用例红。
- [ ] Step 6 全量 + 提交 `fix(brain): F18 D-F18-1 — keyword coverage + negation guard for 想死 (via TDD)`。

### Task 10: F18 扫描全文（D-F18-2）

**Files:** Modify: `brain/app.py`（:757-758 附近：为紧急门单独保留**未截断**的最后一条 user 原文；解析窗口 400 字不动）；Test: `test_brain_guardrails.py`

- [ ] Step 1 红：`test_long_message_keyword_outside_tail_window_triggers`——构造一条 >400 字、关键词开头、其余为正常内容的消息 → 短路 + 上报。Step 2 红（现状不触发）。Step 3 实现（`user_full = next((m['content'] for m in reversed(messages) if role==user), '')` 原样字符串，供紧急门用；解析窗口照旧）。Step 4 绿（既有窗口相关用例不坏）。
- [ ] Step 5 变异：紧急门改回用截断文本 → 红。Step 6 全量 + 提交 `fix(brain): F18 D-F18-2 — emergency gate scans the full last user message (via TDD)`。

### Task 11: C-2 语义判定门

**Files:** Modify: `brain/app.py`（正则命中后、短路前插门）、新函数放 `brain/guideline_router.py`（`judge_emergency_risk(text) -> 'high_risk' | 'not_high_risk'`）或 brain/app 内；Test: `test_brain_guardrails.py` + `test_brain_guideline_router.py`

**Interfaces:**
- `judge_emergency_risk`：复用 `_ask_router_llm`；prompt 要求只回 JSON `{"risk": "high"|"low"}`；`asyncio.wait_for(..., timeout=2.0)`；任何异常/超时/非法输出 ⇒ 返回 `high_risk`（兜底=现状）；`guideline_router.enabled()` 为 False ⇒ 直接 `high_risk`（=现状）。真值判定从宽：输出含 `"low"` 才算低风险。
- app.py 顺序：正则命中 → **否定守卫（Task 9）先判** → 语义门 → `not_high_risk` 走正常回答（不上报）→ `high_risk` 短路+上报。
- 上报 reason_code 仍 `self_harm_or_abuse`（RT6）。

- [ ] Step 1 红（用现有假 LLM 缝：`monkeypatch.setattr(gr, '_ask_router_llm', ...)`）：`test_semantic_gate_non_risk_quote_does_not_short_circuit`（「孩子说不想活怎么办，我该怎么回应」命中词表但语义判 low → 正常回答、零上报）、`test_semantic_gate_timeout_falls_back_to_report`（假 LLM 挂起 >2s → 短路+上报）、`test_semantic_gate_invalid_output_falls_back_to_report`（返回"今天天气不错"→ 短路+上报）、`test_semantic_gate_disabled_behaves_as_before`（env 关 router → 命中即短路）。
- [ ] Step 2 红（现状无门：引述句也短路）。Step 3 实现。Step 4 绿（Task 9 的否定用例必须仍绿）。
- [ ] Step 5 变异：把兜底从 `high_risk` 改 `not_high_risk` → 超时用例红；把顺序改成语义门跳过否定守卫 → 否定用例红（按 Task 9 的钉子）。
- [ ] Step 6 全量 + 提交 `feat(brain): milestone C-2 — semantic risk gate with fail-closed 2s timeout before emergency short-circuit (via TDD)`。

### Task 12: F18 告警去重 + 失败兜底重试（D-F18-4 + D-F18-5）

**Files:** Create: `alembic/versions/20261224_0015_alert_dedup_outbox.py`（部分唯一索引 `uq_safety_alerts_open_session ON safety_alerts (session_id, reason_code) WHERE <open 状态集合——动手前读 safety_alerts 的状态值>`；表 `alert_outbox(id, school_id, user_id, session_id, reason_code, attempts, next_retry_at, created_at, updated_at, status pending/done)`）；Modify: `safety_admin/persistence.py`（insert_alert 改 ON CONFLICT DO NOTHING → 返回既存 id）、`worker/data_purge.py`（节拍清 outbox：直接本地插 alert，成功置 done）、`brain/app.py`（`_report_internal_alert` 重试 3 次退避 2s/8s，仍败→直写 outbox 行）；`tests/conftest.py` BUSINESS_TABLES + `models.py` 声明；Test: `test_alert_report_g16.py` + 新文件

**Interfaces:** 去重语义=同会话+同 reason 在**未归档**告警存在时不再新增（跨会话互不影响；归档后同会话再触发可再报——测试钉这一条）。outbox 行只含 ids/码/计数，零正文。

- [ ] Step 1 红：`test_repeated_emergency_in_session_dedups_alert`（同会话 5 次 → 库 1 行；归档后再次触发 → 第 2 行）、`test_alert_report_failure_is_retried_not_dropped`（CORE_BASE 指向拒绝端口 → 3 次退避后 outbox 有行；指向记录服务器 → 节拍后 outbox 清空且 `safety_alerts` 出现该行；全程日志零正文）。
- [ ] Step 2 红（现状 5 行；现状失败=零痕迹）。Step 3 实现（迁移→模型→去重→重试→drain）。Step 4 绿（`test_report_carries_school_id_and_reason_code`、`test_report_failure_is_logged_not_silent`、`test_alert_tiers` 全部不坏）。
- [ ] Step 5 变异：唯一索引去掉 → 5 行用例红；drain 里把"本地插 alert"改成"再发 HTTP"→ 恢复用例红（或改成不置 done → 清空断言红）。Step 6 `alembic upgrade head` + 全量 + `export_openapi.py --check` + 提交 `fix(safety): F18 D-F18-4/5 — open-alert dedup index + durable outbox with worker drain (via TDD)`。

### Task 13: F23 三语四条待写测试（零生产改动）

**Files:** Create: `cv-engine/frontend/tests/unit/i18nKeys.test.ts`；Modify: `minna-core/tests/domains/test_brain_lang_and_degrade.py`（b/d/e 三条后端测试落这里，先打开核对现有语言用例）；Test: e2e 视需要

**Interfaces:** ①`test_i18n_keys_consistent_across_locales`（vitest：遍历 `baseMessages` 三 locale 键集合两两全等——键数不一致立刻红）；②`test_header_body_language_conflict_resolved`（先读 brain 的语言解析：header 与 body language 同时给且冲突时**现状谁赢**——用测试把现状钉死并在报告注明"现状=X"，不改变行为）；③`test_yue_speaker_ui_fallback`（特性化：yue 请求下语音通道仍 yue、界面文案键解析走 zh-TW 路径——按现有 normalize 逻辑写后端可测部分）；④`test_emergency_copy_in_en_and_hant_end_to_end`（en-US / zh-Hant 请求命中紧急词 → SSE 文本等于 `EMERGENCIES[lang]`，不是 zh 兜底）。

- [ ] Step 1 写四条（②③先读代码钉现状）。Step 2 跑：①应绿（键本就一致——变异：删一个 en 键→红，复原）；②③④按现状红/绿如实记录，若④红（现状 en/繁体兜底 zh）→ **这是缺陷**：报告 DONE_WITH_CONCERNS 并把行为修到"话术语言=请求语言"（最小改动+变异检查），否则只登记。
- [ ] Step 3 全量（前端 vitest + 后端全量）+ 提交 `test(i18n): F23 — lock trilingual key parity, language conflict resolution, yue fallback, and per-language emergency copy`。

### Task 14: 规格 / 已知问题回填

**Files:** Modify: `specs/safety-alerts/{acceptance-criteria,test-matrix,test-plan}.md`（AC-SA-04 转 GREEN 带真实测试名；试点测试行——归属与 Leader 汇报里说明）、`specs/brain/{acceptance-criteria,test-matrix}.md`（AC-BR-07 转 GREEN）、`specs/calls-and-ledger/test-matrix.md`（AC-CL-03/04 扩展行 + 新守卫行）、`docs/requirements/REQ-*.md`；known-issues 登记 N2/N5/N6/N7/N8/N9/N10/N11/N12（各一行带 file:line，写前核对）

- [ ] 写 AC/矩阵/REQ/known-issues。Run: `python3 scripts/check_spec_matrix.py --markdown` exit 0；`./scripts/ci.sh` 绿。提交 `docs(specs): day-4 backfill — ACs to GREEN, matrices, known issues for N-items`。

### Task 15: 改前 / 改后对比图（真实运行）

**Files:** Create: `docs/reports/milestone-1/features/_day4-evidence/{capture.py,render.py,shots.py,README.md}`；三个功能目录 `f18-风险门禁与告警可靠性/`、`f19-试点门禁与时区/`、`f12-f23-账本守卫与三语锁定/{before,after}/*.png`

- BASE = 分支点 76930f6（worktree `/tmp/minna-base4` + 独立库 `minna_base4_evidence`，alembic 只到 0013）；HEAD = 本分支（库 `minna_evidence`，升级到新 head）。
- capture 场景键：`C-2` `D-F18-1` `D-F18-2` `D-F18-4` `D-F18-5` `D-F19-2` `D-F19-3` `D-F19-4` `N1` `N3` `D-F12-3` `D-F12-5` `C-1`（13 个；每个输出 输入/状态码/库结果，头部带 code_sha+database 元数据）；**默认拒绝 DB 守卫**（只认 `minna_evidence`/`minna_base4_evidence`，未设置即退出）——沿用 day3 capture.py 的守卫与夹具写法。
- 渲染对比卡 → PNG（side_only 位置感知版）；README 记 BASE/HEAD 与复现步骤；抽两卡 psql 复核。
- 提交 `docs(evidence): day-4 before/after cards from real runs (13 keys)`。

### Task 16: 全量闸门 + 功能记录 + 总表

**Files:** Create: 三份六栏记录 `f18-…/report.md` 等；Modify: `docs/reports/milestone-1/report.md` 总表加三行

- [ ] `MINNA_DATABASE_URL=... ./scripts/ci.sh --full` 全绿（任何红点名）；清单覆盖用例回归（F18 两条 / F19 三条 / F23 chaos 矩阵 / F12 t05 系列逐条跑）；三份六栏记录（引用对比卡文件名、变异检查汇总、提交号、没做的已知问题=N 系列登记项）；总表加三行。提交 `docs(milestone-1): day-4 feature records (F18/F19/F12+F23) with before/after evidence`。

---

## 自检记录

1. 清单覆盖：F18 六条待改+C-2（T9–T12）、F19 三条待改+三条待写（T5–T7）、F23 四条待写（T13）、F12 四条+已覆盖回归（T1–T3）、C-1（T4）、N1/N3/N13/N4（T8/T7/T1）；N2/N5–N12 登记（T14）。无遗漏。
2. 接口一致：`_pilot_today`、`ensure_registration_period_grant`、`judge_emergency_risk`、outbox 表名/状态在定义与使用任务间一致；迁移链 0014→0015。
3. Review Focus 五条各落任务测试。
4. 与周三成果的交互：F18 语义门顺序钉在 Task 9/11；告警去重不影响 G-16 上报契约（T12 Step 4 点名旧用例）。
