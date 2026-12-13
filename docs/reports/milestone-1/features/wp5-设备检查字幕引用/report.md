# WP5 设备检查、字幕开关、引用恢复 · 记录

## 一句话效果

发起视频通话前先自查「联网 → 麦克风」，坏了就给一张写着怎么修的卡（重试按钮、随时能回首页），不再进了通话才发现说不了话；通话页顶栏新增字幕开关（默认关，家长是来说话的不是来读字的）；周博士回答下方恢复引用胶囊（哪句话来自哪本资料，回答正文不提书名的红线不变），三条通道（语音、数字人通话、文字问答）都接上。

## 改前

> 本目录 `before/callprep-w51-before-375.png`（375 视口实拍，即 wp4.5 完成时的通话前页）。

1. **设备检查：没有。** 麦克风权限的申请发生在进通话之后（`ParentAvatarCallPage` 调 `lk.start` 才 `getUserMedia`），被拒后用户只看到笼统的通话错误；`navigator.onLine` 全仓无人使用——断网时一样放行进通话。内容库不经此页，天然不受影响。
2. **字幕：没有开关，对话文字常显**（公共截图 `docs/reports/screenshots/w10_avatar_call_cream.png` 旧版可见），且 `voice.subtitles`/`subtitleHint` 三语文案键是死键（全仓无消费方）。
3. **引用：组件写好了但零消费。** `CitationPill.vue` 在 Wave 14 就已存在，全仓没有任何页面渲染它；`useChat.ts` 把引擎转发的 `citations` WS 事件当不认识的消息直接丢弃；文字页的 SSE 流里 `minna_meta` 帧没有任何消费方；`wave15-fe.spec.ts` 10 个用例硬性断言页面上引用数为 0（当年「前端当期不做」的决定）。

## 改后

- **设备检查（通话前页）**：`CallPrepPage.vue` 在原有的余额/排队之前加联网 → 麦克风两步检查——`navigator.onLine` 为假显示「网络断开」修复卡；`getUserMedia` 被拒显示「还没有麦克风权限」修复卡（含浏览器地址栏恢复指引）；两卡都带「重试」按钮且始终能「返回首页」。通过前不出现「开始通话」按钮；online/offline 事件实时重查；检查中显示状态行。
- **字幕开关（通话页）**：`ParentAvatarCallPage.vue` 顶栏加「打开字幕/关闭字幕」切换（`aria-pressed`），默认关；关闭时对话区显示引导文案「字幕已关闭。点顶栏「打开字幕」可以看到对话文字。」，开启后显示双方气泡、思考中气泡和空态文案。顺带删掉 `voice.subtitles`/`subtitleHint` 三语死键。
- **引用恢复（三条通道）**：
  - 文字问答（`TextChatPage.vue`）：消费 `/chat/text` SSE 流里的 `minna_meta` 帧——`searching` 显示「正在查阅周博士资料…」的检索中胶囊，回答落地后引用胶囊挂在回答气泡下方；无依据时什么都不显示。
  - 数字人通话（`ParentAvatarCallPage.vue` + `useChat.ts`）：`useChat` 新增处理 `kb_status`/`citations` WS 事件（不再丢弃），并挂到每轮 transcript 上随消息透传给页面渲染。
  - 语音页（`VoiceSessionPage.vue`）：消费 `streamChatText` 的 `onMeta` 回调（SSE 通道），LiveKit 通道沿用 `turn.citations`（Wave 14 已收数，本波次只补渲染）。
  - `CitationPill.vue` 一行未改（红线：不改该文件）；其内部 sanitize 防御保证 `viking://` URI、文件名、英文 slug 等不会穿透到正文。
- **断言同步**：`wave15-fe.spec.ts` 的 10 个常开用例从「引用数为 0」改为「无交流时引用面为 0；stub 每轮带引用时每条回答下方可见胶囊、检索中胶囊已消停、正文不含书名」（红线锁定在断言里）。
- **测试基建**：`playwright.config.ts` 全局给浏览器配假麦克风（自动授权），让设备检查在端到端里放行；「真实拒绝麦克风」用例改为单独 launch 带 `--deny-permission-prompts` 的浏览器（`wave16-prep-checks.spec.ts` 第 3 例、`chaos_and_i18n.spec.ts` chaos B）。

## 怎么验证的

| 验证 | 结果 |
|---|---|
| 新增 E2E | `wave16-prep-checks.spec.ts` 3 例（假麦克风通过/断网修复卡+离线重试不误放行+恢复自动重查/真实拒绝麦克风）；`wave16-citations-captions.spec.ts` 2 例（文字页引用只在有依据的回答出现、第二轮不新增；通话页字幕默认关、开启翻转并露出空态） |
| 断言改造 | `wave15-fe.spec.ts` stub 四轮用例改为每条回答下方引用胶囊可见 + `kb-searching` 清零 + 正文不含「先连心」 |
| 变异检查 | ①字幕默认值改 `true` → 字幕用例红，还原后复绿；②`TextChatPage` 的 `onMeta` 不落 citations → 文字页引用用例红，还原后复绿 |
| 类型检查 | `vue-tsc -b` 0 错误 |
| 全量 | minna-core 783 过 4 跳 0 失败；浏览器 E2E 80 过 4 跳 0 失败（基线 75 过，净增 5 个新用例；chaos B 因全局假麦克风改为真拒绝浏览器，语义不变） |
| 改前改后截图 | 通话前页 375 视口一对（before 无检查卡；after 含检查通过态与麦克风被拒修复卡）；通话页字幕关/开一对（顶栏 chip 翻转） |

## 提交号

- `01ac511`（feat(m1-wp5)）

## 没做的、已知问题

- 检查只在进通话前页时与网络状态变化时跑；通话中途断网的处理沿用通话页既有的错误回落，未在本波次改。
- `mic_denied` 修复卡引导的浏览器设置路径按 Chrome 文案写；Safari/Firefox 的设置入口文案未逐家核对。
- 引用胶囊在数字人通话页挂在对话文字区（字幕开启时可见）；字幕关闭时引用随文字一起隐藏——「要看到引用就得开字幕」是当前交互，未做单独开关。
- wave14-citations.spec.ts 的 4 条纯函数用例锁定的 `services/knowledge.ts` 6 个导出未改，按计划保持不变。
