# UI 对齐客户参考站（07_WEBSITE）实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 把 cv-engine/frontend 的家长端按客户批准的 07_WEBSITE 参考实现一比一还原（桌面 1440 + 移动 390 双版式），补齐 6 个缺失页面，现存额外页面用同一设计语言 modern 融合。

**Architecture:** 先定地基（token/字体/资产/导航壳），再逐页双端改版（每页=独立任务+截图对比），最后补新页。参考站 replica 源码就是规格：坐标、文案、颜色都从 `07_WEBSITE/src/screens|texts` 取，不改客户参考包任何文件。

**Tech Stack:** Vue 3 + vue-router + Tailwind 4（仅作工具类，不做断点方案）+ vue-i18n；vitest（`tests/unit/`）+ Playwright（`e2e/`）；截图对比脚本（Playwright，复用本计划 A3 入库版）。

**Spec:**
- 差异报告：`docs/plans/ui-align-20261224/diff-report.md`（先读，含截图对 shots/）
- 客户参考包：`/Users/Apple/Documents/Project/Ask-Dr-Minna-Agent/000-Assets/User_requirements/07_WEBSITE`
  - 每屏几何/组件：`src/screens/<id>.tsx`；**逐字文案（唯一文案来源）**：`src/texts/<id>.json`；设计 token：`src/kit.tsx`；图片资产：`public/assets/`（60 个文件，含 pins 元数据 `src/pins.json`）
  - 页面→屏幕组合：`src/App.tsx` 的 `PAGES` 表

## 已按推荐默认拍板的 4 个决定（均可回退，改则同步改任务）

| # | 决定 | 影响 |
|---|---|---|
| D1 | 移动导航=**右上汉堡**（删底部导航 ParentBottomNav） | A2 |
| D2 | 登录页版式 1:1：方式 A=打开现有手机号/密码表单；方式 B=微信按钮摆位+「即将上线」提示 | B2 |
| D3 | 文字聊天独立页**保留**，用参考语言 modern 融入；home 快捷提问条移除（入口并入导航+通话页） | B1, B13 |
| D4 | 插入 disclaimer 确认书页 + consent 加昵称字段（后端 `consent/accept` 增加 `nickname` 可选字段） | C1, B4 |

## Global Constraints（每个任务都隐含遵守）

1. **文案逐字**来自 `07_WEBSITE/src/texts/*.json`（经客户校对的 approved strings），经 i18n `src/i18n/messages.ts` 下发；不自造文案。参考稿无对应文案的页（我们的额外页）沿用现有 zh 文案。
2. **颜色/字体只写 token**：所有新 CSS 用 `src/styles/tokens.css` 变量；禁止页面内十六进制字面量（`grep -rn "#[0-9a-fA-F]\{6\}" src/pages src/components` 在 CI 快闸中保持只增 token 文件一处）。
3. token 值以参考站采样为准（kit.tsx/replica.css）：底 `#f7f3ec`、卡片 `#fdfaf4`~`#fefdfb`、主按钮绿 `#4a6650`（按压 `#3f5a45`）、标题/正文 `#2f3b31`/`#6b6f68`、描边 `#4a6650`、页脚深绿 `#4b654f`（桌）/`#586c57`（移）、砖红 `#9b4a3c`、警示底 `#faecd6`、线 `#e4ddd1`。
4. **字体=系统栈**（去掉 Google Fonts CDN）：衬线 `Iowan Old Style, Georgia, Songti SC, serif`；正文 `PingFang SC, system-ui, sans-serif`；等宽仅计时数字。
5. **移动优先**：每个任务先做 390 版式（对照 m-稿），再做 1440（对照 d-稿）；390 下整页不得出现横向滚动（e2e 冒烟强制）。
6. **禁止把参考 comp 截图当页面素材**；规则元素（卡片/按钮/胶囊/图标）全部代码化；照片/图标用 A1 拷入的资产。
7. 保留全部现有功能（通话、字幕、小结、值班台上报、账单、账号与数据、多语言简/繁/EN）；改版=换皮+排版，不砍功能。i18n 三语 key 同步补（zh 为准，繁/EN 用现有翻译惯例）。
8. 测试命令：单测 `npm test`（vitest）；e2e `npx playwright test`（需 e2e 栈，见 `e2e/README`）；快闸 `bash scripts/ci.sh`（40s）。每任务收尾三项全绿。
9. 分支：`feat/ui-align-20261224`，每任务一 commit（`feat(ui-align): <task-id> <说明>`），全部完成后快闸+全量 e2e 绿 → 请用户过目截图对 → 合并 main。
10. Dr Minna 真实照片统一用 `portrait-source.jpg` 的裁剪（资产已按各页框好：d01/m01/m03/m04/m06/m07/m12/m16-portrait 等），**左上角 x<340,y<240 有 WinFlow 水印的原图不得直接上页**。
11. **前后对照证据（给 Leader 汇报用，硬性要求）**：每个任务收尾时——
    1. 把本任务涉及页面的「改前」截图从 `evidence/before-baseline/ours_{desktop,mobile}/<page>.png` 拷入 `evidence/task-<ID>/before-*.png`；
    2. 用 A3 的截图脚本抓本任务页面「改后」图（桌面 1440 + 移动 390 双份）存 `evidence/task-<ID>/after-*.png`（A3 入库前用 `/tmp/minna_ui_audit/capture.mjs` 同参数法）；
    3. 写 `evidence/task-<ID>/notes.md`：三节——「改前的问题（为什么要改）」逐条列（移动端没适配/按钮样式错/文案不对/颜色偏离…，引用 diff-report 对应小节）、「改了什么」、「对照图文件名清单」。要写业务大白话，Leader 直接能读。
    审查者核对三样齐全才算过；缺一样按 Important 处理。

## Review Focus（最常见的五个翻车点）

1. **390px 横向溢出**：固定宽度/负 margin/超长英文数字串（如测试数据标题「W8 视觉时间表 143215」）撑破容器 → 每任务 e2e 冒烟 `document.documentElement.scrollWidth <= 390`。
2. **底部预留类漏挂**：删底部导航后此问题消失，但汉堡抽屉打开时 body 需锁滚动（`overflow:hidden`）。
3. **双调色板回潮**：改版页面从 11 个硬编码文件里顺手抄色值 → 约束 2 的 grep 闸。
4. **i18n 漏 key**：新文案只写进 zh 忘了繁/EN，或重复 `parent.articles.*` 那类错层 → `tests/unit/i18nKeys.test.ts` 扩展：所有 `t('...')` 的 key 必须在三语 messages 中存在。
5. **consent 白屏回潮**：任何跳转用 `router.replace` 且渲染「已同意」兜底态，不允许裸空白（A4 e2e 钉死）。

---

## Wave A · 地基（token / 资产 / 导航壳 / 工具）

### Task A1: 参考资产拷贝 + tokens 重定版 + 字体本地化

**Files:**
- Create: `cv-engine/frontend/src/assets/ref/`（来自 `07_WEBSITE/public/assets/` 全部 60 文件，保留原文件名；`src/pins.json` 一并拷为 `src/assets/ref/pins.json` 供尺寸元数据）
- Modify: `cv-engine/frontend/src/styles/tokens.css`、`cv-engine/frontend/index.html`（删 Google Fonts link）、`cv-engine/frontend/src/style.css`（字体栈引用处）

**Interfaces:**
- Produces: 相对路径引 pins.json（如 `import pins from '../../assets/ref/pins.json'`；**真实形状 `{name: {src, size: [w, h]}}`**，后续任务取图用）；token 名沿用现有 `--color-*`/`--font-*`/`--radius-*`/`--shadow-*` 命名，值换成 Global Constraint 3 的采样值；新增 `--color-footer: #4b654f`、`--color-footer-mobile: #586c57`、`--color-brick: #9b4a3c`。hex 闸为**棘轮**：基线 1205，只许降（Step 4b 的实际形态）。

- [ ] **Step 1: 写失败测试** `tests/unit/tokens.test.ts`：断言 tokens.css 文本包含 `--color-page: #f7f3ec`、`--color-primary: #4a6650`、`--font-serif: 'Iowan Old Style'`，且 `index.html` 不含 `fonts.googleapis.com`。
- [ ] **Step 2: 跑红** `npm test -- tokens`。
- [ ] **Step 3: 实现**：拷贝资产（`cp -R`）；按约束 3 重写 tokens.css 值（变量名不变，防全局炸）；`index.html` 删字体 CDN 两行；`style.css` 字体栈去 Noto/Inter/Azeret。
- [ ] **Step 4: 跑绿 + 全量单测** `npm test`（若既有快照断言旧色值，按新 token 更新快照并在 commit message 注明）。
- [ ] **Step 4b: 立反回潮闸**：`scripts/ci.sh` 追加一行 grep 闸——`src/pages src/components` 下出现十六进制色字面量即失败（白名单仅 `tokens.css`/`scripts/`）。
- [ ] **Step 5: Commit** `feat(ui-align): A1 ref assets + retoken + local fonts`。

### Task A2: Header/汉堡抽屉 + 删底部导航 + 全站 Footer

**Files:**
- Modify: `src/components/parent/ParentHeader.vue`（重写）、`src/App.vue`（挂 Footer）、`src/style.css`（删 84px 预留块）
- Create: `src/components/parent/SiteFooter.vue`、`src/components/parent/MobileDrawer.vue`
- Delete: `src/components/parent/ParentBottomNav.vue` 及全部引用（grep `ParentBottomNav`）
- Test: `tests/unit/headerNav.test.ts`、`e2e/10-shell.spec.ts`

**Interfaces:**
- Produces: `SiteFooter.vue` props `{ variant: 'desktop' | 'mobile' }`（内容按 d05/m02：衬线字标、「联系 Dr Minna」、`电话 +852 2563 4800`、`WhatsApp +852 6022 9088`、链接 认识 Dr Minna→`/parent/about`、退出登录→`/login`、紧急一行 `遇到紧急情况，请马上拨打 999（香港、澳门），或 110、120（内地）。`）。
- Produces: `MobileDrawer.vue`（菜单项=桌面导航同列表：首页/认识 Dr Minna/育儿视频库/给疲惫的你/实用工具箱/我的计划 + 退出登录；打开时锁 body 滚动；Esc/遮罩关闭）。
- Consumes: A1 的 `logo-leaf.png` + 字体 token。
- 桌面 Header 按 d01：左=两行衬线字标+叶标（→`/parent`），中=六项导航（当前项下划线态，参考 d11 的 active 样式），右=「退出登录」描边胶囊；分钟数从 header 移除（分钟只出现在首页卡与通话页胶囊，与参考一致）。

- [ ] **Step 1: 写失败测试** `tests/unit/headerNav.test.ts`：挂载 Header→断言六个导航项与 href；断言 `ParentBottomNav` 不再被任何页面引用（读 router/pages 源码文本 grep）；`e2e/10-shell.spec.ts`：390 视口打开 `/parent`→点汉堡→抽屉含「认识 Dr Minna」→**断言抽屉打开时 `document.body` `overflow:hidden`**（Review Focus 2）→点击跳转 `/parent/about`（此路由 C2 前允许先占位空页）；1440 视口断言「退出登录」胶囊可见。
- [ ] **Step 2: 跑红**。
- [ ] **Step 3: 实现**（Header 重写/Drawer/Footer/删 BottomNav/删 84px 块；所有页面 remove 底导航引用后 `main.parent-page` 类保留无害）。
- [ ] **Step 4: 跑绿**（既有 e2e 若断言底导航文本，更新为汉堡路径）。
- [ ] **Step 5: 截图对比**：跑 A3 脚本，`/parent` 桌面+移动 header 区域与 `ref-d-home.png`/`ref-m-home.png` 顶部目测一致。
- [ ] **Step 6: Commit** `feat(ui-align): A2 shell — header/drawer/footer, drop bottom nav`。

### Task A3: 截图对比工具入库 + 390 溢出冒烟

**Files:**
- Create: `cv-engine/frontend/scripts/ui_capture.mjs`（从 `/tmp/minna_ui_audit/capture.mjs` 精简：只截我们站点；输出 `screenshots/<route>-<vp>.png`；`REF=1` 时截参考站 5173）
- Create: `e2e/11-mobile-overflow.spec.ts`
- Modify: `docs/plans/ui-align-20261224/README.md`（用法一段）

**Interfaces:**
- Produces: `node scripts/ui_capture.mjs --base http://localhost:5299 --token <jwt> --out screenshots/`；e2e 冒烟遍历路由表（13 条家长路由）断言 `scrollWidth <= 390`。

- [ ] **Step 1: 写失败测试** `e2e/11-mobile-overflow.spec.ts`（当前 myplan/audio 等会红）。
- [ ] **Step 2: 跑红**（预期 8 页失败——正是差异报告 §三 的清单）。
- [ ] **Step 3: 实现脚本与 spec**（此任务**不修**溢出——溢出由各页面任务自己修绿；本任务只立闸门。在 spec 顶部 `test.fixme` 标注「随 B 系列任务逐页摘牌」，每完成一页移一个 fixme）。后续每个 B 任务把自己的页面从 fixme 摘出并跑绿。
- [ ] **Step 4: Commit** `feat(ui-align): A3 capture script + overflow gate`。

---

## Wave B · 现有页双端改版（顺序即依赖）

### Task B1: home（d01–d05 / m01–m02）

**Files:** Modify `src/pages/parent/HomePage.vue`；Test `e2e/04-home.spec.ts`（更新断言）
**要点（对照 diff-report §5.1）：** 桌面 hero 换边（左文案卡+右满幅照片 `d01-portrait.jpg`）；分钟卡 56px 衬线数字「20 分钟」+说明三行+主按钮「和 Dr Minna 聊聊」→`/parent/call-prep`+「我的计划 →」→`/parent/plan`；「育儿视频库」8 格用 `icon-*.png`（上图标下两行标题）→`/parent/library?cat=`；「给疲惫的你」照片带 `d03-photo.jpg`+2 行（取目录前 2 条真实音频，标题走现有清洗逻辑）+「听一听」→`/parent/audio`；「实用工具箱」固定 3 张 teaser 卡（`photo-tool-schedule/behaviour/checklist.jpg`，标题 视觉时间表/行为记录表/孩子发展检查清单）分别 →`/parent/manual-schedule`、`/parent/toolbox`（暂替）、`/parent/checklist`（占位，C3 建成后换真链）；**移除快捷提问条**（D3）；Footer 由 A2 提供。
- [ ] Steps: 更新 e2e 断言跑红 → 实现（桌面+移动双版式）→ `npm test`+`npx playwright test e2e/04-home.spec.ts e2e/11-mobile-overflow.spec.ts` 绿 → 截图对比 ref vs ours（d01–d05、m01–m02 区域）目测过 → 摘 B1 的 overflow fixme → Commit `feat(ui-align): B1 home 1:1`。

### Task B2: login（d06 / m03）

**Files:** Modify `src/pages/parent/LoginPage.vue`；Test `e2e/wave8b-auth-and-presets.spec.ts`（更新）
**要点（D2）：** blob 异形照片 `m03-portrait.jpg`（border-radius 四角不等值抄 `m03` 屏幕）；白卡=大衬线「Ask Dr Minna」+说明两行+「认识 Dr Minna」描边胶囊→`/parent/about`（占位）；下方「方式 A · 用邮箱登录」实心→展开现有手机号/密码表单（账号输入 label 改「手机号 / 邮箱」占位保持手机号校验）；「方式 B · 用微信登录」描边→toast「微信登录即将上线」；底部小字两行=微信隐私说明（texts/m03）；注册入口改为说明行下「没有账号？联系学校获取邀请码」链到现有注册 tab。
- [ ] Steps: 同 B1 模式（红→实现→绿→截图对 ref/ours m03+d06→Commit `feat(ui-align): B2 signin 1:1 visual, WeChat placeholder`）。

### Task B3: consent（d08 / m05）+ 白屏修复 + 昵称

**Files:** Modify `src/pages/parent/ConsentPage.vue`、`src/services/parentAuth.ts`；Test `e2e/03-consent-accept.spec.ts`、`e2e/02-consent-gate.spec.ts`、`tests/unit/parentAuth.test.ts`
**要点（D4）：** 删双语引文前言；三卡文案精简到参考版（texts/d08）；新增「你希望 AI 分身怎么称呼你?」输入（选填，最多 12 字）+checkbox「我已阅读并同意以上关于 AI 使用和隐私的说明。」；`acceptConsent` body 带 `{ nickname }`；**已同意态**：`router.replace` + 渲染「你已同意，可开始使用」卡（不再裸空白）；服务端不支持 nickname 字段时 422→前端不阻塞（catch 后重发 `{}`，e2e 双后端形态都能过）。
- [ ] Steps: e2e 先红（昵称输入缺失+白屏复现）→ 实现 → 绿 → 截图对比 m05/d08 → Commit `feat(ui-align): B3 consent per ref + nickname + blank-state fix`。

### Task B4: avatar-call 沉浸式（d09 / m06）

**Files:** Modify `src/pages/parent/ParentAvatarCallPage.vue`（该文件硬编码色 155 处随本次改版全部迁 token）
**要点：** 进通话态隐藏 ParentHeader（页面自渲染顶部胶囊「本月面对面聊天还剩 mm:ss」=现有计时）；舞台大圆角（抄 m06 几何）；底部字幕气泡沿用现有字幕源；控件排布=移动：mic 大圆居中、左右「显示字幕」「返回首页」描边胶囊；桌面同排布放大；现有 chips/挂断小结/工具箱抽屉保留（chips 移到字幕气泡上方一行，样式贴参考胶囊）。
- [ ] Steps: 红端=e2e/07 或 wave16 相关断言更新 → 实现 → 绿 → 截图（错误态+真实会话各一张，与 m06/d09 对）→ Commit。

### Task B5: call-summary → 参考版「记下计划」（d10 / m07）

**Files:** Modify `src/pages/parent/CallSummaryPage.vue`
**要点（D4 昵称可选）：** 版式=人像卡 `m07-portrait.jpg`+对话气泡（显示小结摘要首句）+计划卡（textarea 一句话，预填现有 AI 计划）+主按钮「记下来，下次接着聊」→保存后跳 `/parent/plan`、描边「这次不保存」→`/parent`；现有通话指标（时长/分钟扣减）折叠为「本次通话详情」次要卡。
- [ ] Steps: 同模式；Commit。

### Task B6: audio 给疲惫的你（d13 / m09）

**Files:** Modify `src/pages/parent/AudioPage.vue`
**要点：** 顶部全宽照片背景 `d13-bg.jpg`（左上返回箭头）+衬线标题+副题「听一段来自 Dr Minna 的温暖声音」；行=白卡（左圆绿播放钮、题名+时长、右波形装饰 SVG）——保留现有 `<audio>` 播放与真实数据；底部 quota 条「本月面对面聊天还剩 N 分钟」+主按钮「和 Dr Minna 聊聊」→`/parent/call-prep`。此页从「零媒体查询」清单摘牌（A3 fixme）。
- [ ] Steps: 同模式；Commit。

### Task B7: toolbox hub 重构（d21 / m15）

**Files:** Modify `src/pages/parent/ToolboxPage.vue`；Create `src/constants/toolboxTools.ts`；Test `tests/unit/toolboxTools.test.ts`、`e2e/wave11-fe-polish.spec.ts`（更新）
**Interfaces:**
- Produces: `toolboxTools.ts` 导出 `TOOLBOX_TOOLS: { id: 'zones'|'pride'|'planb'|'thermometer'|'schedule'; title; blurb; photo; manualRoute; }[]`（五条，title/blurb 逐字取 texts/d21：情绪调节区/PRIDE 技巧（PCIT）/协作解决问题 · B 计划/情绪温度计/视觉时间表）。
**要点：** 顶部「草稿 · 待 Dr Minna 审核」警示胶囊（`--color-warn-*`）；大照片 `toolbox-open.jpg`（桌面加 5 个点击热区、移动隐藏热区）；5 张工具卡（图+题+一句话）→`/parent/manual-<id>`（C4 建成前路由占位）；**现有演示视频+PDF 功能**收进页尾「演示视频与打印卡」折叠区（保留原数据源调用）。
- [ ] Steps: 单测先红（五条目与路由映射）→ 实现 → 绿 + e2e → 截图 → Commit。

### Task B8: myplan（d16 / m12）

**Files:** Modify `src/pages/parent/MyPlanPage.vue`
**要点（D4）：** 标题改「我的计划」（与导航一致）；问候行「你好，{nickname}。」（无昵称回退「你好。」）+「本月面对面聊天还剩 N 分钟」；「上次保存的计划」卡=最新一条行动方案（修改→inline 编辑、删除→现有删除逻辑）+两条胶囊按钮；人像卡 `m12-portrait.jpg`+文案「你开始说话时才计时。面对面时间用完后，还可以用语音聊。」+主按钮「和 Dr Minna 聊聊」；现有完整行动方案列表+复盘笔记历史保留在下方（折叠「全部计划与复盘」）。
- [ ] Steps: 同模式（摘 overflow fixme）；Commit。

### Task B9: emergency（d18 / m13）

**Files:** Modify `src/pages/parent/EmergencyPage.vue`；Test `e2e/09-emergency.spec.ts`（更新）
**要点：** 移动顺序=①砖红卡：标题「如有即时危险，请马上拨打」+三枚实心砖红胶囊（香港 / 澳门 · 999、内地 · 报警 110、内地 · 急救 120，`tel:` 保留）②白卡「情绪支援热线」（撒玛利亚 +852 2389 2222 / 全国 12356，保留我们多出的热线行）③砖红字「这段对话已经标记，Dr Minna 或当值的工作人员会马上收到通知。」（有会话标记时显示，无则隐藏——沿用现有上报逻辑）④「可以联系」描边卡（三条转介）⑤按钮排=「继续聊」实心→`/parent/avatar-call` 最近会话或 `/parent` + 「返回首页」描边；「上报值班台」保留为③下方的描边砖红按钮。桌面=左右双卡（d18：转介左+紧急右）。
- [ ] Steps: 同模式；Commit。

### Task B10: queue + 离线态（d17）

**Files:** Modify `src/pages/parent/QueuePage.vue`
**要点：** 排队卡=「等 N 分钟 · 前面还有 N 位」大字+描边「先看看育儿视频」→`/parent/library`；新增离线监听（`online/offline` 事件）：离线时渲染 `icon-wifi-off.png` 离线卡+「重新连接」按钮（恢复即回到排队态）。此页摘 overflow fixme。
- [ ] Steps: 同模式；Commit。

### Task B11: library + video（d11 / d12 / m08）

**Files:** Modify `src/pages/parent/LibraryPage.vue`（该文件硬编码色随改版迁 token）
**要点：** 列表版式→参考大卡：封面照片（ tantrum/sofa 组用 `photo-video-*.jpg` 映射现有目录封面，无封面条目用首帧或 `photo-video-reading.jpg` 兜底）+时长 badge（右上角「3:20」样式）+标题；点卡进播放态（同页展开或 `/parent/library/:id`）：播放器 chrome + 「提示卡」（播放器下白卡，内容=该视频配套提示，取现有数据或 texts/d12 的通用提示）+主按钮「和 Dr Minna 聊聊」+「下一支视频」行（m08）；分类胶囊 rail 保留在页首。
- [ ] Steps: 同模式；Commit。

### Task B12: 额外页 modern 对齐（chat / call-prep / billing / account-data / articles）

**Files:** Modify 上述五个页面
**要点（D3）：** 只做「贴 token+参考组件语言」：卡片圆角/阴影/按钮胶囊/标题衬线化（中文标题用宋体衬线参考 d13/d15 的处理）、间距统一 `--radius-card`/`--shadow-card`；每页 390 适配（摘 overflow fixme）；chat 页顶部加返回+标题「文字」；call-prep 三条规则改三张图标卡（`icon-shield-lock/icon-hourglass/icon-ai-head.png`）。不搬参考稿（无对应稿）。
- [ ] Steps: 分两个 commit（chat+call-prep 一个、其余一个）；每步跑绿后截图自检。

### Task B13: bug 修复包收尾

**Files:** Modify `src/i18n/messages.ts`、`src/pages/parent/ToolboxPage.vue`（死链）、`src/router/index.ts`；Test `tests/unit/i18nKeys.test.ts`（扩展）、`e2e/12-404.spec.ts`（新）
**要点：** ①i18n key 层级修正（`parent.articles.*` 或改引用顶层 `articles.*`）+ i18nKeys 测试升级为「扫描全部 `t(` 调用，key 必须三语齐」②toolbox「返回继续聊天」死链改指 `/parent/chat` ③router 加 catchAll `/:pathMatch(.*)*` → 404 页（复用参考语言：居中卡片+「返回首页」）。
- [ ] Steps: 测试红→修→绿→Commit `fix(ui-align): B13 i18n keys, dead link, 404`。

---

## Wave C · 缺失页新建

### Task C1: disclaimer 家长知情与确认书（d20 / m14）+ 流程接线

**Files:** Create `src/pages/parent/DisclaimerPage.vue`、`src/constants/disclaimerSections.ts`；Modify `src/router/index.ts`（`/disclaimer`）、`src/pages/parent/LoginPage.vue`（成功后跳 `/disclaimer`）、`src/router/guards.ts`（`/disclaimer` 入受保护表）；Test `e2e/13-disclaimer.spec.ts`
**Interfaces:**
- Produces: `disclaimerSections.ts` 导出六节（逐字取 texts/d20：AI 工具非医疗、60 天保存、周碧潾博士复核范围、删除权利、AI 标识、确认），`{ id, heading, paragraphs: string[] }[]`。
**要点：** 四个 checkbox（对应 2/3/4/6 节确认）全勾才能点「同意并继续」→`/consent`；打印按钮 `window.print()`+`@media print` 样式（参考 d20 自带 print stylesheet 行为）；已同意用户直访显示已勾选只读态。
- [ ] Steps: e2e 红（缺页+未全勾按钮禁用断言）→ 实现 → 绿 → 截图 m14/d20 对比 → Commit。

### Task C2: about 认识 Dr Minna（d07 / m04）

**Files:** Create `src/pages/parent/AboutPage.vue`；Modify router；Test `e2e/14-about.spec.ts`
**要点：** 左人像 `d07-portrait.jpg`+右侧「Dr Minna Chau」大衬线名+专长卡/资历卡（文案 texts/d07 逐字）+联系条（桌面浅色条/移动深绿卡，电话+WhatsApp 同 Footer）；入口=Footer「认识 Dr Minna」+汉堡菜单（B2 的登录页胶囊同链）。
- [ ] Steps: 同模式；Commit。

### Task C3: checklist 孩子发展检查清单（d15 / m11）

**Files:** Create `src/pages/parent/ChecklistPage.vue`、`src/constants/checklistQuestions.ts`；Modify router、home teaser 卡链接（B1 占位换真链）；Test `tests/unit/checklistQuestions.test.ts`、`e2e/15-checklist.spec.ts`
**Interfaces:**
- Produces: `checklistQuestions.ts`：`TABS = ['development','adhd','asd']`（标题 发展里程碑 / ADHD（专注力和活动量） / ASD（社交和沟通））；`QUESTIONS: Record<Tab, {id, text, desktopOnly?: boolean}[]>`——题干逐字取 texts/d15；`desktopOnly` 的题在移动不渲染（参考：桌面 4 题/移动 3 题）。每题三选「会了 / 还没有 / 不确定」；「看结果」→ 统计卡（会了 N / 待关注 M）+「返回首页」。
- [ ] Steps: 单测（题数、desktopOnly 过滤、统计）红→实现→绿→截图 m11/d15→Commit。

### Task C4: manual 模板 + 5 个使用说明页（d22–26 / m16–20）

**Files:** Create `src/pages/parent/ManualPage.vue`（模板，按 `route.params.id` 渲染）、`src/constants/manuals.ts`；Modify router（`/parent/manual-:id`）、toolbox hub 链接换真路由；Test `tests/unit/manuals.test.ts`、`e2e/16-manual.spec.ts`
**Interfaces:**
- Produces: `manuals.ts`：`MANUALS: Record<id, { title; draftBadge: true; sections: { what: string[]; when: string[]; steps: string[]; say: string[]; caution: string[]; source: string } }>`——**全部文案逐字取 `07_WEBSITE/src/texts/d22…d26 + m16…m20` 对应 JSON**（两稿不一致时以桌面稿为准并在 PR 描述列出）。
**要点：** 模板结构=标题+草稿胶囊+「是什么」段+「什么时候用」列表+「怎么做」编号鼠尾草圆点+「可以这样说」薄荷底对话块（`--color-panel`）+「要留意」+「出处」小字；底部「打印」+「和 Dr Minna 聊聊」两按钮；桌面两栏（正文+侧栏导航条 d22 布局）。
- [ ] Steps: 单测（5 id、节数与参考一致：zones 5 步/pride 5/planb 3/thermometer 5/schedule 5）红→实现→绿→五页截图对 m16–20→Commit `feat(ui-align): C4 manuals template + 5 pages`。

### Task C5: admin 配色贴齐（低优先 P2）

**Files:** Modify `src/components/admin/AdminLayout.vue`
**要点：** 侧栏渐变 `#4d6952→#4e6a53`、徽章三态色（待审 `#fae7c0`/已发布 `#e4ecdd`/草稿 `#f6ead8`+`#8a5a2b`）；核对发布面板是否有「Dr Minna 已看过并确认内容」checkbox（参考 d19 有；无则加，提交时随 payload 传 `confirmed_by_minna: true`——后端无此字段则仅前端记录并 TODO 注明）。
- [ ] Steps: 截图对 d19 → 实现 → 既有 admin e2e 绿 → Commit。

---

## 完成定义（DoD）

1. `bash scripts/ci.sh` 绿 + `npx playwright test` 全绿（本地 e2e 栈）；
2. `node scripts/ui_capture.mjs` 重跑，22 组对比图人工过目（差报告 §二 全表无 🔴）；
3. A3 溢冒烟 13 路由全绿（无 fixme 剩余）；
4. 手机（390 实机 or DevTools）人工过一遍：登录→确认书→开始之前→首页→听音频→工具箱→使用说明→通话→小结→我的计划→紧急求助 全链路；
5. 4 个默认决定（D1–D4）在 PR 描述里列出，请用户与客户确认，任一翻转走对应任务回退分支；
6. **证据齐全**：`evidence/` 下每个任务都有 before/after 双端图 + notes.md，且已生成 Leader 单文件汇总 `evidence/leader-report.html`（业务语言、图优先、每项含「改前问题→改了什么→改后效果」）。
