# 测试计划（voice-trunk）

| 层 | 位置 | 覆盖 |
|---|---|---|
| unit(Go) | `internal/api/avatar_model_test.go`（3 条百度会话）、`session_trilingual_test.go`、`minna_test.go`、`handlers_test.go` | AC-VT-01/04/05 |
| unit(Go) | `internal/ws`（hub/agent_hub）、`internal/orchestrator/orchestrator_test.go`（房间生命周期） | AC-VT-02/08 |
| unit(Python) | `voice-agent/tests/test_agent_meta.py`（21 条，含 zero-change 兼容面）、`test_greeting_baseline.py` | AC-VT-03/06 |
| unit(前端) | `tests/unit/useChat.test.ts`（13 条） | AC-VT-03/06 |
| contract | `test_ws_message_contract.py`、`test_rest_contract.py` | AC-VT-01/02/03/08 |
| e2e | `07-voice-page.spec.ts`、`wave9-voice-and-upload.spec.ts` | 端到端（引擎通道 mock） |

变异验证记录（2026-12-22）：改坏 `useChat` kb_status 映射 → `useChat.test.ts` 红后复原；改坏 `normalizeMode`（放行 omni）→ `sessionLaunchState.test.ts` 红后复原。
