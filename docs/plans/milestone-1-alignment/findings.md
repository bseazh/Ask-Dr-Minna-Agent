# Findings: 里程碑一对齐执行期记录

执行者在编码中发现与 plan 第 3 节或代码现状不一致的地方，按发现顺序登记。每条写明：发现时间、影响哪个工作包、事实、采取的做法。

## F-1 红线 7 的「语速常量在 handlers.go」与代码不符

- 发现：2026-12-12，WP0.1 执行前核对。
- 影响工作包：WP0.1（verify_stage.sh 红线 7 修复）。
- 事实：plan 第 3 节 WP0 文件表写「实际位置在 `cv-engine/server/internal/api/handlers.go`（136 行是音色常量；语速常量在同一个文件）」。打开核对：`handlers.go:136` 只有音色常量 `voiceCloneCN = "minna_cn_clone03"`；全文件没有写死的语速常量，只有 `normalizeSpeechRate`（199 行起）把会话级语速限制在 0.5–2.0 之间。MiniMax 语速固定 1.0 的真实落点在 `cv-engine/voice-agent/minimax_tts.py`（`os.getenv("MINIMAX_TTS_SPEED", "1.0")`），且 `minna-core/tests/scripts/test_phase3_cleanup_baseline.py:68-74` 已经断言了它。
- 做法：verify_stage.sh 红线 7 改为核对两处——`handlers.go` 的 `voiceCloneCN` 常量与 `voice-agent/minimax_tts.py` 的 `VOICE_CN`、语速默认 `1.0`。plan 第 3 节相应句子按此回填。

## F-2 又一处恒真断言：test_run_domain_tests_brain_covers_all_brain_test_files

- 发现：2026-12-12，WP0.1 读测试文件时。
- 影响工作包：WP0.1（G-24 的门禁修复）。
- 事实：`minna-core/tests/scripts/test_phase2_release_checks.py:95-106` 的断言是 `assert expected.issubset({name for name in expected if name in source})`——对「expected 的子集」做 issubset 检查永远为真，无论 source 内容是什么。G-24 列的恒真检查（verify_stage.sh 日志审计）之外，这是同类问题的又一实例。
- 做法：WP0.1 把它改成真检查——brain 目标覆盖 `tests/domains/` 下全部 `test_brain_*.py` 文件（动态列出目录比对，不写死文件名，避免下次加文件再漏）。
