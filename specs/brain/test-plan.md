# 测试计划（brain）

| 层 | 位置 | 覆盖 |
|---|---|---|
| unit | `tests/domains/test_brain_state_machine.py`（47）、`test_brain_context_assembler.py`、`test_brain_guardrails.py`、`test_brain_guideline_router.py` | AC-BR-02/03 |
| unit | `test_brain_knowledge_deep.py`、`test_brain_lang_and_degrade.py`、`test_brain_leak_redline.py` | AC-BR-04/08 |
| unit | `test_brain_memory.py`、`test_brain_return_visit.py`、`test_brain_summary_channel.py` | AC-BR-06 |
| unit(前端) | `tests/unit/knowledge.test.ts`、`parentAuth.test.ts`（SSE 解析） | AC-BR-04/05 |
| 评测 | `minna-core/evals/`（回放+金标+阈值） | 质量参考非门禁 |
| e2e | `06-text-chat.spec.ts`（真 brain）、`wave14/16-citations-captions` | 端到端 |
