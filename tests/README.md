# 测试地图（本目录是跨层编排，不是测试搬家）

各组件的测试在组件内原地运行（工具链不同），本目录只放跨层的东西和「去哪跑」的地图。

| 层 | 真实位置 | 数量 | 怎么跑 |
|---|---|---|---|
| unit(Go) | `cv-engine/server/internal/**/*_test.go` | 103 | `cd cv-engine/server && go test -race ./...` |
| unit(推理) | `cv-engine/tests/unit/` | 95/2跳 | `cd cv-engine && .venv/bin/python -m pytest tests/unit` |
| unit(voice-agent) | `cv-engine/voice-agent/tests/` | 72 | `cd cv-engine/voice-agent && .venv/bin/pytest tests`（venv 建法见该目录 README；pip 需 legacy-resolver） |
| unit(前端) | `cv-engine/frontend/tests/unit/` | 78 | `cd cv-engine/frontend && npm test`（vitest） |
| integration | `minna-core/tests/integration/` + `tests/security/` + Go api 包 | 1+94+… | `minna-core/scripts/run_domain_tests.sh all`（真库） |
| contract | `tests/contract/` | 9 | `cv-engine/.venv/bin/python -m pytest tests/contract` |
| e2e | `cv-engine/frontend/e2e/`（Playwright） | 85 | 见 baseline-20261222.md 的栈启动手册 |
| fixtures | `tests/fixtures/` | 跨组件样例 | — |

- 回归基线数字：`tests/baseline.json`；叙事版：`docs/reports/sdd-tdd/baseline-20261222.md`
- 已知问题：`docs/reports/sdd-tdd/known-issues.md`（登记不修）
- 规格矩阵闸：`scripts/check_spec_matrix.py`（specs/<feature>/test-matrix.md 里的测试必须真实存在）
