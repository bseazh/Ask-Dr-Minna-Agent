# E2E 入口说明（真实套件在 cv-engine/frontend/e2e，Playwright）

前置：brain:18100 + 业务API:18118(minna_e2e 库+种子) + （部分用例）引擎:18080。完整启动手册与已知环境限制见 `docs/reports/sdd-tdd/baseline-20261222.md`。跑法：`cd cv-engine/frontend && MINNA_DATABASE_URL=…minna_e2e MINNA_E2E_DATABASE_URL=… npx playwright test`。CI 里为手动/nightly 任务（需 secrets），不进 PR 门禁。
