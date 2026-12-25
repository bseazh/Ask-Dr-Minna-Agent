# REQ：大脑问答（brain）

来源：specs/17（人设）、19（状态机）、18（知识检索）、`Confirmed-decisions-exact.md`。

| # | 需求 | 出处 |
|---|---|---|
| BR-1 | 问答必经大脑；任何通道不得绕过 brain 直接调大模型 | AGENTS.md 红线 |
| BR-2 | 四阶段状态机（降噪）：噪声先澄清、澄清不污染后续有效轮、共情一次后进挖掘 | specs/19 `[测试:test_noise_returns_clarify_and_never_reaches_llm 等 47 条]` |
| BR-3 | 知识检索两段式 meta：`searching` → `citations`（引用卡脱敏：无 viking://、无 .md、无英文 slug、无 emoji） | specs/18 |
| BR-4 | 多轮改写带最近 ≤4 轮历史窗（每条截 500 字） | specs/18 `[测试:前端 buildHistoryWindow]` |
| BR-5 | 跨通道会话键：`X-Minna-Session-ID`（文字）与 LiveKit participant metadata（语音）同一 conversation id | FR-019 |
| BR-6 | 边界清单里的 4 条口径裁决**全部已实现（2026-12-24）**：F12 按注册日重置（specs/calls-and-ledger AC-CL-09）、F18 先语义判定超时一律上报（specs/safety-alerts AC-SA-04）、F19 含结束日（同 AC-SA-07）、F14 硬删+二次确认（specs/auth-consent AC-AU-08） | sources/milestone-1-boundary-checklist.md `[测试:test_balance_resets_on_registration_anniversary]、[测试:test_semantic_gate_timeout_falls_back_to_report]、[测试:test_pilot_gate_day_after_end_blocks]` |
| BR-7 | 家长侧固定话术逐字钉制（F26 模板半边，2026-12-25）：两分钟提醒/继续收听/回访接续语/欢迎语逐字等于确认稿、`brain/prompts` 再导出同一对象不分叉、sessions_ledger 路由以 `is` 同一性复用合同对象、紧急话术四语 ≤60 汉字（en ≤200 字符）且不宣称已通知（已报警/已通知/已联系/已上报及英文等价） | Day-5 F26/D-F26-2 `[测试:test_two_minute_reminder_copy_verbatim]、[测试:test_default_welcome_text_verbatim]、[测试:test_emergencies_cover_four_languages_and_stay_bounded]、[测试:test_emergencies_never_claim_a_notification]` |
