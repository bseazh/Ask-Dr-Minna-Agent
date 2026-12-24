# REQ：通话准入与分钟账本（calls-and-ledger）

来源：specs/05（三阶通话与分钟账本）、intent/milestone-1-alignment/spec.md（accepted）、`Confirmed-decisions-exact.md`。

| # | 需求 | 出处 |
|---|---|---|
| CL-1 | 家长通话必须先过业务 API 准入（`POST /sessions/admit`）：额度不足或并发满则排队（返回队列位），降级为纯音频可准入 | specs/05 |
| CL-2 | 计费时钟从**第一次 utterance** 起跳（admit 不计），暂停/恢复累计排除区间 | specs/05 |
| CL-3 | 剩余 2 分钟时语音提醒**恰好一次**；余额先掉到零的场景也要提醒过 | specs/05 `[测试:test_t05_02*]` |
| CL-4 | 结算幂等：重复 finish 只扣一次费，返回同一账本条目 | specs/05 `[测试:test_t05_03_double_finish_deducts_once_and_returns_same_entry]` |
| CL-5 | 账本生命周期由 voice-agent 拥有（first-utterance / pause / resume / tick / finish 走 `/api/v1/internal/sessions/{id}/*` + `X-Internal-Token`）；引擎不再计费 | 清理 spec C3 |
| CL-6 | 通话页工具箱的暂停/恢复经引擎 WS 中继给 voice-agent（`ledger_pause` / `ledger_resume`），引擎不自动恢复 | FR-027 `[测试:TestWebSocketRelaysLedgerPauseResumeToAgent]` |
| CL-7 | 会话中心跨通道同一会话：文字/语音/通话共享 conversation id（指针，非身份） | 里程碑一 spec |
| CL-8 | prep 页「直接就绪」分支疑似绕过 admit 计量（F-2）——**已知缺陷，独立 intent 修** | known-issues / 清理 spec F-2 |
| CL-9 | 滑期重置（C-1）：按注册日「日+时刻」锚点（+08:00）每周期把余额顶回 1200s，追加 `max(0, 1200-余额)`（只补不减）、幂等键 `grant:{uid}:period:{n}`、短月夹到月末、worker sweep + admit/tick/finish 惰性两路兜底（2026-12-24 实现） | 裁决 C-1（RT4）`[测试:test_balance_resets_on_registration_anniversary]、[测试:test_period_grant_is_idempotent]、[测试:test_concurrent_period_grants_write_exactly_one_row]、[测试:test_month_end_anchors_clamp_short_months]` |
