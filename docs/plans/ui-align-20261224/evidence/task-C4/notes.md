# Task C4 · manual 模板 + 5 个使用说明页（d22–26 / m16–20）

## 改前的问题（为什么要改）

1. **这 5 个页面在我们站上根本不存在**（diff-report §二 点 3、§三 表 12–16 行）：客户参考站给每件工具配了一份使用说明（情绪调节区 / PRIDE 技巧 / 协作解决问题·B 计划 / 情绪温度计 / 视觉时间表），我们的前端没有任何对应路由——`evidence/before-baseline/ours_desktop|ours_mobile/` 里没有 manual 系列，因为无页可截。
2. **旧工具箱没有通往说明页的入口**：现存 `/parent/toolbox` 是「演示视频 + 打印 PDF」长列表（diff-report §四），与客户稿「工具箱照片热点 + 五张工具卡 → 使用说明」的结构不同。工具箱 hub 本身的改版归 Task B7（并行分支），本任务负责把 5 条说明页路由挂好（`/parent/manual-zones|pride|planb|thermometer|schedule`），B7 直接链真路由。
3. **内容是客户校对流程的一部分**：参考稿每页顶部都带「草稿 · 待 Dr Minna 审核」胶囊，正文是待审核的家长简介（参考包 toolbox.tsx 注释明说"全部为待审核草稿"）。缺页 = 这条内容流水线断在那边。

## 改了什么

- **共用模板** `src/pages/parent/ManualPage.vue`：一比一还原参考包 `toolbox.tsx` 的 `Manual` 组件（五份手册就是同一个模板换内容——逐个核对了 d22–d26 屏文件，只有 steps/says 数量不同）。移动优先 390（插图 150px 居中堆叠、节卡 18px 内边距），≥1280 切桌面 900px 单栏文档（插图 200px 与标题同行）；六个节 = 是什么 / 什么时候用 / 怎么做（鼠尾草编号圆点）/ 可以这样说（薄荷底对话块）/ 要留意 / 出处小字；顶部草稿胶囊、底部「下载打印 · PDF」+「回去和 Dr Minna 接着聊」两颗按钮；打印样式（隐藏胶囊/按钮/返回，节卡去阴影描边防跨页截断）。
- **逐字内容** `src/constants/manuals.ts`：`MANUALS` 五份手册全部文案逐字取自 `07_WEBSITE/src/texts/d22…d26 + m16…m20`（桌面稿为基准）。**桌面 vs 移动稿逐字比对：五对手册零漂移**（同一份文字），无「桌面 wins」取舍要记录。步骤数按参考屏文件参数：zones 5 / pride 5 / planb 3 / thermometer 5 / schedule 5；「可以这样说」条数 3/3/2/2/2。单元测试 `tests/unit/manuals.test.ts`（TDD 先红后绿）钉死 5 个 id、节数、步骤/条数与 13 处整句逐字抽查。
- **路由**：`/parent/manual-:id` 参数路由（名称 `parent-manual`）+ 守卫表 `PARENT_CATALOG_ROUTES` 与 `ROUTE_TITLES` 各补 5 条具体路径（append-only，`// C4 manuals` 注释块）；未知 id 渲染兜底卡，不留裸空白。
- **i18n**：界面文案（草稿胶囊、六个节标题、两颗按钮、文档标题、兜底卡）走 `parent.manuals.*` 三语齐全（zh 为准，繁/EN 按现有翻译惯例）；i18nKeys 钉数 1074→1086。
- **token**：新增 `--color-mint-panel: #eef2ea`（「可以这样说」对话块底色，参考包 toolbox.tsx 采样；十六进制只进 tokens.css 一处）。页面背景/卡片/主绿/警示胶囊均复用现有 token，页面文件零十六进制字面量。
- **正文语言的决定**：参考稿正文是「待 Dr Minna 审核」的草稿，按约束 1「不自造文案」，正文暂只下发中文原稿（MANUALS 数据，仿站内 catalog 数据直出的先例），繁/EN 译文等审核定稿后再补；界面壳文案三语齐全。**如需三语正文请 Leader 拍板**。

## 对照图清单

- 改前：**页面不存在**（`before-baseline/ours_desktop|ours_mobile/` 无 manual 系列，无法提供改前截图）。
- 改后：**延期到合并后由 controller 统一抓取**（本工作树禁跑 Playwright）——A3 截图脚本对 `/parent/manual-<id>` 五条路径各抓桌面 1440 + 移动 390 两份，补入本目录 `after-desktop-<id>.png` / `after-mobile-<id>.png`。
- 客户目标（本次已拷入，供并排对照）：
  - `target-desktop-zones.png` `target-desktop-pride.png` `target-desktop-planb.png` `target-desktop-thermometer.png` `target-desktop-schedule.png`
  - `target-mobile-zones.png` `target-mobile-pride.png` `target-mobile-planb.png` `target-mobile-thermometer.png` `target-mobile-schedule.png`
- 结构核对：实现与 `target-desktop-zones.png` 逐节比对一致（单栏 900px 文档 + 六节卡 + 两按钮）；e2e `e2e/16-manual.spec.ts`（合并后跑）钉五条路径双端渲染 + 390 无横向滚动。
