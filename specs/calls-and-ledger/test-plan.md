# 测试计划（calls-and-ledger）

| 层 | 位置 | 覆盖 | 环境 |
|---|---|---|---|
| unit | `minna-core/tests/domains/test_sessions_ledger.py`（21 条）、`test_phase5_session_baseline.py`、`test_voice_ledger_hooks.py` | AC-CL-1…4 | minna_test 库 |
| contract | `tests/contract/test_ledger_contract.py`、`test_rest_contract.py` | AC-CL-5 | 无（静态+openapi --check） |
| unit | `cv-engine/server/internal/api/ws_ledger_relay_test.go`、ws 包 | AC-CL-6 | 无 |
| unit | `cv-engine/frontend/tests/unit/services-smoke.test.ts` | AC-CL-7 入口 | vitest |
| e2e | `e2e/05-queue.spec.ts`、`e2e/08-avatar-entry.spec.ts` | AC-CL-1 端到端 | 完整栈 |

变异验证记录（2026-12-22）：改坏 agent.py `ledger_resume` 字面量 → `test_ledger_events_have_matching_internal_routes` 之外的 WS 契约链测试红；还原后全绿。
