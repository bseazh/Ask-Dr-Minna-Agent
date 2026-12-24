# 测试矩阵（calls-and-ledger）

| AC | 验证点 | 测试 | 层 | 状态 |
|---|---|---|---|---|
| AC-CL-01 | 并发满返回队列位 | `test_t05_04_queue_position_with_injectable_concurrency_cap` | unit(minna-core) | PASS |
| AC-CL-02 | 首个 utterance 起跳+暂停恢复 | `test_t05_01_timer_starts_on_first_utterance_with_pause_resume` | unit(minna-core) | PASS |
| AC-CL-03 | 2 分钟提醒恰一次 | `test_t05_02_two_minute_reminder_fires_exactly_once` | unit(minna-core) | PASS |
| AC-CL-03 | 余额先归零仍提醒 | `test_t05_02b_reminder_after_balance_already_dropped` | unit(minna-core) | PASS |
| AC-CL-04 | 结算幂等 | `test_t05_03_double_finish_deducts_once_and_returns_same_entry` | unit(minna-core) | PASS |
| AC-CL-04 | 重复 finish 保持首次扣减（家长面） | `test_repeat_finish_keeps_first_deduction` | unit(minna-core) | PASS |
| AC-CL-04 | 重复 finish 保持首次扣减（引擎内部面） | `test_repeat_finish_keeps_first_deduction_internal` | unit(minna-core) | PASS |
| AC-CL-03 | 120/121 秒边界恰好一分 | `test_two_minute_boundary_120_vs_121` | unit(minna-core) | PASS |
| AC-CL-03 | 首次 tick 即归零：降级不提醒 | `test_first_tick_zero_degrades_without_reminder` | unit(minna-core) | PASS |
| AC-CL-08 | ENDED 会话 pause/resume 409 | `test_pause_resume_rejected_on_ended_session` | unit(minna-core) | PASS |
| AC-CL-08 | ENDED 会话内部 tick/first-utterance 409 | `test_tick_rejected_on_ended_session_internal` | unit(minna-core) | PASS |
| AC-CL-08 | ACTIVE↔PAUSED 合法往返不受伤 | `test_active_paused_roundtrip_still_works` | unit(minna-core) | PASS |
| AC-CL-09 | 注册周年到期余额顶回 1200s | `test_balance_resets_on_registration_anniversary` | unit(minna-core) | PASS |
| AC-CL-09 | 周期发放幂等（同周期恰一行） | `test_period_grant_is_idempotent` | unit(minna-core) | PASS |
| AC-CL-09 | 并发周期发放只写一行 | `test_concurrent_period_grants_write_exactly_one_row` | unit(minna-core) | PASS |
| AC-CL-09 | 短月锚点夹取到月末 | `test_month_end_anchors_clamp_short_months` | unit(minna-core) | PASS |
| AC-CL-09 | 余额足额/超 1200s 不补 | `test_no_topup_when_balance_full_or_above` | unit(minna-core) | PASS |
| AC-CL-05 | 账本钩子路径/头两侧一致 | `test_ledger_events_have_matching_internal_routes` | contract | PASS |
| AC-CL-05 | openapi 快照未漂移 | `test_openapi_snapshot_matches_the_business_api` | contract | PASS |
| AC-CL-06 | pause/resume 中继到 agent | `TestWebSocketRelaysLedgerPauseResumeToAgent` | unit(Go) | PASS |
| AC-CL-06 | client_media_ready 排队红线 | `TestAgentHubEnqueueOrSendReplaysOnRegister` | unit(Go) | PASS |
| AC-CL-07 | conversation id 进房间 metadata | `TestCreateSessionBaiduCharacterReturnsH5AudioConfig`（metadata 断言见 handlers 流程） | unit(Go) | PASS |
| AC-CL-01 | 端到端排队 | `e2e/05-queue.spec.ts` | e2e | 环境受限（需引擎） |
