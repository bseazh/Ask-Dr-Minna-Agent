# 测试架构

## 分层与闸门（快闸=本地 pre-push + Actions；慢闸=Actions core job）

| 层 | 位置 | 数量（2026-12-22 基线） | 闸门 |
|---|---|---|---|
| unit | cv-engine/server（Go）、cv-engine/tests/unit、cv-engine/voice-agent/tests、cv-engine/frontend/tests/unit（vitest） | 103 + 93 + 72 + 78 | 快闸+Actions |
| integration | minna-core tests/integration+security（真库）；Go api 包 | 1 + 94 | Actions core / 本地 --full |
| contract | tests/contract（本仓顶层） | 9 | 快闸 |
| e2e | cv-engine/frontend/e2e（Playwright，26 文件 85 用例） | 83 过/2 环境受限 | Actions 手动任务 |
| 评测 | minna-core/evals（回放/金标/阈值） | 非门禁 | 手动 |

## 运行方式（唯一入口）

- 本地快闸：`scripts/ci.sh`（默认；改动路径无关的全量快速验证）
- 本地慢闸：`scripts/ci.sh --full`（含 minna-core 数据库闸）
- CI：`.github/workflows/ci.yml`（与 ci.sh 同一步骤集合）

## 铁律

1. minna-core 测试只走 `run_domain_tests.sh` 或显式 `MINNA_DATABASE_URL=…/minna_test`（**绝不** minna_dev，夹具清表）。本机 PG 角色是 `Apple`，CI 是 `postgres`。
2. 新测试必须先看过它失败（TDD：RED→GREEN→REFACTOR，见 AGENTS.md）。
3. 行为变更先改测试；规格与代码冲突登记 known-issues，不悄悄改预期。
4. e2e 依赖完整栈：见 `docs/reports/sdd-tdd/baseline-20261222.md` 的启动手册（含种子与 MINNA_E2E_DATABASE_URL 的坑）。
