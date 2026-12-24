# F12+F23 · 账本守卫与三语锁定（D-F12-5/N13 状态守卫 / D-F12-3 结束幂等 / D-F12-1 边界钉 / C-1 周期重置 / F23 三语四钉）

## 一句话效果

结束了的会话就是结束了（暂停/恢复/计时/首句话一律 409 且一行都不写）、重复结束只回库中既成事实不再被「最后调用者」改写；每月 20 分钟按家长注册日周期自动顶回 1200 秒（只补不减、并发只补一次、1/31 注册的短月自动夹取）；三语界面键集逐字节一致、语言冲突有明确裁决（header 赢）、粤语家长 UI 落繁体而语音落粤语两轴独立、三语紧急/降级话术端到端逐字锁定。

## 改前

- **D-F12-5 / N13（终态形同虚设）**：ENDED 会话上 pause/resume/tick/first-utterance 全部 200——resume 把会话**复活成 active**，tick 按 1200-1300 写 `degraded_audio`；QUEUED 会话暂停后 resume 回 ACTIVE 还会占进头像并发位。
- **D-F12-3（最后调用者胜）**：三连 finish 300/999/-5 全 200，回显 **[300, 999, -5]**，会话行被最后调用者改写（billable=-5 / end_reason=timeout）；账本本身幂等（仍 1 行 -300）——坏的是行与回显。
- **C-1（无周期重置）**：只有一次性注册赠予，没有任何月度重置机制——注册回拨 35 天、已用 500s（余额 700）的家长余额永远停在 700，账本 2 行不增。
- **D-F12-1（边界未钉）**：两分钟提醒的 120/121 精确边界、首 tick 即耗尽的「降级不带提醒」是行为正确但没测试的裸奔状态（特性化钉，无缺陷修复）。
- **F23（四条无自动测试）**：三语 `messages.ts` 键一致性（真实 **1070/1070/1070**，无任何自动断言）、header/body 语言冲突无裁决测试、粤语家长 UI/语音两轴独立无钉、en-US/zh-TW/yue 紧急与降级话术无端到端逐字断言。

改前卡（BASE=76930f6 真实运行采集，`_day4-evidence/capture.py`，独立库 `minna_base4_evidence`@0013）：

![D-F12-3 改前：三连 finish 回显 300/999/-5、行被改写](before/D-F12-3_repeat_finish_echoes_stored_state.png)

![D-F12-5 改前：ENDED 会话 resume 复活、tick 写降级](before/D-F12-5_ended_session_frozen.png)

![C-1 改前：无重置机制，余额停在 700](before/C-1_registration_period_grant_topup.png)

（F23 四条全部是测试钉制、零生产改动，无改前/改后差异卡——行为本来就对，缺的是测试。）

## 改后

- **D-F12-5 / N13 / D-F12-4（tick 半边）**：四操作（家长+引擎两面）在 ENDED 上一律 **409 `{"code":"INVALID_SESSION_STATE","current":<状态>}`**，拒绝发生在任何 `update_session` 之前——**整行逐列快照断言一字不动**；ACTIVE↔PAUSED 合法往返不受伤（3 连往返对照 200）。
- **D-F12-3**：两面 finish 在 ENDED 上短路进 `_finish_echo_stored`——`chat_sessions` 零列写入，回显库中值（300/300/300）、`ledger_entry_id` 三次同一条；并发窗（finish #1 已提交 status 未提交账本行）用已幂等的 `append_session_deduct` 按存量差值补齐首行——20 路并发 finish 仍只有一行、共享同一 `ledger_entry_id`。
- **D-F12-1（特性化钉）**：`projected=121` 静默、恰 120 提醒一次且 `warning_2min_sent` 落库闩存、后续 tick 不再提；首 tick 即 0 直接降级、无提醒。
- **C-1（RT4）**：`ensure_registration_period_grant`——注册日「日+时刻」+08:00 锚点为周期起点，短月夹取（1/31 注册 → 2/28 → 3/31，闰年 2/29 锚也钉）；到期追加一条账本行把余额顶回 1200：`max(0, 1200-余额)` **只补不减**（足额不写行、运营加到 1500 不追回）；幂等键 `grant:{uid}:period:{n}`（数据库全列 UNIQUE 决胜，并发只一行）；触发路径=admit/tick/finish 惰性兜底 + worker 30s beat sweep（跳过墓碑账号、单家长失败隔离）。
- **F23（四条全钉制，零生产改动）**：① `i18nKeys.test.ts` 钉三语叶子键 **1070/1070/1070** 逐字节一致 + 无空值；② header 赢 body 的语言冲突三例钉死（voice 通道，避开文本通道自动探测覆盖）；③ 粤语家长 UI 落 zh-TW 与语音 pin 落 yue 两轴独立（后端+前端双半；yue 全链路不落回 zh-CN）；④ en/zh-TW/yue 紧急话术 + 各自降级话术端到端逐字断言。

改后卡（本分支 b7fd106 同一套场景真实运行，库 `minna_evidence`@0014）：

![D-F12-3 改后：回显 300/300/300、同一条账本行](after/D-F12-3_repeat_finish_echoes_stored_state.png)

![D-F12-5 改后：四操作 409 INVALID_SESSION_STATE、整行未动](after/D-F12-5_ended_session_frozen.png)

![C-1 改后：余额 700→1200，账本 +1 行 period:1](after/C-1_registration_period_grant_topup.png)

## 怎么验证的

**本批新增测试**（层：minna-core 域单测 + 前端 vitest；先红后绿，特性化钉除外）：

| 缺陷 | 测试 | RED 证据 |
|---|---|---|
| D-F12-5/N13/D-F12-4 | `test_pause_resume_rejected_on_ended_session`、`test_tick_rejected_on_ended_session_internal`、往返对照 `test_active_paused_roundtrip_still_works` | 2 failed（resume 复活 200、tick 写 degraded_audio——整行快照断言在后） |
| D-F12-3 | `test_repeat_finish_keeps_first_deduction` + 内面变体 | 2 failed（回显 999/-5）；首稿曾被并发安全测试抓出竞态窗（`{id, None}`），改幂等 append 补齐后 20 路并发绿 |
| D-F12-1 | `test_two_minute_boundary_120_vs_121`、`test_first_tick_zero_degrades_without_reminder` | 特性化首跑绿（两条变异证明钉是活的，见下） |
| C-1 | 12 例（周期重置/幂等/并发一行/5 组短月夹取参数/足额不补/admit·tick·finish·beat 四触发路/隔离/墓碑跳过）+ DB 贯通例 | 15 failed（函数不存在）→ +墓碑例先红后绿 |
| F23 ① | `i18nKeys.test.ts` 4 例（计数/路径数组/两两 diff/无空值） | 特性化绿（键本来齐平；变异删键 3/4 红） |
| F23 ②③④ | `test_header_body_language_conflict_resolved`、`test_yue_speaker_ui_fallback`、`test_emergency_copy_in_en_and_hant_end_to_end` + 前端 2 例 | 特性化绿（共享 ④ 变异杀红，见下） |

**变异检查**（每条：故意改坏→红→复原→绿）：

- D-F12-5：删 resume 状态守卫 → 拒绝例红（ENDED 复活成 active+timer_running 复发）。
- D-F12-3：删两处 ENDED 短路分支 → 两例红（999/-5 回显复发）。
- D-F12-1：`<=`→`<` → 恰 120 例红（121/0 例绿）；删 `warning_2min_sent=True` 闩存写 → 恰一次契约 3 例红。
- C-1：(a) 去掉 `max(0,…)` → 足额不补例红（多写行）；(b) 幂等键加随机后缀 → 幂等+并发 2 例红。
- F23 ①：删一个 en-US 键 → 3/4 红（计数 1069、路径集不等、diff 点名缺键）；④：`EMERGENCIES[language]`→`EMERGENCY`（回放历史 zh-only 回落）→ ②③④ 3 例红。

**真实运行对比**（`_day4-evidence/`）：改前=76930f6、改后=b7fd106，13 键改后观测值与对应测试断言逐条核对 13/13 一致；`C-1` 卡另经 psql 抽查逐字一致（改后账本 3 行，grant 行 `grant:{uid}:period:1` delta=500 balance_after=1200 event=monthly_grant_period；改前 2 行只有 initial）。

**回归**（12-24 全量闸门 + 清单重跑，本收尾任务实测）：

- 全量闸门（`./scripts/ci.sh --full`）：**exit 0，ALL GREEN，0 failed**（同前两卡）。
- 清单 F12（周二滑期）t05 系列已覆盖用例聚焦重跑：`test_t05_01_timer_starts_on_first_utterance_with_pause_resume`、`test_t05_02_two_minute_reminder_fires_exactly_once`、`test_t05_05_l1_l2_free_and_zero_balance_degrades_to_audio` 均 PASS——连同 F18 两条、F19 三条共 **8 例一次跑绿（`8 passed, 86 deselected in 1.73s`）**。

## 提交号

`13b971c`（D-F12-5/N13/D-F12-4 状态守卫）、`33a5701`（D-F12-3 结束幂等）、`7f663bf`（D-F12-1 边界钉，纯测试）、`ad3bb1f`（C-1 周期重置）、`4b15a27`（F23 三语四钉，零生产改动）；规格与证据共用 `b7fd106`、`3cc6afe`

## 没做的已知问题

- **KI-32（审计 N10）**：finish 的 `billable_seconds` 无上限无负数校验（`-500` 能写出怪行）——已登记未修，本批 D-F12-3 的负数例只验证「不落库」，首次 finish 的界仍是 N10。
- **KI-33（N11）+ KI-34（N12）**：跨会话并发 finish 的余额基数竞态 + uuid 随机决胜叠加——同会话竞态已由幂等键封死，跨会话需先定并发模型。
- **KI-40**：繁体「粵語」别名不落 yue 而落 zh-CN（别名表只有简体）——设备 locale 码（zh-HK/zh-yue）都正常映射，真实暴露低，特性化钉为现状。
- **KI-36 / KI-37**：voice-agent `ledger_client` 上报方法的非 2xx 消费方测试缺失；家长前端对 pause/resume 新 409 无容错分支（HTTP helper 未接线，属 deploy-gate 待验而非现行 bug）。
