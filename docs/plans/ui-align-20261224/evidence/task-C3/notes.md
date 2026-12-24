# Task C3 证据笔记：孩子发展检查清单（参考屏 d15 桌面 / m11 移动）

> 并行 worktree 任务（分支 `feat/ui-c3-checklist`）。按本计划的并行约定：
> **「改后」截图（A3 截图脚本，桌面 1440 + 移动 390）推迟到控制台合并后统一抓取**，
> 本目录先入「参考目标图」两份；改前状态本页不存在，无独立截图（见下）。

## 一、改前的问题（为什么要改）

- **页面完全不存在**：`/parent/checklist` 在 16 条路由的基线里没有这个目的地
  （diff-report §3 列为「6 个客户页面我们完全没有」之一，§4 表第 18 行：
  「checklist 孩子发展检查清单（d15 / m11）—— 无 —— 🔴 缺页（3 个 tab，桌面 4 题/移动 3 题）」）。
  本 worktree 基线（44824fc）里连占位路由都还没有；主树上 B1 用「建设中」占位卡
  顶住了同一路径（未提交），点击只会看到占位卡，看不到任何题目。
- **改前=页面不存在（A2 占位页无独立截图）**：before-baseline 的 16 路由截图
  （ours_desktop / ours_mobile）不含 checklist，故本目录没有 ours 改前图，只有参考目标图。

## 二、改了什么

- 新建真页 `src/pages/parent/ChecklistPage.vue` + 题库 `src/constants/checklistQuestions.ts`，
  路由 `/parent/checklist`（家长登录守卫、浏览器标题表都挂上）。
- 三个 tab（发展里程碑 / ADHD（专注力和活动量）/ ASD（社交和沟通）），换 tab 只换高亮、
  答案保留 —— 与参考 replica 行为一致（replica 的题卡数组不随 tab 变化）。
- **桌面 4 题 / 移动 3 题**：第 4 题「社交：孩子会注意其他孩子并一起玩」是桌面专属
  （参考稿 m11 只有 3 张卡），移动版式真不渲染（computed 过滤，不是 CSS 藏）。
- 每题三选「会了 / 还没有 / 不确定」，选中变深绿胶囊（单选互斥）。
- 「看结果」→ 统计卡：**会了 N / 待关注 M**（「还没有」「不确定」都算待关注，
  未答不计）+「返回首页」按钮 —— 这张统计卡是任务接口的新增交互，参考稿没有
  （参考稿「看结果」直接回首页），文案来自任务接口定义。
- 顶部说明条逐字保留参考稿的免责口径（「它不能做诊断。你的回答不会保存」）；
  答案只放本地内存，刷新即清空，不写任何服务。
- 移动版式左上加了返回箭头（→ 实用工具箱，参考稿 m11 同款）；桌面参考稿没有返回箭头。
- 文案三语齐全（简/繁/EN，zh-CN = 客户校对稿逐字）；颜色全部走 tokens.css 新增的
  C3 token 组（15 个，d15/m11 逐屏采样），页面零十六进制字面量（hex ratchet 1201 ≤ 1205）。
- 细节偏离（有意，e2e 会钉）：参考稿移动端第三个 tab 文字被裁掉半截（replica 的
  绝对定位副作用），我们的 tab 平分一行、三枚完整可见，避免横向滚动。
  参考稿页题 60px 无全局头，我们的页在 107px 头之下，标题取 44px/24px 同族缩放。
- **fix round 1（评审 Important 的副作用与修复）**：上面的「tab 平分一行」有一个
  没记录到的副作用 —— 390 下每枚 tab 只有 ≈115px，装不下「ADHD（专注力和活动量）」
  单行（≈140px），选中 tab 的奶油色字（--color-footer-text）会溢出胶囊、落在奶油色
  轨道（--color-tabtrack-mobile）上，选中标签边缘的字实际隐形（奶油对奶油）。
  参考稿靠给 tab2 加宽（150pt）避开，但等分三枚做不到。**修复**：移动版式
  `.cl-tab` 改 `white-space: normal`（长标签在胶囊内换成两行，字全部落在选中绿底上）；
  桌面媒体块恢复 `nowrap`（每枚 ≈420px，单行装得下，保持参考单行版式）。
  e2e 补钉：390 下逐个 tab 选中后断言 `scrollWidth ≤ clientWidth + 2`（不溢出胶囊）。

## 三、对照图文件名清单

- `before-baseline/target-desktop.png` —— 参考目标（d15 桌面 1440），客户批准稿。
- `before-baseline/target-mobile.png` —— 参考目标（m11 移动 390），客户批准稿。
- 改前 ours 图：**无**（页面不存在；A2 的 16 路由基线截图不含本页）。
- 改后 ours 图：`after-desktop.png` / `after-mobile.png` —— **控制台合并后用 A3 截图脚本
  补拍**（1440 + 390 双份），与本笔记同目录归档。

## 四、给控制台的合并提示（共享文件只留一条）

主树上 B1（未提交）已用 ComingSoonPage 注册过 `/parent/checklist`。合并本分支时：

1. `src/router/index.ts` 路由块：保留 C3 的 `ChecklistPage.vue` 块，删 B1 的占位块
   （`component: ComingSoonPage.vue, props: { titleKey: … }`）；`/parent/manual-schedule` 占位块保留（C4 未完成）。
2. `PARENT_CATALOG_ROUTES` 的 `'/parent/checklist',` 只留一条。
3. `ROUTE_TITLES` 的 `'/parent/checklist': …` 键只留一条（C3 用 `parent.checklist.title`，
   B1 用 `parent.home.toolChecklist`，两把 key 三语都有，取哪条都出标题）。
4. `src/i18n/messages.ts`：B1 在三语 `parent.home` 里加过 `toolChecklist`（等工具箱卡文案）；
   C3 新增的是独立的 `parent.checklist` 段（22 key × 3 语），两段并存不冲突，各自保留。
5. `tests/unit/i18nKeys.test.ts` 钉数：B1 提到 1085，C3 加 22 → 合并后应为 **1107**
   （三语同数；跑一遍测试即知）。

## 五、验证（本 worktree，2026-12-24）

- `npm test`：14 文件 / 128 用例全绿（新增 checklistQuestions.test.ts 16 用例，TDD 先红后绿）。
- `npm run type-check`（vue-tsc -b）：绿。
- `npm run build`：绿，产出 `ChecklistPage-*.js/css` chunk。
- hex ratchet：`src/pages+src/components` 六位十六进制计数 1201 ≤ 基线 1205（新页 0 处）。
- `scripts/check_docs_index.py` / `check_spec_matrix.py`：0 问题。
- e2e `e2e/15-checklist.spec.ts` 已写好 **但未执行**（并行约定：控制台合并后统一跑）。
