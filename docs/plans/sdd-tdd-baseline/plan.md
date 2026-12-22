# Plan：SDD+TDD 精简版落地（sdd-tdd-baseline · 锁定稿）

- 状态：**accepted（2026-12-22 grill-me 逐条裁决后锁定，本会话执行）**
- 前置盘点与全套版方案的历史：见 git 历史里本文件的 draft 版（全套 8 项），用户裁决改走精简版。
- 约束（不变）：不改业务逻辑与功能；不擅自重写/删除现有代码；不把 Bug 当正确行为（登记不修）；不虚构需求或测试结果；不改测试预期掩盖问题；先建立测试保护，再整理。

## 0 · grill-me 裁决（8 条，全部已确认）

| # | 问题 | 裁决 |
|---|---|---|
| 1 | 范围 | **精简版·带牙齿**：CI 闸 + 测试保护 + 核心 5 模块规格 + AGENTS 强制 TDD。**不做** 18 模块 × 4 文件的全套文档 |
| 2 | CI 位置 | **两处都装**：GitHub Actions（push 到 origin 自动跑）+ 本地 pre-push 钩子（同一脚本） |
| 3 | 钩子时长 | **快闸本地、慢闸云端**：本地约 3–5 分钟（Go、推理、voice-agent、前端、契约、文档闸，按改动路径跳过）；minna-core 数据库闸只在 GitHub Actions |
| 4 | 规格范围 | **核心 5 模块**（通话与账本、语音主干、登录与同意、大脑问答、安全告警）四件套；**导入**飞书里程碑一边界清单作 AC 来源，不重写 |
| 5 | 前端单测 | **纯逻辑层**：services / composables / utils 加 vitest（mock fetch/WS）；页面（红线区）不碰 |
| 6 | e2e | **本机实跑一次如实入档** + CI 手动/nightly 任务（需 secrets，不进 PR 门禁） |
| 7 | 目录整理 | **最小整理**：不搬任何源码/测试；新增顶层 tests/（地图+契约+夹具）、补域测试入口、测试辅助去重、修文档漂移 |
| 8 | 起点 | **清理分支先修 lockfile → 合并本地 main → 开 `chore/sdd-tdd-baseline`** |
| — | push | 用户未答 → **默认不 push**（main 与新分支都留本地；CI 工作流先落盘，用户 push 即生效）；执行人随时可问 |
| — | 执行人 | **本会话**（不再交执行会话） |

## 1 · 批次（每批一个 commit，闸全绿才进下一批）

### B0 止损（清理分支上）
1. `git checkout main -- cv-engine/frontend/package-lock.json`（恢复 `1c6a27c` 误删文件）。
2. `npm ci --ignore-scripts` 验证 lockfile 与 package.json 一致。
3. commit `fix(cleanup): restore frontend package-lock.json`。
4. `git checkout main && git merge --ff-only chore/codebase-cleanup-20261222`（清理分支领先 main，可快进）。
5. 开 `chore/sdd-tdd-baseline`，落本计划 commit `docs(sdd-tdd): lean plan locked`。

### B1 回归基线（保护先行的「保护」本体）
- 实跑并留档 `docs/reports/sdd-tdd/baseline-20261222.md`：Go（含 `-race`）、推理 pytest、voice-agent pytest（**先装其 venv**，首次真跑）、minna-core `run_domain_tests.sh all`、前端 type-check+build、Playwright e2e **尽力跑**（独立 minna_e2e 库 + brain token；跑不起来的 spec 逐条如实记录原因）。
- `tests/baseline.json`：机器可读汇总（套件→通过/失败/跳过/耗时）。
- 覆盖率只测不设门槛：`pytest-cov`（推理 + voice-agent）、`go test -coverprofile`。
- `docs/reports/sdd-tdd/known-issues.md`：失败/跳过逐条列名；里程碑一边界清单里的 31 条缺陷只做**种子登记**（标注「读代码推出，未复现」）。

### B2 测试保护（只加测试，不碰业务代码）
- **vitest 纯逻辑层**（新增 devDependencies：`vitest`；`npm run test`）：16 个 services + 2 个 composables + utils/sessionLaunchState 的单测（mock fetch/WS/localStorage）。
- **tests/contract/**（pytest，秒级、无云凭据）：
  1. WS 消息契约同步：扫描 Go（agent_hub/handlers）与 voice-agent（agent.py）与前端的 `text_input/interrupt/client_media_ready/ledger_*` 字面量，断言两侧集合一致 + 红线（`client_media_ready` 走 `EnqueueOrSend` 排队）在 Go 侧存在；
  2. REST 契约：前端 api.ts 的 4 个调用路径 ⊆ 引擎 router.go 注册路由（含 openapi 快照新鲜度：`export_openapi.py` 重导出 diff=0）；
  3. 账本钩子契约：voice-agent `ledger_client.py` 的路径/头 ⊆ minna-core sessions_ledger 路由（静态）。
- **验证会红**：每类契约测试写完后故意改坏一处生产字面量跑红、再复原，过程记入 test-plan。
- 新测试若暴露现有 bug：`xfail(strict=True)` + known-issues，不修不改预期。

### B3 规格（核心 5 模块 + 导入）
- `docs/requirements/`：README（编号规则+出处等级）、`REQ-{calls-ledger,voice-trunk,auth-consent,brain,safety}.md`、`open-questions.md`、`sources/milestone-1-boundary-checklist.md`（lark-cli **只读**导出飞书 wiki `MUCnw2dAti5wtCkQoemcVa8xnKh`）。
- `docs/specifications/`：README + 5 份规格 + `cross-service-contracts.md`（对齐 B2 三类契约）。
- `docs/architecture/`：README、`testing-architecture.md`、`repo-layout.md`（架构图引用 `docs/diagrams/arch-20261209/`，不重画）。
- `specs/<feature>/`×5：`{calls-and-ledger, voice-trunk, auth-consent, brain, safety-alerts}` 各 `spec.md / acceptance-criteria.md / test-plan.md / test-matrix.md`；每条 AC 标出处；里程碑一相关条目沿用清单编号与测试名；4 条已裁决未实现的口径变更标「待实现（口径已裁决）」进 RED 队列，**不混入绿基线**。
- `scripts/check_spec_matrix.py`：解析 `specs/*/test-matrix.md`，验证每条引用的测试名真实存在（grep 命中），输出覆盖率汇总；进快闸。
- `tests/README.md` + `unit/integration/contract/e2e/fixtures` 各 README（测试地图：每层在哪、怎么跑）。
- `docs/README.md` 注册三个新目录；`check_docs_index.py` 必须绿。

### B4 最小整理
- `run_domain_tests.sh` 补 5 个域入口（admin_users/memory_commit/parent_requests/session_center/survey_eval；`all` 行为不变）。
- 测试辅助去重、删**有证据**的死测试辅助（staticcheck U1000 -tests）；只动测试代码。
- 修文档漂移：AGENTS.md「8 个域」→11、`docs/08` 行数注记等。

### B5 CI + 本地钩子
- `scripts/ci.sh`：唯一入口；默认快闸（含 B2 契约 + B3 矩阵闸 + 文档索引 + lockfile 在位检查），`--full` 加 minna-core 数据库闸；按改动路径跳过无关步骤。
- `.github/workflows/ci.yml`：jobs = engine-go（vet+test -race+cover）、engine-python（protoc 29.3+pytest）、voice-agent（venv+pytest）、core（postgres service+alembic+域测试全量）、frontend（npm ci+type-check+vitest+build）、contract-docs；`workflow_dispatch` 的 e2e 任务（secrets 占位，不进门禁）。
- 本地钩子：`githooks/pre-push` → `scripts/ci.sh`；`git config core.hooksPath githooks` 激活（本机执行；服务器侧写明一条命令）。

### B6 AGENTS.md
- 新增「TDD 强制流程」：铁律（无先失败的测试不写生产代码；Bug 修复先写复现测试）、RED→GREEN→REFACTOR 各步验收、测试放哪（分层表）、新功能先补 `specs/<feature>/` 四件套并回填矩阵、提交前跑全量且任何红都要点名。
- 修漂移；原 Conventions 全部保留。

### B7 收尾
- 全量闸重跑 + `docs/reports/sdd-tdd/report.md`（前后数字、新增测试数、覆盖率表、known-issues、CI 未验证声明——工作流要等首次 push 才真跑）。

## 2 · 测试分层与闸门归属

| 层 | 位置 | 闸门 |
|---|---|---|
| unit | Go 原地 / cv-engine/tests/unit / voice-agent/tests / 前端（新增 vitest） | 快闸 + Actions |
| integration | minna-core tests/integration+security（真库）；Go api 包 | Actions（core job）；本地 `--full` |
| contract | `tests/contract/`（新增） | 快闸 |
| e2e | `cv-engine/frontend/e2e`（原地）；`tests/e2e/` 只放入口说明 | Actions 手动任务；本机入档 |
| fixtures | `tests/fixtures/`（新增跨组件样例：WS 消息、openapi 快照指针） | — |

安全红线（写进所有 README）：minna-core 测试只走 `run_domain_tests.sh` 或显式 `MINNA_DATABASE_URL=…/minna_test`；CI 用 `postgres/postgres`，本机用 `Apple`。

## 3 · 不做 / 风险
- 不修业务 bug、不物理迁移目录、不动红线目录（voice-agent 只加测试不改源码；页面不碰）。
- 风险：e2e 依赖 LiveKit/brain token → 尽力跑+如实记录；voice-agent venv 首装大依赖 → 后台装；文档索引硬约束 → 每批跑 `check_docs_index.py`。
- 回滚：每批一 commit 可单独 revert；B0 前已有标签 `pre-cleanup-20261222`。
