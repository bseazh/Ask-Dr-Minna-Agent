# 规格：大脑问答（现状，:18100）

- 入口 `POST /v1/chat/completions`（OpenAI 兼容 SSE）；`X-Minna-Language` 三语人设；内部令牌 `Bearer BRAIN_INTERNAL_TOKEN`（app.py:730）。
- 四阶段状态机（Wave 15/16）：front gate 降噪 → 澄清（不污染）→ 共情一轮 → 挖掘/回答；短答白名单（年龄/角色等）直通并补槽位。证据：`tests/domains/test_brain_state_machine.py`（47 条）。
- 知识检索（OpenViking 云端）两段 meta：searching → citations（引用卡经脱敏）。云端 402/断连 → `KB_FALLBACK_MODE=local` 降级（`test_brain_lang_and_degrade.py`）。
- 记忆：长期记忆 + 会话记忆（`brain/memory.py`、`longterm_memory.py`）；提交任务走 worker（`memory_commit` 域）。
- 评测：`minna-core/evals/`（回放用例 + 检索金标 + 阈值闸），属质量评测非回归门禁。
