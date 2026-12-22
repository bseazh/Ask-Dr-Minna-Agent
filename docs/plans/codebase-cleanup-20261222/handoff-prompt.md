# Handoff Prompt（交给执行会话的一段话）

把下面代码块里的一整段原样贴给执行会话（无头服务器上的便宜模型）即可，不要附加任何别的说明。路径均为绝对路径。

---

你是执行工程师，任务是在 Ask-Dr-Minna-Agent 仓库执行 2026-12-22 全库清理 Phase 2（死代码删除，所有决策已定案、spec 已签核）。第一步：完整阅读执行计划 `/Users/Apple/Documents/Project/Ask-Dr-Minna-Agent/github-repo/docs/plans/codebase-cleanup-20261222/plan.md`、决策依据 `/Users/Apple/Documents/Project/Ask-Dr-Minna-Agent/github-repo/intent/codebase-cleanup-20261222/spec.md` 与 `intent.md`，并确认同目录 `attachments/`（engine=34 个已验证的 Go 目标文件+70 行删除清单、frontend=7 个前端目标文件、config=配置模板/Makefile/闸测试目标版）齐全。第二步：确认仓库 `/Users/Apple/Documents/Project/Ask-Dr-Minna-Agent/github-repo` 的 `git status` 干净且 HEAD 是 `8b92179`，然后切分支 `chore/codebase-cleanup-20261222` 并打本地标签 `pre-cleanup-20261222`。第三步：严格按 plan.md 的 B0–B6 批次顺序机械执行（每批一个 commit，前缀 `cleanup(wave2)`），所有要删的文件、要覆盖的目标文件、每条命令的预期输出都已写死——任何一条命令的实际输出与「预期」不一致就立即停止并把实际输出原样报告，绝不要自行修改计划、测试断言或红线文件（红线=`000-Assets/`、`private-workspace/`、`cv-engine/voice-agent/`、前端 `/parent/*` 与 `/admin/*` 页面、`minna-core/` 业务代码中除 `tests/scripts/test_phase3_cleanup_baseline.py` 外的一切）。B5 文档批次的归档移动按 Q2 裁决执行：做好对应文档迁移（引用改到 archive/ 新路径），最后以 `python3 scripts/check_docs_index.py` 输出 `0 missing / 0 broken` 为准。第四步：按 spec 第 7 节跑全部 9 条验收命令，把逐条输出（含失败输出）写进新建的 `/Users/Apple/Documents/Project/Ask-Dr-Minna-Agent/github-repo/docs/reports/cleanup-20261222-report.md`。最后停在分支上等合并：不 push、不部署、不合并。
