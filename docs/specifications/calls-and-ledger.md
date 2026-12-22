# 规格：通话准入与分钟账本（现状）

## 准入（minna-core :18110）
`POST /api/v1/sessions/admit {mode}` → `ready | queued(position) | degraded_audio`；并发上限 `MINNA_MAX_CONCURRENT_AVATAR`（e2e 钉 1）。家长 JWT 必带。取消：`/sessions/queue/cancel`。

## 计费时钟（voice-agent ledger_client）
`admit`（不计）→ 首个 utterance → `first-utterance`（起跳）→ 每 tick 上报 `elapsed_seconds` 换服务器端提醒判定（2 分钟提醒恰一次）→ 工具箱 pause/resume（排除区间）→ `finish {billable_seconds}`（幂等：重复 finish 返回同一 entry）。行为证据：`test_t05_01…test_t05_04`（`tests/domains/test_sessions_ledger.py`，21 条）。

## 会话中心（跨通道）
conversation id 由 prep 页 admit 时创建，经创建会话请求转发进 LiveKit participant metadata（FR-019）；文字通道作为 `session_id` 体字段 + `X-Minna-Session-ID` 头（Wave 15）。文字/语音/通话共享同一后端状态机与记忆。

## 已知缺口
F-2 prep「直接就绪」分支不带 conversationId 建房（`CallPrepPage.vue:137-139`），付费通话可能不计量——独立 intent 修（见 known-issues）。
