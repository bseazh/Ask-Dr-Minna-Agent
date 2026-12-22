# 契约测试（pytest，秒级、无云凭据）

- `test_ws_message_contract.py`：浏览器↔引擎↔voice-agent 的 WS 消息链 + **client_media_ready 排队红线**
- `test_ledger_contract.py`：voice-agent↔minna-core 账本钩子路径与 `X-Internal-Token`
- `test_rest_contract.py`：前端引擎调用 ⊆ 引擎路由 + openapi 快照 `--check`
跑法：`cv-engine/.venv/bin/python -m pytest tests/contract`。改动任何一侧的路径/事件字面量前，先改这里（RED）。
