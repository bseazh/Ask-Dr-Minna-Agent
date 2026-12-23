# Known Issues（2026-12-22 基线登记）

规则：这里只登记，不修。每条都要有证据位置；修复走独立 intent / 修复批。**禁止把这里的条目当正确行为写进测试预期。**

## 来自本次基线实跑

| # | 严重度 | 现象 | 证据 | 备注 |
|---|---|---|---|---|
| KI-1 | 低 | `catalog.ts toMediaUrl` 的行为与自身 docstring 不符：只给 `/api/` 前缀的链接加 `/business-api` 前缀；裸 `/media/...` 原样返回；已带 `/business-api/` 前缀的会**双重前缀**。 | `tests/unit/catalog.test.ts`（以 KI-1 注释钉住现状） | 种子目录 e2e「zero 404s」通过 → 现网无实伤；修前先确认后端 play-url 实际返回形态 |
| KI-2 | 中 | e2e `wave10:119` / `wave16` 断言通话页状态胶囊时引用 `欢迎词` 状态，该状态已随 2026 清理（spec C6）删除；且两条用例依赖真实引擎（18080）。 | `cv-engine/frontend/e2e/wave10-full-modules.spec.ts:119` | 修法=正则去掉「欢迎词」+ e2e 栈补引擎进程（启动手册待补引擎一步）；在引擎 e2e 可跑前这两条按「环境受限」记录 |
| KI-3 | 低 | `cv-engine/voice-agent` 里裸跑 `pytest` 会拾取上级 `cv-engine/pyproject.toml` 的 `testpaths=["tests"]` → 收集的是推理测试而非 voice-agent 测试（README 的 `.venv/bin/pytest -v` 实际跑错套件）。 | 本基线运行记录（--cov 报 unrecognized arguments + rootdir 显示 cv-engine/pyproject.toml） | 修法（B4 候选）= voice-agent 下加 `pytest.ini`（空 testpaths + asyncio 配置）；显式 `pytest tests` 不受影响 |
| KI-4 | 低 | voice-agent 依赖安装用 pip ≥24 默认 resolver 会 `dependency-resolution-too-deep` 失败，需要 `--use-deprecated=legacy-resolver`。 | 本基线安装日志 | README 安装指引补一句；或后续给 requirements 加下界 |
| KI-5 | 信息 | `docs/08` 仍写 minna_run.py「111 行」，现为 107 行（历史注记）。 | `docs/08_部署与测试入口.md` | 文档漂移，B4 顺手修 |
| KI-6 | 信息 | 根 `AGENTS.md` 写「业务规则按 8 个域分目录」，实际 11 个域。 | `AGENTS.md` vs `minna-core/minna/domains/` | 文档漂移，B4 修 |

## 来自里程碑一边界清单的缺陷种子（31 条，读代码推出、未复现）

出处：飞书 wiki `MUCnw2dAti5wtCkQoemcVa8xnKh`「〇、已发现缺陷」节（只读导入，未逐条验证）。最致命几条：F18 关键词只扫每条消息末 400 字 + 词表缺「自残/不想活」；F22 带分隔符手机号不脱敏 + `put_memory` 绕过 `redact_pii`；F12 对已结束会话 tick/resume 非法跃迁；F09 直接说《书名》两道门放行（`test_brain_leak_redline.py:254` 空断言）。**处理原则：谁动那个模块，谁先用失败测试复现（RED），再修（GREEN）——不在本批动。**
**已修（2026-12-23，TDD）**：F09 三条（D-F09-1 裸书名两道门、D-F09-3 短 slug、D-F09-5 晚到 citations 回填）已按清单测试名落成 RED→GREEN，见 `specs/brain` 与 `specs/voice-trunk` 矩阵。其余 28 条仍未复现。

## 本次已修复（不属于遗留，记录备查）

- 清理分支 B3 误删 `cv-engine/frontend/package-lock.json` → commit `e704722` 恢复并 `npm ci` 验证。
- 清理 B3 重写 `sessionLaunchState.ts` 时丢失 `loadSessionLaunchState` 的 `avatar_enabled` 回读 → 新单测当场抓住，B2 已修复（保留原行为）。

## 口径变更带来的范围扩大（2026-12-23，D-F22-3）

原 P9 口径明确把「从对话提炼出的内容」排除在「原话」红线之外：`docs/plans/milestone-1-alignment/plan.md` 第 257 行写明「从对话提炼出的内容（记忆、总结、告警证据）走别的表，不在『原话』范围里」。飞书边界清单 Day 3（`docs/requirements/sources/milestone-1-boundary-checklist.md:61、263`）的 **D-F22-3 现要求 `put_memory` 写入的 facts/summary 先过 `redact_pii`**——这是相对原 P9 的口径扩大，不是原实现漏做；Task 6（分支 `feat/m1-day3-memory-privacy`）按新口径实现：`session_center.service.put_memory` 对 `facts` 过 `redact_pii_deep`（递归、键不动、非字符串原样保留）、`summary` 过 `redact_pii` 后再截断 1000 字，直接调用与内部路由 `PUT /api/v1/internal/sessions/{id}/memory` 两条路都覆盖（测试 `tests/security/test_transcript_masking.py::test_put_memory_redacts_facts_and_summary`、`::test_internal_memory_write_endpoint_is_redacted`）。本次扩大只到 `put_memory` 为止：其余「提炼后入库」的内容（告警证据中继、`action_plans` 家长手写标题/详情——后者即周三问题清单 P12-①，登记安排在 Task 13）仍按原 P9 口径不脱敏，动它们需先定口径。
