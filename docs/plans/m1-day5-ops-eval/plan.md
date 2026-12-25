# 里程碑一 · 周五（12-25：F25 评估导出 / F26 学校汇总与话术 / 前后测入口 / F24 备份演练）TDD 修复 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking. **本计划按用户指令采用并发执行：Task A/B/C 三个实现者同时派出（文件互不相交），各自完成后并发评审。**

**Goal:** 修完飞书清单 Day 5 的 7 条「待改」+ 2 条「待写」，实现 2 条已拍板口径（reviewer 放行评估数据、问卷门 +8），完整复跑 F24 备份演练并新增损坏备份拒绝测试，登记全部清单外新发现。

**Architecture:** 改动集中在 `minna-core`：`domains/survey_eval/`（reviewer、CSV 转义、窗口 +8、重生成频控与真实审计）、`domains/safety_admin/router.py`（学校 CSV 重写为 csv.writer+转义、阈值/人数上限）、新 `minna/shared/csv_safety.py`（公式注入转义helper）、`minna-core/scripts/pg_backup_restore_drill.sh`（--restore-from + 完整性预检）。前端仅一处一行修（评估导出防连点）。迁移 `0015_survey_updated_at`（重生成频控需要）。

**Tech Stack:** 同主仓。F24 演练在本机 PG14（用户 Apple）真跑。

**Spec:** 飞书清单 Day 5（wiki MUCnw2dAti5wtCkQoemcVa8xnKh rev 88）+ 两份并发审计（本计划附录坐标以审计为准，动手前打开核对）。

---

## 〇、裁决（用户已通过 grill-me 拍板）

| # | 裁决 | 内容 |
|---|---|---|
| RF1 | reviewer 放行 | `/admin/eval-data` 与 `/export` 角色依赖 OPS → **OPS+REVIEWER**（对齐全库惯例：F26 汇总/CSV、告警、凭证均为双角色）；家长仍 403。测试钉死三角色。 |
| RF2 | 问卷门 +8 | `survey_window` 默认「今天」从裸 UTC 改为 **UTC+8 锚点**（与试点门一致）；同步翻转测试 helper 及其 5 个调用点；边界测试用 `today=` 注入缝保持锚点无关。 |
| RF3 | F24 深度 | 完整复跑演练（本机 PG14 真跑：dump→恢复→计数对比）+ 新增损坏备份拒绝测试（需给演练脚本加 `--restore-from` 输入路径与 `pg_restore -l` 预检）。 |
| RF4 | 阈值/人数上限 | 新增上限 **100000**（>100000 → 422）：`alert_threshold`（D-F26-4）与 `member_cap`（审计同类新发现）各加守卫 + 测试。 |
| RF5 | 重生成频控 | 30 秒冷却：同 (user, kind) 30 秒内重复生成 → 429 `REGEN_RATE_LIMITED`；实现走 `0015_survey_updated_at` 迁移（UPSERT 写 updated_at，冷却按 updated_at 判）；审计 `regenerated` 改为真实值（UPSERT 插入/更新检测，`RETURNING (xmax = 0)`）。 |
| RF6 | 并发执行 | Task A/B/C 文件互不相交，三实现者同时派出、三评审并发；Task 0（共享 helper）先行串行；Task D（文档+证据+收尾）最后串行。 |
| RF7 | 交付 | 完成→合并 push main→飞书 wiki 汇报（延续本周模式）；**部署仍待授权**。 |

## Global Constraints

- 同周四批：TDD 铁律、变异检查、日志零正文、路由薄、迁移只加不改、改接口刷新 openapi、禁裸跑 verify_stage/minna_dev、不 push（总控统一）。
- 测试环境：`cd minna-core && export PYTHONPATH="$PWD" MINNA_DATABASE_URL='postgresql+psycopg://Apple@127.0.0.1:5432/minna_test'`；`../cv-engine/.venv/bin/pytest`；迁移后先 `../cv-engine/.venv/bin/alembic upgrade head`。

## Review Focus（最可能伤到人的五类输入）

1. CSV 转义只转字符串列不转整数列（负数计数不可能出现，但转义函数对 `-` 开头字符串加 `'` 前缀——Excel 显示多一个引号属预期行为，测试钉住）。
2. 问卷门 +8 后，既有 5 处 `_utc_today` 调用点若漏改一处，套件会在 UTC 16–24 点抖动（Task A 必须全量跑两遍验证）。
3. 重生成频控不能挡住**首次**发放（新用户首条不受冷却限制）。
4. reviewer 放行后，家长 403 与 ops 200 的既有断言必须原样保留。
5. 演练脚本 `--restore-from` 不得绕过清理 trap（损坏恢复失败后必须不留残留库）。

## 文件归属（并发不相交证明）

| 任务 | 生产文件 | 测试文件 |
|---|---|---|
| Task 0 | `minna/shared/csv_safety.py`（新） | `tests/shared/test_csv_safety.py`（新，目录不存在则连 `__init__` 一起建或按 pytest 根据配置放 tests/ 下——动手前看 tests/ 结构定） |
| Task A | `domains/survey_eval/{service,router}.py`、`shared/contracts.py`（如需常量）、迁移 0015、`db/models.py`（updated_at 列） | `tests/domains/test_survey_eval.py` |
| Task B | `domains/safety_admin/router.py`、`domains/sessions_ledger`（无——仅引用） | `tests/domains/test_school_summary_threshold.py`、`tests/domains/test_fixed_copy_pins.py`（新） |
| Task C | `minna-core/scripts/pg_backup_restore_drill.sh`、`docs/22_值守手册.md` | `tests/test_backup_drill.py`（新，放 tests/ 根——动手前核对 tests/ 布局；drill 测试是 subprocess 级，非域测试） |
| Task D | specs/、docs/requirements、docs/07、docs/reports、known-issues | — |

**交叉点**：Task A 与 B 都引用 `minna/shared/csv_safety.py`（Task 0 先行产出）；`known-issues.md` 只有 Task D 追加。确认无并发写冲突。

---

### Task 0: 共享 CSV 公式注入转义 helper（先行串行，~15 分钟）

**Files:** Create: `minna-core/minna/shared/csv_safety.py`；Create: `minna-core/tests/shared/test_csv_safety.py`（若 tests/ 无 shared 子目录，放 `tests/test_csv_safety.py` 并与既有布局一致——动手前 `ls tests/` 核对）

**Interfaces:** `escape_csv_cell(value: Any) -> str`：`str(value)` 后，首字符 ∈ `= + - @ \t \r` 时前缀 `'`，否则原样返回；None → `""`。

- [ ] Step 1 红测试：`=HYPERLINK("x")` → `'=HYPERLINK("x")`；`+86` → `'+86`；`-3` → `'-3`；`@cmd` → `'@cmd`；`深圳试点学校` → 原样；`123` → `"123"`（不加前缀）；`None` → `""`；空串 → `""`。
- [ ] Step 2 红 → Step 3 实现 → Step 4 绿 → Step 5 变异（去掉 `-` 前缀判断 → `-3` 用例红）→ 复原。
- [ ] Step 6 快闸 + 提交 `feat(shared): CSV formula-injection escape helper (via TDD)`。

### Task 1A: survey_eval 通道（并发一）：reviewer 放行 / CSV 转义落地 / 空导出 / 窗口边界 + KI-23 / 重生成频控与真实审计

**Files:** Modify: `minna-core/minna/domains/survey_eval/{service,router}.py`、`minna/db/models.py`（SurveyParticipation 加 updated_at）、Create: `alembic/versions/20261225_0015_survey_updated_at.py`；Test: `tests/domains/test_survey_eval.py`

**Interfaces:**
- 路由 `eval_data`/`export_eval_data`：`require_roles(UserRole.OPS, UserRole.REVIEWER)`（RF1）。
- `export_eval_csv`：每个单元格过 `escape_csv_cell`（Task 0 helper）。
- `survey_window` 默认 today：新 `_survey_today() = (_utcnow() + timedelta(hours=8)).date()`（RF2；docstring 注明与试点门 `_pilot_today` 同锚，各自部署物不互相 import）。
- 迁移 0015：`ALTER TABLE survey_participations ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ NOT NULL DEFAULT now()`；UPSERT 同时写 `updated_at = :now`。
- `issue_code(...)` 返回 dict 增加 `"regenerated": bool`：UPSERT 用 `RETURNING (xmax = 0) AS inserted` 判插入/更新；**重生成冷却**：行已存在且 `now - updated_at < REGEN_COOLDOWN_SECONDS (30)` → `SurveyError(429, {"code": "REGEN_RATE_LIMITED"})`（首条发放不受冷却限制）；router 审计 `detail={"regenerated": <真实值>}`。
- 下游测试翻转：`_utc_today` helper 改名/改锚为 +8（docstring 同步），5 个调用点全改。

- [ ] Step 1 红（按序）：a) `test_reviewer_can_read_eval_summary_and_export`（reviewer 200×2、家长 403 保持、ops 200 保持）；b) `test_csv_escapes_formula_leading_chars`（SQL 把 sz_pilot 名改成 `=HYPERLINK("x")` → 导出该单元格前缀 `'`；F26 学校 CSV 若同批已修则同断言，否则本任务只管 eval CSV）；c) `test_export_empty_school_list`（体内 `DELETE FROM schools` → body==表头一行 + 审计 school_count==0；与「有学校但零活动=全零行」区分断言）；d) `test_survey_window_day_boundaries`（service 层 `today=` 注入：started/ends 当天 in_window True、started−1/ends+1 False，issue 路径 403）；e) `test_regenerate_rate_limited_and_audited_truthfully`（monkeypatch `_utcnow`：t0 首发审计 regenerated=False；t0+5s 重生成 429；t0+31s 成功且审计 regenerated=True）。
- [ ] Step 2 跑红（a 红在 403；b 红在无前缀；c 预期绿=特性化，注明；d 红=无边界用例（先补断言再验证）；e 红=429 不存在 + regenerated 恒 False）。
- [ ] Step 3 实现（迁移 0015 → models → service → router → KI-23 锚点翻转 + 5 调用点）。
- [ ] Step 4 `alembic upgrade head` + 绿（全文件 + 全量跑**两遍**——第二遍防 UTC 16-24 点残余抖动）。
- [ ] Step 5 变异（三处：去 CSV 转义 → b 红；冷却改 0 → e 的 429 断言红；`regenerated` 改回恒 False → e 审计断言红）→ 复原绿。
- [ ] Step 6 快闸 + openapi --check + 提交 `feat(survey_eval): F25/F-前后测 — reviewer read access, CSV escaping, window boundaries on +8, regenerate cooldown with truthful audit (via TDD)`。

### Task 2B: safety_admin 通道（并发二）：学校 CSV 重写 + 转义 / 阈值与人数上限 / 固定话术逐字钉

**Files:** Modify: `minna-core/minna/domains/safety_admin/router.py`（CSV 重写 + 两处上限）、`cv-engine/frontend/src/pages/admin/EvalDataPage.vue`（导出防连点一行修：`exporting` ref + 按钮绑定，仿 AccountDataPage 的 `issuingKind` 模式；vitest 无法测页面组件——真机验收覆盖并在报告注明）；Test: `tests/domains/test_school_summary_threshold.py`、Create: `tests/domains/test_fixed_copy_pins.py`

**Interfaces:**
- `export_school_summary_csv` 重写：`csv.writer` + 每单元格 `escape_csv_cell`（表头不变，9 列不变）。
- 上限：`alert_threshold > MAX_ALERT_THRESHOLD (100000)` → 422 `INVALID_THRESHOLD`；`member_cap > MAX_MEMBER_CAP (100000)` → 422 `INVALID_MEMBER_CAP`（常量放 safety_admin 域或 contracts，动手前看放哪最顺）。
- `test_fixed_copy_literal_pins.py`（新文件，仿 `test_plans_reports.py:86-87` 强钉模式）：逐字 pin `TWO_MINUTE_REMINDER_COPY`、`AUDIO_CONTINUE_COPY`、`RETURN_GREETING_TEMPLATE`（已有强钉，测 `is` 同一性即可补）、`_DEFAULT_WELCOME_TEXT`、`EMERGENCIES` 四语（含 ≤60 汉字断言——四语 han 字数 41/41/41、英文 ≤200 字符；不含宣称词正则 `已报警|已通知|已联系|已经通知|已经联系|已上报|already (notified|contacted|reported)|have (notified|contacted|reported)`）、`EMERGENCY_COPY`（contracts.py:79-82 逐字 + 无宣称词——审计发现其零断言）。

- [ ] Step 1 红：a) `test_school_summary_csv_escapes_formula_leading_chars`（SQL 造一个 `=cmd` 开头的 school 行——注意 schools 无创建 API，直接 INSERT 测试行——导出该行首单元格带 `'` 前缀且整表仍可被 csv.reader 解析）；b) `test_threshold_upper_bound`（10**9 → 422 INVALID_THRESHOLD；100000 → 200）；c) `test_member_cap_upper_bound`（10**9 → 422 INVALID_MEMBER_CAP）；d) `test_fixed_copy_literal_pins.py` 全文件（先照现值写逐字断言 + ≤60 + 无宣称——**预期 GREEN**（现值已满足），变异在 Step 5 证明会红）。
- [ ] Step 2 跑红（a 红在无前缀；b/c 红在 200；d 绿=特性化，注明）。
- [ ] Step 3 实现（CSV 重写用 `io.StringIO` + `csv.writer` + escape；两处上限守卫）。
- [ ] Step 4 绿（本文件 + 既有 5 条阈值/CSV 测试不坏）。
- [ ] Step 5 变异：转义去掉 → a 红；上限去掉 → b/c 红；EMERGENCIES 任一话术加「已通知您」→ d 的无宣称断言红。复原绿。
- [ ] Step 6 快闸 + openapi --check + 提交 `fix(safety_admin): F26 D-F26-1/2/4 — school CSV via csv.writer with formula escaping, threshold/member_cap upper bounds, verbatim copy pins (via TDD)`。

### Task 3C: F24 备份演练（并发三）：--restore-from + 完整性预检 + 损坏拒绝测试 + 完整复跑 + 值守手册纠偏

**Files:** Modify: `minna-core/scripts/pg_backup_restore_drill.sh`、`docs/22_值守手册.md`；Create: `tests/test_backup_drill.py`（位置按 tests/ 布局核对）

**Interfaces:**
- 脚本新增 `--restore-from FILE`（互斥于默认自备份流程）：设置后跳过 dump 阶段，直接走恢复；恢复前加 `pg_restore -l "$DUMP_FILE" >/dev/null 2>&1 || fail "dump integrity check failed (pg_restore -l)"`。
- 既有行为保持：`set -euo pipefail`、trap 清理（失败不留 TEST_DB）、动态表清单、计数对比、`--report`。
- docs/22 纠偏四处（审计坐实）：§6 G-16 缺口段删除（重试+失败日志已上线，改为「上报失败会重试 3 次并留 ERROR 日志」）；§2 删除不存在的 `POST /api/v1/admin/alerts/trigger` 段；§2/§4 补一句「同会话同原因的重复告警在未归档期间自动合并为一条（0014 去重）」；§8 固定 14 表清单改为「以 `pg_backup_restore_drill.sh` 的动态清单为准（迁移新增表自动纳入）」。

- [ ] Step 1 红测试 `test_restore_aborts_on_corrupt_backup`（subprocess 跑脚本，env 全指向本机：`PG_BIN`（先 `ls /opt/homebrew/opt/postgresql@14/bin` 核实）、`PG_USER=Apple`、`SRC_DB=minna_e2e`、`TEST_DB=minna_drill_corrupt_test`、`--restore-from /tmp/构造的损坏.dump`（写入垃圾字节））：断言退出码非 0、stderr 含 `[FAIL]`、且 `psql` 确认 TEST_DB 不存在（trap 清理生效）。**先核对本机 bash 版本 ≥4（`bash --version`）与 PG_BIN 实际路径，写进报告。**
- [ ] Step 2 红（现状 `--restore-from` 不存在 → argparse/用法错误退出——也算非 0 但断言要区分：加一步先验证「用法错误」与「完整性拒绝」的 stderr 文案不同，修复后必须命中 `pg_restore -l` 的 FAIL 文案）。
- [ ] Step 3 实现（--restore-from + pg_restore -l 预检；不动其他逻辑）。
- [ ] Step 4 绿（损坏用例绿 + **正常流程回归**：不带 --restore-from 对 SRC_DB 完整跑一遍 → exit 0、计数全一致——这就是 RF3 的完整复跑，输出用 `--report` 存 `docs/reports/milestone-1/features/f24-备份恢复演练/drill-20261225.md`，并在 report.md 追加本次记录）。
- [ ] Step 5 变异（去掉 `pg_restore -l` 预检 → 损坏用例红在 pg_restore 阶段而非预检文案——两段文案不同可区分）→ 复原。
- [ ] Step 6 docs/22 四处纠偏 + 快闸 + 提交 `fix(drill): F24 D-F24-1 — --restore-from with integrity precheck, corrupt backup aborts cleanly; manual drift fixes (via TDD)`。

### Task 4D: 文档回填 + 证据 + 收尾（串行，最后）

**Files:** Modify: `specs/safety-alerts`（如有话术/CSV AC）、`specs/survey_eval`（如无 spec 集——动手前看 specs/ 是否有该域；无则按周四模式放 safety-alerts 或新建）、`docs/requirements/`、`docs/07_验收对照表.md`（4 条人工验收：F25 连点导出（浏览器防连点已修+真机待验）、F26 阈值刷新、前后测明文一次、F24 值守五步）、`docs/reports/sdd-tdd/known-issues.md`（登记审计新发现：F26 CSV 序列化脆弱（本批修）、审计 sz_pilot 归属、/survey 非家长角色可通行、阈值 PATCH 无审计、EvalDataPage 连点（本批修前端一行）、drill 脚本 bash≥4 依赖、手册漂移其余项）、`docs/reports/milestone-1/report.md` 总表、三份/四份功能记录（F25/F26/前后测/F24——更新既有 features 目录或新建，照六栏）

**Interfaces:** 证据：`_day5-evidence/` 仿 day4 模式（capture.py + DB 白名单守卫），场景键：`D-F25-1`（CSV 转义）、`reviewer`（三角色矩阵）、`D-PRE-1`（窗口四边界）、`D-PRE-3`（频控+真实审计）、`D-F26-2`（话术 ≤60+无宣称）、`D-F26-4`（上限）、`D-F24-1`（损坏拒绝）——7 键 × 改前(BASE=分支点)/改后；EvalDataPage 防连点为前端一行修（人工验收覆盖，不出卡）。

- [ ] Step 1 规格回填（新 AC/矩阵行，测试名逐一 grep 核对）→ `check_spec_matrix.py` exit 0。
- [ ] Step 2 known-issues 登记 + 07 表人工行。
- [ ] Step 3 证据 7 键 × 改前改后（BASE worktree=分支点+独立库@0014；HEAD 库升 0015）+ 渲染对比卡 + README；psql 抽验两卡。
- [ ] Step 4 功能记录（六栏）+ 总表三/四行 + `known-issues` 收尾。
- [ ] Step 5 `ci.sh --full` ALL GREEN + `check_spec_matrix` + `ci.sh` 快闸 + 提交。

---

## 自检记录

1. 清单覆盖：待改 7（D-F25-1→A；D-F26-1/2/4→B；D-PRE-1/3→A；D-F24-1→C）+ 待写 2（A）+ 人工 4（07 表登记，其中连点导出的根因前端一行修随 Task B/A? —— **修正：EvalDataPage 是后台页，归 Task B 顺带一行修**（其文件不属于 A/C，与 B 的 safety_admin 不同文件但同任务域））+ reviewer（A）+ KI-23（A）+ F24 复跑（C）。无遗漏。
2. 并发不相交：A=survey_eval+models+迁移；B=safety_admin+新测试文件+EvalDataPage.vue 一行；C=scripts+docs/22+新测试文件。共享依赖仅 Task 0 helper（先行）。models.py 只有 A 动。无冲突。
3. RF1–RF7 全部落任务。
