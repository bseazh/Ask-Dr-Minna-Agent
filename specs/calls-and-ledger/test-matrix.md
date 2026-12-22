# 测试矩阵（calls-and-ledger）

| AC | 验证点 | 测试 | 层 | 状态 |
|---|---|---|---|---|
| AC-CL-01 | 并发满返回队列位 | `test_t05_04_queue_position_with_injectable_concurrency_cap` | unit(minna-core) | PASS |
| AC-CL-02 | 首个 utterance 起跳+暂停恢复 | `test_t05_01_timer_starts_on_first_utterance_with_pause_resume` | unit(minna-core) | PASS |
| AC-CL-03 | 2 分钟提醒恰一次 | `test_t05_02_two_minute_reminder_fires_exactly_once` | unit(minna-core) | PASS |
| AC-CL-03 | 余额先归零仍提醒 | `test_t05_02b_reminder_after_balance_already_dropped` | unit(minna-core) | PASS |
| AC-CL-04 | 结算幂等 | `test_t05_03_double_finish_deducts_once_and_returns_same_entry` | unit(minna-core) | PASS |
| AC-CL-05 | 账本钩子路径/头两侧一致 | `test_ledger_events_have_matching_internal_routes` | contract | PASS |
| AC-CL-05 | openapi 快照未漂移 | `test_openapi_snapshot_matches_the_business_api` | contract | PASS |
| AC-CL-06 | pause/resume 中继到 agent | `TestWebSocketRelaysLedgerPauseResumeToAgent` | unit(Go) | PASS |
| AC-CL-06 | client_media_ready 排队红线 | `TestAgentHubEnqueueOrSendReplaysOnRegister` | unit(Go) | PASS |
| AC-CL-07 | conversation id 进房间 metadata | `TestCreateSessionBaiduCharacterReturnsH5AudioConfig`（metadata 断言见 handlers 流程） | unit(Go) | PASS |
| AC-CL-01 | 端到端排队 | `e2e/05-queue.spec.ts` | e2e | 环境受限（需引擎） |
