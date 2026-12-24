# Task C5 证据笔记：admin 配色贴齐（P2）

## 一、改前的问题（为什么要改）

- **侧栏绿色不对**：我们的后台侧栏是一整块深绿平涂（`--color-primary-active`
  = `#3f5a45`，按压绿当了底色）；参考 d19 的侧栏是**上下渐变**
  `#4d6952 → #4e6a53`，比我们的浅一档、也更暖（见对照图 target-desktop.png 左侧）。
- **选中导航项样式反了**：参考站选中项是**灰绿浅底 `#cbcbb9` + 深绿字
  `#3a4a3d`**（像一块浅色高亮）；我们是「主绿实底 + 白字」，视觉上比参考重。
  未选中项参考站用米白 `#f1ebdf`，我们偏冷白。
- **状态徽章三态色偏离**：参考 d19 待审核徽章底 `#fae7c0`/字 `#7a4200`、
  已发布徽章底 `#e4ecdd`/字 `#335a3d`（草稿态取参考包 toolbox.tsx 徽章
  底 `#f6ead8`/字 `#8a5a2b`/描边 `#ead6b8`）；我们的审核台徽章用的是
  自配的 `#f4ead6`/`#92641c`（琥珀）和 `#e6efe4`/`#3d6b4f`（绿），和参考
  色一比明显偏灰偏暗。
- **发布面板缺确认框**：参考 d19 的发布面板有「**Dr Minna 已看过并确认
  内容**」checkbox（d19.check 逐字文案），我们的审核台批准发布前没有这
  道确认，等于少了「医生本人确认」这步的产品表达。

## 二、改了什么

- `src/styles/tokens.css`：新增 `/* ---- C5 admin ---- */` 注释块，14 个
  新 token（侧栏渐变两端/导航米白/选中胶囊底与字/sage/确认框描边/
  徽章三态底·字·草稿描边），全部取自 d19-admin 屏与 toolbox.tsx 采样。
- `src/components/admin/AdminLayout.vue`：
  - 侧栏底色改 `linear-gradient(180deg, #4d6952 0%, #4e6a53 100%)`（token 引用）；
  - 品牌字/图标、未选中导航项改米白 `--color-admin-nav-text`（#f1ebdf）；
  - 选中导航项改灰绿胶囊 `--color-admin-nav-active`（#cbcbb9）+ 深绿字
    `--color-admin-nav-active-text`（#3a4a3d），带参考站的轻投影。
- `src/pages/admin/KnowledgeReviewPage.vue`（d19 对应的审核发布台）：
  - 发布状态徽章换 token：已发布 `#e4ecdd`/`#335a3d`，待审核
    `#fae7c0`/`#7a4200`（顺手清掉 4 个页面内十六进制字面量，hex ratchet
    1205 → 1199，只减不增）；
  - 发布面板新增「Dr Minna 已看过并确认内容」确认框（28px 圆角方框 +
    sage 勾，样式按 d19.checkbox 采样），勾选后**批准发布**时随 payload
    传 `confirmed_by_minna: true`，操作成功后复位。
  - 说明：当前数据模型没有「草稿」状态（STATUS_KEYS 无 draft），草稿徽
    章 token 已备好（`--color-admin-badge-draft*`），后续有草稿态的页面
    直接引用；内容队列（WP3a）面板本次未动，保持范围最小。
- `src/services/adminKnowledge.ts`：`reviewVersion()` 增加可选第 4 参，
  勾选确认后在请求体附 `confirmed_by_minna: true`。**后端 review 端点尚
  无此字段，先仅前端上报**，代码内已留
  `// TODO(backend): persist minna-confirmed flag`（同 C4 nickname 先例）。
- `src/i18n/messages.ts`：新增 `admin.review.minnaConfirmed` 三语
  （zh 逐字 = d19.check「Dr Minna 已看过并确认内容」；繁「Dr Minna 已看
  過並確認內容」；EN「Dr Minna has reviewed and confirmed this content」），
  i18nKeys 叶子数 pin 1141 → 1142。
- 验证（worktree 内，禁跑 Playwright）：`npm test` 147/147 绿、
  `npm run type-check` 绿、`npm run build` 绿。既有 admin e2e
  （e2e/10-admin.spec.ts、e2e/wave6.spec.ts）留给合并后 controller 跑。

## 三、对照图文件名清单

| 文件 | 说明 |
| --- | --- |
| `before-desktop-admin.png` | 改前：我们后台代表页（admin-users 桌面 1440，before-baseline 拷入） |
| `target-desktop.png` | 目标：参考站 d19 助理后台（ref_desktop/admin.png 拷入） |
| `after-desktop-admin.png` | **改后：本次缺，worktree 禁 Playwright，由 controller 合并后补抓** |

（移动端：参考包 d19 仅桌面稿，admin 后台本就无 390 版式要求，故只出桌面对。）
