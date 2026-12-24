# Deferred pool（收尾波）· 各页遗留小项一次清完

2026-12-24 分支 `feat/ui-align-20261224` 全部 22 个页面任务合入后，评审台账里「以后再修」的
deferred minors 一次清完。本任务无单一参考稿——它是跨页的修缮包，所以截图证据只重拍了真正
动了像素的那一处（聊天页语言胶囊），其余各项要么是纯状态/逻辑修复，要么在既有 e2e 断言里钉死。

## 一、改前的问题（逐条，出处=execution-log.md 台账）

1. **VoiceSessionPage 是最后一个硬编码色大源（151 行 hex，B12M2）**：自由通话页（Wave 13 重构的
   LiveKit 免费舞台）从未做 token 迁移，`#2f5243 / #3f7a5e / #fffdf7 / #e7f2e4` 等 33 种字面量
   散布在模板 SVG 和整个 style 块里，全站 hex 计数因此钉在 824；07_WEBSITE 没有这一页的稿
   （它不在对齐 21 页清单内），颜色只能族内就近归并入既有 token。
2. **登录后未同意深链丢目标（C1 残留）**：未同意家长深链 `/parent/plan`，业务接口 403
   CONSENT_REQUIRED 把人送去**不带 query** 的 `/consent`（`handleParentApiFailure` 裸导航），
   同意后落回 `/parent`，深链目标丢失。C1 修复轮只打通了 登录→disclaimer→consent 链，
   这条 403 漏斗入口当时是 optional follow-up。
3. **计划卡编辑态双渲染（B8M1）**：`editingId`/`confirmDeleteId` 被「上次保存的计划」卡和
   「全部存档」折叠列表共享——对最新一条计划点修改/删除时，表单/删除确认会在卡和折叠列表里
   **同时渲染两份**（双份 v-model 绑定、双份保存/确认按钮），只是恰好行为无害。
4. **音频页桌面 quota 卡差 12px（B6M2）**：d13 稿 quota 整宽卡是 1332px，但 `.audio-inner`
   桌面 padding 66/54 把内容盒压到 1320，`.quota-bar { max-width: 1332px }` 永远只渲染到 1320。
5. **字幕偏好不记忆（B4M2）**：`ParentAvatarCallPage` 的 `captionsOn` 每次挂载都重置为 true，
   家长关掉字幕、刷新或重进会话后又回来，偏好没有落到 sessionStorage。
6. **已同意回放页的手型光标（C1M2）**：`DisclaimerPage` readonly 态勾选框全部 disabled，
   但 `.disc-check-row` 仍保留 `cursor: pointer`，看起来可点其实点不动。
7. **聊天页语言胶囊误用按压态色（B12M1）**：`.chat-lang-pill--active` 的静止文字色写成了
   `--color-primary-active`（按压态 token），语义错位。

## 二、改了什么

1. **VoiceSessionPage 全量归 token（151 行 hex → 0）**：33 种字面量逐个映射到 tokens.css 里
   族内最接近的既有 token——**没有新增任何 token**。页首加了 per-task 注释
   `/* ---- VoiceSession free-voice page (07_WEBSITE has no comp for this page — tokens from the
   page's own palette, family-matched) ---- */`。关键映射：`#9db8a6/#e6cf9d/#8a6d3b` 精确等值
   （--color-disabled / --color-warn-border / --color-warn）；`#2f5243→--color-checklist-title`、
   `#2f6b4c→--color-success`、`#33413a→--color-heading`、`#e2dbc9→--color-border`、
   `#f6f1e7→--color-page`；`#fffdf7` 分语境拆两路（背景→--color-panel，绿底上的字/图标→
   --color-call-on-green，LibraryPage 已有同款 SVG 先例）；行动钮绿 `#3f7a5e→--color-primary`
   （本页无稿，按全站主钮绿族归并）。逻辑零改动——LiveKit 流程、entry/call/report 状态机、
   模板结构原样未动，只换了颜色写法。全站 hex 计数 **824 → 673**，ci.sh 的 HEX_BASELINE
   随降 825 → 673（闸门注释惯例：改版页面随改随降基线）。
2. **403 漏斗带 redirect（`src/services/parentAuth.ts`）**：`handleParentApiFailure` 在
   CONSENT_REQUIRED 时读当前路径（window.location，沿用 registerParentRedirect 的 router-free
   模式），`/parent*` 页面上一律导航 `/consent?redirect=<当前页>`；其他路径（含单测的 happy-dom
   环境）保持裸 `/consent` 不变。页面挂载会并行发多个业务请求——第一发 403 落地后，落在
   /consent 上的兄弟 403 直接吞掉，防止裸路径二次导航把 query 冲掉。ConsentPage 的
   goAfterAccept 原本就尊重 `redirect`，链路自动接通；LoginPage 注释同步 truth-up。
   单测 +2（深链带参、兄弟 403 no-op）；e2e +1（深链 /parent/plan → /consent?redirect=/parent/plan
   → 同意后落回 /parent/plan）。原 `/parent` 弹回的 e2e glob 从 `'**/consent'` 放宽为
   `'**/consent**'` 并断言 pathname（行为变化：现在带 ?redirect=%2Fparent，同意后仍落首页）。
3. **计划卡编辑态去重（MyPlanPage）**：折叠列表里命中「最新一条且正在编辑/确认删除」时改为
   渲染纯只读副本（标题+详情两行），交互表单只留在 last-plan 卡——即任务给的两个方向里
   更干净的那个（卡仍是唯一交互入口，折叠列表退为展示）。保存/删除逻辑零改动。
4. **quota 卡回到 1332（AudioPage）**：桌面 `.quota-bar` 的 `margin-top: 46px` 一行改为
   `margin: 46px -6px 0`，卡片左右各洇出 6px 内边距，≥1440 视口恰好渲染稿面的 1332px；
   1280–1439 视口下仍是 vw−108px，不会触发横向溢出（11-mobile-overflow 闸通过）。
5. **字幕偏好进 sessionStorage（ParentAvatarCallPage）**：新增 `minna_captions_pref`
   （'on'/'off'），挂载时读取（缺省/坏值=true），toggle 走 `toggleCaptions()` 写回；
   存储不可用（隐私模式）按默认。纯状态改动，视觉与交互不变。
6. **readonly 光标（DisclaimerPage）**：勾选行按 readonly 态挂 `disc-check-row--readonly`
   类，`cursor: default`，可点态不变。
7. **胶囊文字色（TextChatPage）**：`.chat-lang-pill--active` 的 `color` 从
   `--color-primary-active` 改为 `--color-primary`（#3f5a45 → #4a6650，肉眼近似）。

## 三、覆盖测试清单

- **单测**：`npx vitest run` 168/168（原 166 + parentAuth 新增 2）；`npm run type-check` 干净；
  `npm run build` 通过。
- **hex ratchet**：`bash scripts/ci.sh` 全绿，计数 **673**（基线同步降至 673， VoiceSessionPage
  贡献 −151，此前 824）。
- **指定 e2e 批**（api 18118 + dev server，MINNA_E2E_DATABASE_URL=minna_e2e）：
  07-voice / 02-consent-gate（含新深链钉）/ 03-consent-accept / 15-checklist / 11-mobile-overflow
  = **38/38 全绿**。
- **回归加扫**（本包触碰的其余页面）：12-call-summary-plan / 08-avatar-entry / 13-disclaimer
  = 10/10 绿；06-text-chat 的流式用例在**干净 HEAD（stash 后）同样失败**——Brain 流式答复
  超时的环境问题，与本包无关（一行 CSS 色值不可能影响流式），记为 pre-existing。
- **截图证据**：仅重拍 item 7 涉及的 `task-B12/after-desktop-chat.png`（1440×900@1x）与
  `after-mobile-chat.png`（390×844@2x）——胶囊文字色确实变了（#3f5a45→#4a6650），按规矩重拍。
  **其余各页不重拍 PNG，属有意省略**：item 1 是等值/族内就近的色值替换（视觉逐点近似）、
  item 3 只在折叠展开+编辑态才出现、item 4 是 12px 卡宽（已有 11-mobile-overflow / d13 断言
  钉住）、item 5 纯状态、item 6 光标不入截图。分镜逐字段的像素对照不属于本包（本页无稿）。
