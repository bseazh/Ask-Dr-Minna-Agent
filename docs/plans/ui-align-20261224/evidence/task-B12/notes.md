# Task B12 — 额外页 modern 对齐（chat / call-prep / billing / account-data / articles + voice AM8）

> 本批 5+1 个页面**没有对应参考稿**（不搬参考稿），按 Global Constraints
> 的「参考设计语言」做 token + 组件语言对齐：卡片 `--radius-card`/
> `--shadow-card`、按钮胶囊主绿、标题桌面宋体衬线（同 d13/d15 处理惯例）、
> 间距统一、每页真 390 版式；顺带做 AM8 断点清算（页内 900px 查询并入壳
> 1280）。**改后截图（after-\*.png）按批计划延后**——等本批合并到
> mainline、A3 截图脚本在有 e2e 栈的机器上统一补拍（本 worktree 无
> Playwright）。

## 一、改前的问题（为什么要改）

对照 diff-report §三（额外页）/§四（AM8 断点），改前逐页问题：

1. **文字聊天（/parent/chat）**
   - 顶栏没有返回钮，标题「文字问答」和其他页不成一套；进来只能靠浏览器返回。
   - 整页还是 wave9 旧调色板（#f6f4ec/#294d39/#3f7a5e/#fffdf7 等 49 处硬编码
     十六进制），和参考站的米白 `--color-page`、主绿 `--color-primary` 不是一套。
   - 话题卡是 14px 小圆角、无阴影；发送按钮绿色 (#3f7a5e) 不在 token 里。
   - 页内 640px 查询自定断点（话题卡 2 列→4 列），不属于壳的断点纪律。
2. **通话准备（/parent/call-prep）**
   - 整页是 375px 固定窄柱（手机页顶到桌面上），没有桌面版式；也没有衬线页题。
   - 三条规则是「数字圆点 + 文字」的列表，不像参考站的图标卡语言。
   - 语言按钮、检查卡里还留着 4 处 hex（含 `var(--color-surface, #ffffff)`
     这种不存在的 token 兜底值）。
3. **账单（/parent/billing）**
   - 375px 窄柱（AM8 同款问题）；整页 33 处硬编码 hex + 已被下线的 Google
     字体（Noto Serif SC / Azeret Mono）。
   - 卡片 16px 圆角无阴影、描边按钮灰边、状态胶囊颜色自造。
4. **账号与数据（/parent/account-data）**
   - 已是 token 页（0 hex），但卡片是 18px 圆角、无阴影，页题无衬线处理，
     页面自己不铺底色；参与码用了等宽字体（等宽按约束只留给计时数字）。
5. **文章（/parent/articles 列表 + 阅读页）**
   - 24 处硬编码 hex（含模板内联渐变色）+ 下线字体（Noto Serif SC/Azeret Mono）。
   - 页内 900px 查询：900–1279px 窗口出现「汉堡头 + 桌面宽栏」的 AM8 错配。
6. **网页语音（/parent/voice，只做 AM8 清算）**
   - 页内 900px 查询把通话切成桌面双列：900–1279px（汉堡头窗口）出现
     「汉堡头 + 桌面身」错配（diff-report AM8 原文点名的最后两处之一）。

## 二、改了什么

- **文字聊天**：页顶加返回钮（44px 命中区，`u.back`）+ 短标题「文字」（新
  i18n key `parent.textChat.titleShort`，三语同步，1157→1158）；颜色全部收进
  token（hex 49→0）：页面底 `--color-page`、气泡 parent=`--color-chip-bg` /
  doctor=`--color-card`+`--color-border`、胶囊/按钮主绿+按压深绿、话题卡
  `--radius-card`+`--shadow-card`；桌面 ≥1280 页题宋体衬线 30px；640px 查询
  并入 1280（AM8）。SSE 流式、引用胶囊、语言选择、守卫等逻辑一行未动。
- **通话准备**：三条规则改三张图标卡（A1 资产 `icon-hourglass`/`icon-shield-lock`/
  `icon-ai-head`：月度分钟=沙漏、开口才计时=盾锁、之后免费语音=AI 头；规则
  文案逐字不动）；390 真移动版式（摘 375 柱，520px 内容栏）+ ≥1280 桌面
  （衬线页题 34px、图标卡三列）；检查卡描边改 `--color-warn-border`；描边
  钮改主绿描边；hex 4→0；设备检查门/admit/降级/排队流程未动。
- **账单**：整页 token 化（hex 33→0），去 Google 字体改系统栈（等宽只留
  tabular-nums 数字对齐）；卡片 `--radius-card`/`--shadow-card`；状态胶囊改
  token（待审=warn 底、通过=mint 底、驳回=砖红底）；按钮胶囊主绿+描边绿；
  390 真移动版式 + ≥1280 衬线页题、760px 栏宽。上传凭证/分钟申报/列表
  轮询逻辑未动。
- **账号与数据**：铺 `--color-page` 底；卡片 18px→`--radius-card` 并加
  `--shadow-card`；页题 24px + ≥1280 衬线 34px；按钮加按压态 token；
  参与码改 sans+字距（等宽字体还给计时数字）；0 hex 保持。数据权利请求/
  记忆开关/测评码逻辑未动。
- **文章**：hex 24→0（模板内联渐变改 `.article-cover--fallback` 类，色值走
  token）；去 Google 字体；卡片 `--radius-card`/`--shadow-card`+主绿 hover；
  「阅读」小胶囊改 mint 底主绿字；标题 ≥1280 宋体衬线；AM8：900px 查询
  并入 1280——900–1279 渲染单列手机版式，≥1280 才给宽栏+双列卡栅。
- **网页语音（AM8 only）**：页内 900px 双列查询 → 1280px（900–1279 与汉堡
  头一致的手机版式）；LiveKit 通话流程未动。
- **hex 闸（CI ratchet）**：`src/pages+src/components` hex 行数 **1166 →
  1059**（基线 1205）；本批五个文件全部归零（按出现次数 110→0）。

## 三、对照图文件名清单（evidence/task-B12/）

改前（拷自 task-A3/，A2 后基线；本批页面在 B1–B5 均未被改过，即改前状态）：

- before-chat-desktop.png / before-chat-mobile.png
- before-call-prep-desktop.png / before-call-prep-mobile.png
- before-billing-desktop.png / before-billing-mobile.png
- before-account-data-desktop.png / before-account-data-mobile.png
- before-articles-desktop.png / before-articles-mobile.png
- before-voice-desktop.png / before-voice-mobile.png（AM8 清算留档）

改后（after-\*.png）：**延后补拍**（本 worktree 无 Playwright/e2e 栈；合并
mainline 后用 A3 截图脚本 `scripts/ui_capture.mjs` 以同参数抓 1440+390
双份补齐，命名 after-<page>-<vp>.png）。
