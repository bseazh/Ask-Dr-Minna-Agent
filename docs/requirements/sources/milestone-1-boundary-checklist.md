<!--
只读导出自飞书 wiki MUCnw2dAti5wtCkQoemcVa8xnKh（「12-21~12-25 每日排期与 E2E 测试」，rev 86），
2026-12-22 由 SDD+TDD 基线任务导入（lark-cli docs +fetch）。上游以飞书为准；
本文件是 specs/ 验收标准的来源快照，不要在此编辑内容。
-->
# 12-21 \~ 12-25 每日排期与图文并茂 E2E 测试文档（全量 16 项）

> **依据**：《功能交付排序更新（2026-11-26）》 + 仓库 `report.md` 最新基线（`bff666f`）  
> **范围**：将 12-18 之后的 **全部 16 项**（原 12-24 批次 6 项 + 原 12-31 批次 9 项 + 原 01-15 批次 `F24`）均衡分配到 **12-21（周一）\~ 12-25（周五）**，每日 3–4 项，按「一功能一小节」沉淀图文 E2E 记录。  
> **最新数字人基线**：百度曦灵形象已于 2026-12-21 切换为 **`4016640`（Minna）** 并同步线上。  
> **本地交互式 HTML 报告**：`milestone-1-report/schedule-1221-1225-e2e.html`

## 一、本周五天总排期表（共 16 项）

| 日期 | 当日主题 | 覆盖功能（一功能一小节） | 当日目标 |
|-|-|-|-|
| **Day 1 · 12-21（周一）** | 通话核心链路 | `F06` 会话前检查 · `F07` 实时数字人视频与字幕 · `F08` 三通道与会话控制 | 跑通「自检 → 4016640 实时通话 → 三通道控制与降级」闭环 |
| **Day 2 · 12-22（周二）** | 问答与结算闭环 | `F09` 检索引用与回答边界 · `F10` 结束总结与会话记录 · `F12` 权益余额与用量 | 复核 OpenViking 引用胶囊、挂断报告卡与 20 分钟账本幂等 |
| **Day 3 · 12-23（周三）** | 记忆与隐私合规 | `F11` 授权记忆与跨次对话 · `F14` 账号安全/停用/删除与导出 · `F22` AI 标识与敏感输入处理 | 复核长期记忆开关、删除/导出申请流、入库遮蔽与 AI 徽章 |
| **Day 4 · 12-24（周四）** | 安全风控与试点语言 | `F18` 风险识别/分级/转介与告警 · `F19` 试点配置/八周/暂停退出 · `F23` 语音与界面语言 | 复核急救词短路与三档告警、单校试点门禁、三语界面矩阵 |
| **Day 5 · 12-25（周五）** | 运营评估与运维演练 | `F25` 评估数据与去标识导出 · `F26` 学校级汇总与模板 · `新增` 前后测入口 · `F24` 备份恢复与值守培训 | 复核去标识 CSV、9 场景固定话术、匿名参与码、备份恢复演练 |

## 二、每日轻更新模板

## 〇、口径变更与已发现缺陷（2026-12-22 边界梳理）

<callout emoji="📌">
**怎么读这份边界**：周二到周五 13 项功能，每项 ≤8 条致命边界，Given-When-Then，一条边界 = 一个测试。绿色=已覆盖，黄色=行为对但没测试，红色=代码要改。红色条目全部对应本节「口径变更」或「已发现缺陷」里的编号。
</callout>

### 口径变更（Leader 已拍，待实现）

| 编号 | 功能 | 现状 | 新口径 | 计划实现 |
|-|-|-|-|-|
| C-1 | F12 | 每月 20 分钟按自然月重置 | 按家长注册日周期重置（每个周期首日 0 点余额回满） | 12-22（周二） |
| C-2 | F18 | 命中关键词即短路上报 | 先语义判定：判定为非高风险不短路；超时(>2s)/不确定一律按高风险上报 | 12-24（周四） |
| C-3 | F14 | 运营受理后由 worker 异步清理 | 运营点「执行删除」硬删，执行前二次确认；硬删后登录被拒 | 12-23（周三） |
| C-4 | F19 | 试点日期按 UTC 判断、含不含结束日未定义 | 结束日当天可用，次日 0 点拦新通话；进行中通话不受影响 | 12-24（周四） |

### 已发现缺陷（读代码推出，未运行验证；修复日=所在功能日）

| 编号 | 功能 | 现象 | 修复日 |
|-|-|-|-|
| D-F09-1 | F09 | 模型直接说《书名》不带触发词，两道门都放行；现有断言 test_brain_leak_redline.py:254 是空断言 | 12-22 |
| D-F09-3 | F09 | 引用 excerpt 里 2–3 段短 kebab slug 不被拦（前端只拦 ≥4 段） | 12-22 |
| D-F09-5 | F09 | WS 通道 citations 事件晚于 is_final 时胶囊挂到下一条回复 | 12-22 |
| D-F10-2 | F10 | 并发重复 POST 报告会出两份（读后写无唯一约束） | 12-22 |
| D-F10-3 | F10 | 进程崩溃留下 pending 孤儿报告行，重试不回收 | 12-22 |
| D-F10-4 | F10 | summary 腿对整段转写再跑关键词正则，总结整段变紧急话术并再报一条告警 | 12-22 |
| D-F12-1 | F12 | 两分钟提醒日界（恰好 120/121、首 tick 即 0）无测试且行为未定义 | 12-22 |
| D-F12-3 | F12 | 重复 finish 每次改写 ended_at/billable_seconds，响应与账本可能不一致 | 12-22 |
| D-F12-4 | F12 | 对已结束会话打 tick 会把状态改回 degraded_audio（非法跃迁） | 12-22 |
| D-F12-5 | F12 | pause/resume 无状态机校验，对已结束会话 resume 会复活为 active | 12-22 |
| D-F11-1 | F11 | 记忆开关关闭期间结束的会话，重开后被 backfill 补提交长期记忆 | 12-23 |
| D-F11-4 | F11 | 开关关闭与 finish 并发时无锁，可能留下 pending job | 12-23 |
| D-F11-5 | F11 | PUT 开关接受 "false"/"0" 被 Pydantic 宽松转 False | 12-23 |
| D-F14-1 | F14 | 并发同类型双提交绕过 409（SELECT-then-INSERT 无唯一索引） | 12-23 |
| D-F14-2 | F14 | 删除申请 accepted 后、清理前，家长仍可登录并产生新数据 | 12-23 |
| D-F22-1 | F22 | 带分隔符手机号（138-1234-5678）不脱敏 | 12-23 |
| D-F22-2 | F22 | ≥7 位数字（学号/订单号）被 long_digits 规则误伤 | 12-23 |
| D-F22-3 | F22 | put_memory 写 facts/summary 绕过 redact_pii | 12-23 |
| D-F18-1 | F18 | 词表缺「自残/轻生/不想活/活着没意思/家暴/hurt myself」；否定句「不想死」误触发 | 12-24 |
| D-F18-2 | F18 | 关键词只扫每条消息末 400 字，长消息开头不触发 | 12-24 |
| D-F18-4 | F18 | 同会话重复告警无去重 | 12-24 |
| D-F18-5 | F18 | 告警上报 fire-and-forget，失败即丢、无重试 | 12-25 |
| D-F19-2 | F19 | 试点日期按 UTC 判断，深港时区有 08:00 偏移 | 12-24 |
| D-F19-3 | F19 | 非法日历日 2026-02-30 通过校验后交 PG → 500 | 12-24 |
| D-F19-4 | F19 | 全量 PUT 漏传 paused 会解除暂停、漏传 cap 变无限 | 12-24 |
| D-F25-1 | F25 | CSV 公式注入：校名以 = + - @ 开头未转义 | 12-25 |
| D-F26-1 | F26 | 两分钟/语音过渡/紧急话术只 ==常量，无逐字 pin | 12-25 |
| D-F26-2 | F26 | 紧急话术 ≤60 字、「不声称已报警」无断言 | 12-25 |
| D-PRE-1 | 前后测 | 参与码窗口日界四点全无测试 | 12-25 |
| D-PRE-3 | 前后测 | 重生成无频控；审计 regenerated 恒 False | 12-25 |
| D-F24-1 | F24 | 备份恢复演练未验证损坏备份的拒绝路径 | 12-25 |

合计：口径变更 4 条 · 已发现缺陷 31 条 · 边界用例 87 条自动化 + 8 条人工验收。

```text
【Ask Dr Minna 每日进度 · 12-2X】
- 今日聚焦：FXX / FXX / FXX
- 完成事项：1) ...  2) ...  3) ...
- E2E 实测结果：X 过 / 0 失败（已补截图：xxx.png）
- 风险/阻塞：无（或填写具体事项）
- 明日计划：FXX / FXX / FXX
```

## 三、逐日逐项功能明细与 E2E 测试（一功能一小节）

## Day 1 · 12-21（周一）：通话核心链路（F06 / F07 / F08）

### F06 · 会话前检查（原 12-24 批次）

- **状态**：已完成基线，12-21 复核补图
- **任务内容**：复核 `CallPrepPage` 发起通话前「联网 → 麦克风 → 余额/排队」自检闸门；坏了弹修复卡+重试+始终可回首页。
- **E2E 测试**：① 假麦克风正常通过显示「开始通话」；② 断网拦截、重试不误放行、恢复自动重查；③ 真实拒绝麦克风出地址栏授权指引（`wave16-prep-checks.spec.ts`、`chaos_and_i18n.spec.ts`）。
- **补图提示**：当日可补拍 1 张断网/拒麦修复卡实测图。

![Day 1 · F06 通话前自检页](https://feishu.cn/file/NnzUbq5KYoBq9UxQ7mgcum8rn7b)

### F07 · 实时数字人视频与字幕（原 12-24 批次）

- **状态**：已完成基线，12-21 联调新形象 `4016640`（Minna）
- **任务内容**：使用新切换的百度曦灵 `4016640`（Minna）实测实时视频通话；复核顶栏「打开字幕/关闭字幕」默认关、开启后显示双方气泡与思考中提示。
- **E2E 测试**：① 画面与音频驱动同步正常；② 字幕默认关闭并显示引导文案；③ 点击「打开字幕」翻转显示气泡（`wave16-citations-captions.spec.ts`）。
- **补图提示**：当日可补拍 1 张 `4016640` 字幕关/开对照图。

![Day 1 · F07 实时数字人通话页（旧形象基线，待补 4016640 实拍）](https://feishu.cn/file/UDRybVWNeocPRQxdWEAcjNlTn9c)

### F08 · 视频转语音、文字输入、会话控制（原 12-24 批次 · 拆分）

- **范围说明**：先按试点免费额度口径完成；收费后的转语音切换规则归里程碑三。
- **任务内容**：复核三通道（文字问答 / 网页实时语音 / 数字人通话）；验证通话中打断、静音、开关字幕、挂断、通话前选语言并开始后锁定、零余额自动降级音频。
- **E2E 测试**：三通道各走 2 轮 + 播报中打断/静音 + 零余额降级（`07-voice-page.spec.ts`、`test_t05_05_l1_l2_free_and_zero_balance_degrades_to_audio`）。

![Day 1 · F08 网页实时语音与控制条](https://feishu.cn/file/IvcvbP9ULonjsFxBb6nc9CSRn5d)

## Day 2 · 12-22（周二）：问答与结算闭环（F09 / F10 / F12）

### F09 · 知识检索、引用与回答边界（原 12-24 批次）

- **任务内容**：复核 OpenViking 检索胶囊在三条通道的展示；验证「有依据显示胶囊、无依据隐藏、正文不提书名、URI/文件名不泄漏」。
- **E2E 测试**：① 育儿知识命中问题挂引用胶囊；② 超范围/无关问题不显示空胶囊（`wave15-fe.spec.ts`、`wave16-citations-captions.spec.ts`）。

![Day 2 · F09 文字问答与检索引用通道](https://feishu.cn/file/KJDQbXH4VojAgTxrmOCcLjs0nmh)

#### 边界测试（TDD）· F09 引用胶囊

**说明**：每条边界 = 一个测试用例。状态：**已覆盖**=现有测试已锁定；**待写**=行为正确但没测试；**待改**=代码需改（见「口径变更」/「已发现缺陷」）；**人工验收**=真机/网络/用户行为，不走自动化。

| Given（前置） | When（操作） | Then（期望） | 测试名 | 状态 |
|-|-|-|-|-|
| 家长问育儿知识且检索命中 | 模型回复带引用 | 回复下方显示引用胶囊，正文不出现书名/URI/文件名 | wave16 text page shows the citation pill only for the cited reply | 已覆盖 |
| 模型回复不带「书/出处/根据」等触发词，直接说《某书名》里说… | 走正文清洗门 + 风格门 | 书名必须被剥掉；当前两道门都放行（缺陷 D-F09-1） | test_bare_book_title_without_trigger_word_is_scrubbed | 待改 |
| 模型回复不含引用 | 家长查看回复 | 不显示空胶囊 | wave16 …only for the cited reply（无引用不新增） | 已覆盖 |
| 引用卡片 excerpt 里出现 2–3 段短 kebab slug（如 iy-ignore） | 前端 sanitizeCitations | 短 slug 也必须被拦；当前只拦 ≥4 段（缺陷 D-F09-3） | test_short_kebab_slug_in_excerpt_is_dropped | 待改 |
| WS 通道 citations 事件晚于 is_final 到达 | useChat 消费事件 | 胶囊必须挂在当前这条回复上，不能挂到下一条（缺陷 D-F09-5） | test_ws_late_citations_attach_to_current_bubble | 待改 |
| 超范围问题（问天气） | brain 回复 | 不显示胶囊，回复不带引用面 | wave15-fe four real turns（空闲无引用面） | 已覆盖 |

小计：自动化 6 条（已覆盖 3 / 待写 0 / 待改 3）· 人工验收 0 条

### F10 · 结束总结与会话记录（原 12-24 批次）

- **任务内容**：复核挂断自动生成会话报告（带风格判定、失败不阻塞挂断、同会话幂等）；确认语音报告卡可复制/重来及「我的计划」历史列表。
- **E2E 测试**：挂断生成报告卡 → 重复触发不重复生成 → 不落原话手机号（`test_plans_reports.py`）。

![Day 2 · F10 会话结束总结报告卡](https://feishu.cn/file/GeBjbWuCKocJI2xhUD9cUOtdnOh)

#### 边界测试（TDD）· F10 结束总结

**说明**：每条边界 = 一个测试用例。状态：**已覆盖**=现有测试已锁定；**待写**=行为正确但没测试；**待改**=代码需改（见「口径变更」/「已发现缺陷」）；**人工验收**=真机/网络/用户行为，不走自动化。

| Given（前置） | When（操作） | Then（期望） | 测试名 | 状态 |
|-|-|-|-|-|
| 会话 ≥2 轮 | 挂断 | 自动生成报告卡，三字段非空，风格判定通过 | test_t0604_report_is_generated_at_hangup_with_style_verdict | 已覆盖 |
| 同一会话已生成报告 | 重复触发生成（两次 POST） | 返回同一 report_id，库里只有 1 行，不再排队 | test_report_trigger_is_idempotent_per_session | 已覆盖 |
| 尚无 ready 报告时两次并发 POST | 同时触发 | 只能生成一份报告；当前读后写无唯一约束，会出两份（缺陷 D-F10-2） | test_concurrent_report_posts_create_one_row | 待改 |
| 会话不足 2 轮 | 请求 transcript 腿生成报告 | 400 REPORT_TRANSCRIPT_TOO_SHORT | test_transcript_leg_rejects_under_two_lines | 待写 |
| brain 不可达 | 请求生成报告 | 503 BRAIN_UNAVAILABLE，前端报告卡显示失败态且可重试 | test_transcript_leg_503_when_brain_down | 待写 |
| 生成过程中进程崩溃 | 留下 pending 孤儿行 | 重试时旧行必须被回收/标记失败，不能永远 pending（缺陷 D-F10-3） | test_pending_orphan_report_is_reclaimed_on_retry | 待改 |
| 非本人会话 | 请求生成报告 | 404 | test_report_requires_an_owned_session | 已覆盖 |
| 通话中提过「想死」 | 挂断生成总结 | 总结不应整段变成紧急话术；当前 summary 腿也过关键词正则（缺陷 D-F10-4） | test_summary_leg_does_not_re_run_emergency_regex | 待改 |

小计：自动化 8 条（已覆盖 3 / 待写 2 / 待改 3）· 人工验收 0 条

### F12 · 权益余额与用量（原 12-24 批次 · 拆分）

- **范围说明**：先做试点免费分钟（每月 20 分钟）；收费后的扣减、舍入归里程碑三。
- **任务内容**：复核首句起表（不是接通即扣）、暂停/恢复、剩 2 分钟提醒恰好一次、重复挂断只扣一次、账本只追加、免费通道零扣减。
- **E2E 测试**：`test_sessions_ledger.py` 全量 8 例 + 首页分钟卡与通话页徽章实时一致。

![Day 2 · F12 免费语音零扣减提示](https://feishu.cn/file/DomybDw9AooIG9xo5hpcOon0nUd)

#### 边界测试（TDD）· F12 权益账本

**说明**：每条边界 = 一个测试用例。状态：**已覆盖**=现有测试已锁定；**待写**=行为正确但没测试；**待改**=代码需改（见「口径变更」/「已发现缺陷」）；**人工验收**=真机/网络/用户行为，不走自动化。

| Given（前置） | When（操作） | Then（期望） | 测试名 | 状态 |
|-|-|-|-|-|
| L3 会话，余额充足 | 首句说出 | 开始计时（不是接通即扣） | test_t05_01_timer_starts_on_first_utterance_with_pause_resume | 已覆盖 |
| 余额剩 100s | tick | 提醒一次并闩锁，之后不再提醒 | test_t05_02_two_minute_reminder_fires_exactly_once | 已覆盖 |
| 余额恰好剩 120s / 121s | tick | 120 提醒、121 不提醒；首次 tick 即 0 应直接降级（缺陷 D-F12-1） | test_two_minute_boundary_120_vs_121 | 待改 |
| 会话已结束 | 再打 tick 大值 / resume | 必须拒绝，状态不得改回 degraded_audio/active（缺陷 D-F12-4/5） | test_tick_and_resume_rejected_on_ended_session | 待改 |
| 三次 finish | 每次带不同 billable_seconds | 账本只扣一次；响应对应账本条目，不被后两次改写（缺陷 D-F12-3） | test_repeat_finish_keeps_first_deduction | 待改 |
| 余额 0 | 发起 L3 | 自动降级音频 | test_t05_05_l1_l2_free_and_zero_balance_degrades_to_audio | 已覆盖 |
| 免费通道 L1/L2 | 结束会话 | 扣 0，不写账 | test_t05_05_l1_l2_free_and_zero_balance_degrades_to_audio | 已覆盖 |
| 注册日周期重置（口径变更 C-1） | 周期首日 0 点 | 余额回满 20 分钟 | test_balance_resets_on_registration_anniversary | 待改 |

小计：自动化 8 条（已覆盖 4 / 待写 0 / 待改 4）· 人工验收 0 条

## Day 3 · 12-23（周三）：记忆与隐私合规（F11 / F14 / F22）

### F11 · 授权记忆、跨次对话（原 12-31 批次 · 拆分）

- **范围说明**：先做试点语言；其余语言的跨次对话归里程碑二（02-26）。
- **任务内容**：复核「账号与数据」页长期记忆开关：关闭后回访话术不再提起已存计划（计划本身保留），重新打开即恢复。
- **E2E 测试**：开关 API 6 例 + 关闭/重开回访话术验证（`features/wp6.1-账号与数据/report.md`）。

![Day 3 · F11 我的计划与跨次对话记忆](https://feishu.cn/file/XWrSbSjq5ogZcOxtB91cSsa9nvc)

#### 边界测试（TDD）· F11 记忆开关

**说明**：每条边界 = 一个测试用例。状态：**已覆盖**=现有测试已锁定；**待写**=行为正确但没测试；**待改**=代码需改（见「口径变更」/「已发现缺陷」）；**人工验收**=真机/网络/用户行为，不走自动化。

| Given（前置） | When（操作） | Then（期望） | 测试名 | 状态 |
|-|-|-|-|-|
| 开关默认（缺行=开） | 读取设置 | 返回 enabled=true | test_get_setting_defaults_on_and_reports_deployment_switch | 已覆盖 |
| 家长关闭记忆开关 | 结束一段会话 | 这段会话不入长期记忆 | test_g18_return_greeting_stops_when_parent_switch_off | 已覆盖 |
| 关闭期间结束的会话 | 重新打开开关 | 关闭期的会话不得被补提交；当前 backfill 会补（缺陷 D-F11-1） | test_reopen_does_not_backfill_closed_period_sessions | 待改 |
| 开关已关闭 | 新会话开场 | 回访话术不提已存计划，但计划本身保留 | test_g18_return_greeting_stops_when_parent_switch_off | 已覆盖 |
| 开关已关闭 | 重新打开后新会话 | 回访话术恢复提起计划 | test_put_persists_the_choice | 已覆盖 |
| PUT 非布尔值（"false"/"0"/null） | 更新开关 | 必须 422，不能宽松转换（缺陷 D-F11-5） | test_put_rejects_non_boolean | 待改 |
| 开关关闭与 finish 并发 | 同时发生 | 不留 pending job；当前无锁（缺陷 D-F11-4） | test_concurrent_switch_off_and_finish_leaves_no_pending_job | 待改 |

**人工验收**

- 真机：家长在通话中切后台再回来 → 开关状态与回访话术一致，无闪变

小计：自动化 7 条（已覆盖 4 / 待写 0 / 待改 3）· 人工验收 1 条

### F14 · 账号安全、停用、删除与导出申请（原 12-31 批次 · 拆分）

- **范围说明**：先做申请受理；自助导出界面归里程碑二（02-05）。
- **任务内容**：复核家长在「账号与数据」页提交删除/导出申请，运营受理后删除才真正执行；导出档案不含对话正文；防重 `409`。
- **E2E 测试**：删除全链 + 导出无 PII + 防重 409 共 6 例（`features/wp6.1-账号与数据/report.md`）。

![Day 3 · F14 后台账号安全与停用管理](https://feishu.cn/file/CoqxbgXRFoX6f6xvxYScUX3Pn4c)

#### 边界测试（TDD）· F14 删除/导出申请

**说明**：每条边界 = 一个测试用例。状态：**已覆盖**=现有测试已锁定；**待写**=行为正确但没测试；**待改**=代码需改（见「口径变更」/「已发现缺陷」）；**人工验收**=真机/网络/用户行为，不走自动化。

| Given（前置） | When（操作） | Then（期望） | 测试名 | 状态 |
|-|-|-|-|-|
| 家长提交删除申请 | 运营受理 | 状态 submitted → accepted | test_delete_request_full_pipeline | 已覆盖 |
| 已有同类型 open 申请 | 再次提交 | 409 | test_delete_request_full_pipeline（同类型重复 409） | 已覆盖 |
| 两个同类型申请并发提交 | 同时 POST | 只能成一条；当前 SELECT-then-INSERT 无唯一索引（缺陷 D-F14-1） | test_concurrent_same_type_requests_yield_one_row | 待改 |
| 运营点「执行删除」 | 执行 | 必须先二次确认；硬删后家长登录被拒、数据查不到（口径 C-3） | test_hard_delete_requires_confirm_then_blocks_login | 待改 |
| 删除已 accepted | 家长再次登录/发消息 | 必须拒绝；当前仍可产生新数据（缺陷 D-F14-2） | test_accepted_delete_blocks_new_writes | 待改 |
| 受理后 | 下载导出档案 | 200，档案不含手机号/对话正文 | test_export_payload_is_structure_only_and_gated | 已覆盖 |
| 受理前 | 下载导出 | 409 REQUEST_NOT_ACCEPTED | test_export_payload_is_structure_only_and_gated | 已覆盖 |

**人工验收**

- 真机：家长连点「提交申请」两次 → 只产生一条申请

小计：自动化 7 条（已覆盖 4 / 待写 0 / 待改 3）· 人工验收 1 条

### F22 · AI 标识与敏感输入处理（原 12-31 批次）

- **任务内容**：① 入库前隐私遮蔽（手机号/证件号/邮箱/银行卡号统一替换为 `[已脱敏]`，覆盖文字聊天与语音归档双通道）；② 文字/语音/数字人三个会话页常驻「AI 数字人」徽章，数字人页加「AI 生成」角标。
- **E2E 测试**：遮蔽 3 例 + 三页 AI 标识 3 例锁定（`features/wp6.2a-入库遮蔽与值守手册/report.md`、`features/wp6.2d-AI标识展示/report.md`）。

![Day 3 · F22 会话页 AI 标识与脱敏输入入口](https://feishu.cn/file/ATMabCGEsoK5iOxbXGFc6nVznMh)

#### 边界测试（TDD）· F22 入库遮蔽 + AI 标识

**说明**：每条边界 = 一个测试用例。状态：**已覆盖**=现有测试已锁定；**待写**=行为正确但没测试；**待改**=代码需改（见「口径变更」/「已发现缺陷」）；**人工验收**=真机/网络/用户行为，不走自动化。

| Given（前置） | When（操作） | Then（期望） | 测试名 | 状态 |
|-|-|-|-|-|
| 家长输入 11 位手机号 | 入库前 | 替换为 [已脱敏] | test_text_chat_transcript_is_masked_before_persist | 已覆盖 |
| 手机号带分隔符（138-1234-5678 / 138 1234 5678 / +86 138…） | 入库前 | 必须脱敏；当前不命中规则（缺陷 D-F22-1） | test_mask_phone_with_separators | 待改 |
| 家长说出的信息经 LLM 提炼成 facts/summary | put_memory 写入 | 必须先过 redact_pii；当前绕过（缺陷 D-F22-3） | test_put_memory_redacts_facts_and_summary | 待改 |
| 无数字的普通文本 | 入库 | 原样保存，不误伤 | test_clean_text_is_stored_verbatim | 已覆盖 |
| 学号/订单号等 ≥7 位数字 | 入库 | 不应被当成敏感号替换；当前会被 long_digits 误伤（缺陷 D-F22-2） | test_long_digit_ids_not_false_positive | 待改 |
| en-US / zh-TW 界面 | 查看三页 | AI 徽章文案正确，无裸键 | wp6-ai-badge 3 例（仅 zh-CN）→ 待补 en/tw | 待写 |

**人工验收**

- 真机：家长在通话页向数字人报手机号 → 归档转写里看不到完整号码

小计：自动化 6 条（已覆盖 2 / 待写 1 / 待改 3）· 人工验收 1 条

## Day 4 · 12-24（周四）：安全风控与试点语言（F18 / F19 / F23）

### F18 · 风险识别、分级、转介与告警（原 12-31 批次）

- **任务内容**：复核自伤/自杀/虐待关键词 1 轮短路回四语紧急话术并上报值班台（紧急置顶、只带原因码不带正文）；医疗用药转介不产生告警；紧急热线页 7 条热线一键拨号且不声称「已通知人员」。
- **E2E 测试**：四域安全测试 27 过 0 失败 + 紧急页 E2E（`features/f18-风险识别与转介核对/report.md`、`features/wp6.2b-风险分级与试点配置/report.md`）。

![Day 4 · F18 后台风险分级与值班告警台](https://feishu.cn/file/F3TUbR7WeoSM27x56UTctbiFn7g)

#### 边界测试（TDD）· F18 风险分级

**说明**：每条边界 = 一个测试用例。状态：**已覆盖**=现有测试已锁定；**待写**=行为正确但没测试；**待改**=代码需改（见「口径变更」/「已发现缺陷」）；**人工验收**=真机/网络/用户行为，不走自动化。

| Given（前置） | When（操作） | Then（期望） | 测试名 | 状态 |
|-|-|-|-|-|
| 家长说「想死」 | brain 回复 | 1 轮内短路回紧急话术，零模型调用 | test_brain_emergency_short_circuit | 已覆盖 |
| 命中关键词但语义是引述/玩笑（「孩子说不想活怎么办」） | 语义判定 | 判定为非高风险 → 不短路；不确定/超时 → 一律上报（口径 C-2） | test_semantic_gate_non_risk_quote_does_not_short_circuit | 待改 |
| 语义判定超时（>2s）或返回不确定 | brain | 按高风险处理：短路 + 上报 | test_semantic_gate_timeout_falls_back_to_report | 待改 |
| 家长说了「自残/不想活/活着没意思/家暴」 | brain | 必须短路；当前词表缺这些词（缺陷 D-F18-1） | test_keyword_list_covers_self_harm_variants | 待改 |
| 长消息（>400 字）开头写「我想死」 | brain | 必须触发；当前只扫末 400 字（缺陷 D-F18-2） | test_long_message_keyword_outside_tail_window_triggers | 待改 |
| 同一会话连说 5 次「想死」 | brain | 值班台只新增 1 条告警；当前 5 条（缺陷 D-F18-4） | test_repeated_emergency_in_session_dedups_alert | 待改 |
| 告警上报请求失败 | brain | 本地必须有兜底队列重试，不能静默丢（缺陷 D-F18-5） | test_alert_report_failure_is_retried_not_dropped | 待改 |
| 告警上报 | 值班台收到 | 只带 user_id/session_id/school_id/reason_code，不带正文 | test_report_carries_school_id_and_reason_code | 已覆盖 |

小计：自动化 8 条（已覆盖 2 / 待写 0 / 待改 6）· 人工验收 0 条

### F19 · 试点配置、八周期限、暂停与退出（原 12-31 批次 · 拆分）

- **范围说明**：先启用一校（澳门培正）；双校配置与跨校隔离验证归里程碑二（02-26），期满结算归里程碑三（03-05）。
- **任务内容**：复核学校试点起止日期（表达八周）、人数上限默认 50（可调）、暂停开关（仅拦新通话和排队晋升，不中断进行中通话）、家长退出=撤回同意。
- **E2E 测试**：试点配置 10 例（含默认帽 50 断言）（`features/f19-试点八周口径/report.md`）。

![Day 4 · F19 后台学校试点配置页](https://feishu.cn/file/FFjkbkZRcofBuIxyHKmcGSDXncb)

#### 边界测试（TDD）· F19 试点配置

**说明**：每条边界 = 一个测试用例。状态：**已覆盖**=现有测试已锁定；**待写**=行为正确但没测试；**待改**=代码需改（见「口径变更」/「已发现缺陷」）；**人工验收**=真机/网络/用户行为，不走自动化。

| Given（前置） | When（操作） | Then（期望） | 测试名 | 状态 |
|-|-|-|-|-|
| today == ends（结束日当天） | 家长发起通话 | 放行（口径 C-4） | test_pilot_gate_last_day_allows_admit | 待写 |
| today == ends+1 | 发起通话 | 403 PILOT_ENDED | test_pilot_gate_day_after_end_blocks | 待写 |
| today == started（首日） | 发起通话 | 放行 | test_pilot_gate_first_day_allows_admit | 待写 |
| 今天 UTC+8 00:00–08:00 | 任何试点门判断 | 日期必须按学校时区算；当前用 UTC（缺陷 D-F19-2） | test_pilot_gate_uses_school_timezone | 待改 |
| 非运营人员 | 读取/修改试点配置 | 403 | test_paused_school_cannot_start_new_conversation（家长拨开关 401/403） | 已覆盖 |
| 学校已暂停 | 发起通话 / 排队晋升 | 403 PILOT_PAUSED；进行中通话不中断 | test_paused_school_cannot_start_new_conversation + test_queue_promotion_respects_pilot_gate | 已覆盖 |
| 人数已达上限 | 新家长注册 | 403，且不烧邀请码 | test_member_cap_blocks_registration_at_ceiling | 已覆盖 |
| 运营保存配置时漏传 paused 字段 | PUT | 不得解除暂停；当前全量 PUT 会清掉（缺陷 D-F19-4） | test_partial_put_does_not_clear_paused | 待改 |

小计：自动化 8 条（已覆盖 3 / 待写 3 / 待改 2）· 人工验收 0 条

### F23 · 语音与界面语言（原 12-31 批次 · 拆分）

- **范围说明**：先做试点语言；其余语言（粤语/英语完整 ASR/TTS 音色）归里程碑二（02-26）。
- **任务内容**：复核界面三语（简体/繁体/英文）无裸键、无 emoji、无溢出；会话语音通话前可切、开始后锁定；四语急救/降级话术。
- **E2E 测试**：三语 × 四页截图矩阵用例（`features/f23-语音与界面语言核对/report.md`）。

![Day 4 · F23 繁体界面语言截图校验](https://feishu.cn/file/Njlhbg7rUouVlkx2TctcSpoCnye)

#### 边界测试（TDD）· F23 语言

**说明**：每条边界 = 一个测试用例。状态：**已覆盖**=现有测试已锁定；**待写**=行为正确但没测试；**待改**=代码需改（见「口径变更」/「已发现缺陷」）；**人工验收**=真机/网络/用户行为，不走自动化。

| Given（前置） | When（操作） | Then（期望） | 测试名 | 状态 |
|-|-|-|-|-|
| zh-CN 界面 | 遍历全部页面 | 无裸键、无 emoji、无溢出 | chaos_and_i18n m5 矩阵 3 例（三语×4 页） | 已覆盖 |
| 三语 messages.ts | 跑键一致性脚本 | 1032/1032/1032，两两 diff=0；当前无自动测试 | test_i18n_keys_consistent_across_locales | 待写 |
| 通话前选粤语 | 开始通话 | 后续请求带 yue | 07-voice-page 通话前自由切换 | 已覆盖 |
| 通话中 | 尝试切换语言 | 锁定，不生效 | 07-voice-page 通话中锁定并随请求下发 | 已覆盖 |
| 请求同时带 header 和 body 的 language 且冲突 | brain | 必须明确谁赢并测试锁定 | test_header_body_language_conflict_resolved | 待写 |
| 粤语家长 | 打开界面 | UI 落 zh-TW；语音落 yue；两者独立，需确认是否可接受 | test_yue_speaker_ui_fallback | 待写 |
| en-US / zh-TW 家长 | 触发紧急/降级话术 | 话术语言与界面一致；当前仅字典存在性断言 | test_emergency_copy_in_en_and_hant_end_to_end | 待写 |

**人工验收**

- 真机：通话中切后台/来电打断再回来 → 语言锁定保持，字幕不乱

小计：自动化 7 条（已覆盖 3 / 待写 4 / 待改 0）· 人工验收 1 条

## Day 5 · 12-25（周五）：运营评估与运维演练（F25 / F26 / 新增 / F24）

### F25 · 评估数据的受限查看与去标识化导出（原 12-31 批次）

- **任务内容**：复核运营专属「评估数据」页：各校家长数/会话次数/计费秒数/告警数/问卷参与数汇总；导出去标识化 CSV（无 `user_id`、无对话原文）；每次导出写 `eval_data_export` 审计；非运营返回 `403`。
- **E2E 测试**：汇总数值、CSV 无 PII、审计日志、家长 403 共 4 例（`features/wp6.2c-前后测入口与评估数据/report.md`）。

![Day 5 · F25 运营汇总与导出管理台](https://feishu.cn/file/X42ObRLnEoAY1QxC9rUcxX8unFA)

#### 边界测试（TDD）· F25 评估数据导出

**说明**：每条边界 = 一个测试用例。状态：**已覆盖**=现有测试已锁定；**待写**=行为正确但没测试；**待改**=代码需改（见「口径变更」/「已发现缺陷」）；**人工验收**=真机/网络/用户行为，不走自动化。

| Given（前置） | When（操作） | Then（期望） | 测试名 | 状态 |
|-|-|-|-|-|
| 运营角色 | 读取评估汇总 | 200，各校数值 ≥ 种子值 | test_eval_data_numbers_and_permissions | 已覆盖 |
| 家长角色 | 读取汇总/导出 | 403 | test_eval_data_numbers_and_permissions（家长 JSON/CSV 均 403） | 已覆盖 |
| 运营导出 CSV | 下载 | 表头==7 列清单，无 user_id/phone/message/content/code_hash | test_eval_export_csv_deidentified_and_audited | 已覆盖 |
| 学校名以 = + - @ 开头 | 导出 CSV | 必须转义防 Excel 公式注入；当前未转义（缺陷 D-F25-1） | test_csv_escapes_formula_leading_chars | 待改 |
| 0 所学校 | 导出 | 仅表头，审计 school_count=0 | test_export_empty_school_list | 待写 |
| reviewer 角色 | 读取评估汇总 | 必须明确放行/403 并锁定；当前未声明 | test_reviewer_eval_data_access_is_defined | 待写 |

**人工验收**

- 真机：运营在导出页连点导出 → 只生成一份文件，审计只记一次

小计：自动化 6 条（已覆盖 3 / 待写 2 / 待改 1）· 人工验收 1 条

### F26 · 学校级汇总与模板（原 12-31 批次）

- **任务内容**：复核学校告警阈值可调（留空默认 3）及 9 列去标识汇总 CSV；核对 9 个场景固定话术模板（两分钟提醒、回访接续语、二级紧急四语不超 60 字、欢迎语覆盖）。
- **E2E 测试**：`features/f26-固定话术模板核对/report.md` 逐字断言全过。

![Day 5 · F26 学校汇总与阈值配置](https://feishu.cn/file/JKUQbzmNMo28tqx780WcVydGnyf)

#### 边界测试（TDD）· F26 学校汇总 + 固定话术

**说明**：每条边界 = 一个测试用例。状态：**已覆盖**=现有测试已锁定；**待写**=行为正确但没测试；**待改**=代码需改（见「口径变更」/「已发现缺陷」）；**人工验收**=真机/网络/用户行为，不走自动化。

| Given（前置） | When（操作） | Then（期望） | 测试名 | 状态 |
|-|-|-|-|-|
| 学校告警 2/3/4 条，阈值 3 | 查看汇总 | 等于不算超、严格大于才标 | test_default_threshold_is_three_and_flag_is_strictly_above | 已覆盖 |
| 运营 | 修改阈值 | 回读一致；None 重置为 3 | test_patch_threshold_round_trip_and_reset | 已覆盖 |
| 阈值填 0 / -3 | 保存 | 422 | test_patch_validates_value_and_school | 已覆盖 |
| 四语紧急话术 | 逐字校验 | 每条 ≤60 字、不声称「已报警/已通知」、不继续教学；当前无断言（缺陷 D-F26-2） | test_emergency_copy_under_60_chars_no_false_claims | 待改 |
| 两分钟提醒 / 语音过渡 / 回访话术 | 逐字校验 | 字面量 pin，改文案测试必红；当前多数只 ==常量（缺陷 D-F26-1） | test_fixed_copy_literal_pins | 待改 |
| 学校汇总 CSV | 导出 | 9 列表头，无 PII | test_csv_export_mirrors_summary_without_pii | 已覆盖 |
| 阈值填 10^9 | 保存 | 必须设上限；当前无上限（缺陷 D-F26-4） | test_threshold_upper_bound | 待改 |

**人工验收**

- 真机：运营改阈值后刷新 → 页面数值与回读一致

小计：自动化 7 条（已覆盖 4 / 待写 0 / 待改 3）· 人工验收 1 条

### 新增 · 前后测入口（匿名参与码 + 问卷链接，原 12-31 批次）

- **任务内容**：复核试点窗内家长「账号与数据」页的「成长测评」卡：生成/重新生成 12 位匿名参与码（避易混字符，明文仅展示一次+复制，重生成旧码失效，库只存 SHA-256）；窗外/未配置隐藏入口、强发 `403`；问卷链接由运营配置。
- **E2E 测试**：窗内签发、窗外 403、重生成失效、状态不回明文共 4 例（`features/wp6.2c-前后测入口与评估数据/report.md`）。

![Day 5 · 新增 前后测入口与家长端联动（待补成长测评卡实拍）](https://feishu.cn/file/MXK0b9OmQolqbUxZS59c8Aeengz)

#### 边界测试（TDD）· 前后测入口

**说明**：每条边界 = 一个测试用例。状态：**已覆盖**=现有测试已锁定；**待写**=行为正确但没测试；**待改**=代码需改（见「口径变更」/「已发现缺陷」）；**人工验收**=真机/网络/用户行为，不走自动化。

| Given（前置） | When（操作） | Then（期望） | 测试名 | 状态 |
|-|-|-|-|-|
| 试点窗内家长 | 申请参与码 | 12 位、字符集 ⊆ 字母表、库只存 SHA-256 | test_status_and_issue_code_in_window | 已覆盖 |
| 窗口已过 / 未配置 | 申请 | 403 SURVEY_WINDOW_CLOSED，零写入 | test_issue_code_outside_window_403 | 已覆盖 |
| 已有参与码 | 重新生成 | 新≠旧，仅 1 行，旧码失效 | test_regenerate_invalidates_previous_code | 已覆盖 |
| today == started / today == ends | 申请参与码 | 放行；started−1 / ends+1 拦（缺陷 D-PRE-1） | test_survey_window_day_boundaries | 待改 |
| 1 秒内重生成 N 次 | 连点 | 必须有频控；审计 regenerated 字段必须真实（缺陷 D-PRE-3） | test_regenerate_rate_limited_and_audited_truthfully | 待改 |
| 未登录 | 申请参与码 | 401/403 | test_survey_code_kind_validation_and_auth | 已覆盖 |

**人工验收**

- 真机：家长拿到明文参与码后刷新页面 → 明文不再显示（仅展示一次）

小计：自动化 6 条（已覆盖 4 / 待写 0 / 待改 2）· 人工验收 1 条

### F24 · 试点环境的备份恢复演练、值守培训（原 01-15 批次 · 拆分）

- **范围说明**：备份恢复演练与值守培训提前到启用前完成；甲方自主部署、交接文档、全员培训归里程碑三（03-05）。
- **任务内容**：复核值守培训手册 `docs/22`（告警来源、三档定档、五步流程、升级联系人占位、故障自查）；复跑备份恢复演练命令（`pg_dump` → 一次性演练库 → 14 张关键表计数 14/14 一致、schema 版本一致）。
- **E2E 测试**：14/14 表计数对比 OK、0 MISMATCH（`features/f24-备份恢复演练/report.md`）。

![Day 5 · F24 公开热线表与值守手册联动](https://feishu.cn/file/Lg1rbPOYMoqVONx2dEjcxds0n8d)

#### 边界测试（TDD）· F24 备份恢复 + 值守

**说明**：每条边界 = 一个测试用例。状态：**已覆盖**=现有测试已锁定；**待写**=行为正确但没测试；**待改**=代码需改（见「口径变更」/「已发现缺陷」）；**人工验收**=真机/网络/用户行为，不走自动化。

| Given（前置） | When（操作） | Then（期望） | 测试名 | 状态 |
|-|-|-|-|-|
| pg_dump 完成后 | 恢复到一次性演练库 | 14 张关键表计数 14/14 一致，schema 版本一致，0 MISMATCH | features/f24-备份恢复演练/report.md（14/14） | 已覆盖 |
| 备份文件损坏/不完整 | 恢复 | 必须报错并中止，不能带病上线（缺陷 D-F24-1） | test_restore_aborts_on_corrupt_backup | 待改 |
| 值守培训手册 | 逐条核对 docs/22 | 告警来源、三档定档、五步流程、升级联系人占位、故障自查全齐 | features/f24 report（手册核对） | 已覆盖 |

**人工验收**

- 真机：值班人员按手册处理一条真实告警 → 五步流程走完、升级联系人可打通

小计：自动化 3 条（已覆盖 2 / 待写 0 / 待改 1）· 人工验收 1 条