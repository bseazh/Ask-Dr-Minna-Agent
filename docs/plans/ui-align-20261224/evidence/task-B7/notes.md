# Task B7 · toolbox hub 重构 → 客户参考「实用工具箱」（参考稿 d21 桌面 / m15 手机）

页面：`/parent/toolbox`（实用工具箱 hub）
改版日期：2026-12-24 · 分支 `feat/ui-b7`（worktree，BASE ee37130）

## 一、改前的问题（为什么要改）

对照差异报告 `docs/plans/ui-align-20261224/diff-report.md` §2 映射表第 11 行（🔴 内容模型不同）、§四 移动端策略行（8 个零媒体查询页之一）、§5.6：

1. **内容模型整个不对**：参考稿是**客户定稿的 5 个固定工具**（情绪调节区 / PRIDE 技巧（PCIT）/ 协作解决问题 · B 计划 / 情绪温度计 / 视觉时间表），每张卡=图+题+一句话，点开是使用说明；旧页是**目录驱动的 N 行长列表**（后台传几条显示几行），跟参考站的「工具箱里五件工具」完全不是一回事。
2. **测试数据裸标题直接暴露**：旧列表直接渲染后台条目名，家长会看到「W8 视觉时间表 143215」这种录入测试串（改前桌面截图第 5 行）。
3. **没有草稿标识**：参考站整族工具页顶部都有「草稿 · 待 Dr Minna 审核」警示胶囊（这批内容是待审核草稿），旧页没有。
4. **桌面是 375px 窄柱**：旧页 `max-width:375px` 无媒体查询，1440 桌面挤在中间一条，两侧大片空白（diff-report 点名的 8 个零媒体查询页之一）；没有大照片导览、没有工具卡网格。
5. **颜色偏离参考**：旧页用旧调色板（`#3d5d49` 按钮绿、`#f7f6ee` 页底、`#294d39` 标题等 29 处十六进制字面量），不走 tokens.css（约束 2）。
6. **死链隐患**：diff-report §5.6 指出 toolbox「返回继续聊天」曾指向未注册路由——`/session/:id` 现已注册（此前任务修复），本任务保留该入口行为并随版式迁移。

## 二、改了什么

- **按参考稿 1:1 重排 hub**（手机 <1280 对照 m15，桌面 ≥1280 对照 d21，AM8 断点口径）：顶部「草稿 · 待 Dr Minna 审核」警示胶囊（用 C5 预留的 d21 采样 token `--color-admin-badge-draft*`，与参考值逐值一致）→ 40px 大标题「实用工具箱」（页题复用既有 i18n `parent.toolbox.title`）→ **大照片 `toolbox-open.jpg`（4:3）**，桌面叠加 **5 个点击热区**（百分比几何逐值取参考站 toolbox.tsx 的 HOTSPOTS 表，悬停白环高亮，点击 → 使用说明），移动端隐藏热区 → 提示行「点一点工具箱里的工具，打开使用说明。」（d21.hint 逐字）→ **5 张固定工具卡**（图+题+一句话，移动单列横排 / 桌面 1240px 五列纵排），全部 → `/parent/manual-<id>`（C4 已建成的路由，无占位）。
- **新建常量 `src/constants/toolboxTools.ts`**：`TOOLBOX_TOOLS` 五条的 id/顺序/title/blurb 逐字取 texts/d21-toolbox.json（与 m15 移动稿逐字比对零漂移），photo 指向 A1 拷入的 `src/assets/ref/tool-<id>.jpg`，manualRoute 映射 `/parent/manual-<id>`；`TOOLBOX_HOTSPOTS` 钉热区几何。与 C4 的 MANUALS 同一取材口径：草稿正文只下发中文原稿，不另造繁/EN 译文；界面文案走 i18n 三语。TDD：`tests/unit/toolboxTools.test.ts` 先红（模块不存在）后绿（5 条）。
- **i18n**：三语同步 +3 key（`parent.toolbox.draftBadge` / `hubHint` / `hubSection`，前两者取参考稿逐字文案）；页题复用既有 `parent.toolbox.title`（值本就是参考稿逐字「实用工具箱」）不计 key 数；i18nKeys 钉住计数 1157 → 1160（测试内已加 B7 日期注释）。
- **现有演示视频 + PDF 功能原样保留**：`fetchHomeCatalog` / `fetchPlayUrl` / `toMediaUrl` / `formatDuration` 调用与 `?item` 直达、加载/失败/重试、`?from=session` 返回继续聊天等行为一行未删，整体收进页尾**「演示视频与打印卡」折叠区**（`<details>`，**默认展开**——见下方如实说明）；loading/error 态渲染在折叠区外，保证离线时家长仍能看到「加载失败 + 重试」（chaos_and_i18n 既有断言依赖）。
- **色彩全部 token 化**：本页十六进制字面量 29 → 0（唯一样式值 `rgba(255,255,255,.16)` 为非十六进制写法），不新增 token；ci.sh 十六进制闸计数 BASE 1166 → 实测 1137（净减 29，旧页 29 处、新页 0 处，闸门只认总量）。
- **测试**：单测新增 5 条（toolboxTools）全绿，全套 159 绿；`e2e/wave11-fe-polish.spec.ts` 追加第 4 条「B7 toolbox hub」——1440 桌面钉住徽章/标题/大照片（naturalWidth=1536）/5 热区 href 与 5 卡 href 逐一等于 `/parent/manual-<id>` 并点卡跳转 manual-zones，390 移动钉住热区隐藏 + `scrollWidth ≤ 392` + 页尾折叠区可达（列表或空态二选一可见，不依赖后台种子数据）。

## 三、对照图清单（本目录）

| 文件 | 内容 |
|---|---|
| `before-desktop-toolbox.png` / `before-mobile-toolbox.png` | 改前（旧目录驱动列表：测试数据裸标题、375px 窄柱、无草稿标识；拷自 evidence/task-A3 同页截图） |
| `target-desktop-toolbox.png` / `target-mobile-toolbox.png` | 客户参考目标稿（07_WEBSITE d21 / m15，拷自 evidence/before-baseline/ref_{desktop,mobile}/toolbox.png） |
| `after-*.png` | **本任务不产出**：worktree 隔离环境不跑 Playwright（任务纪律），改后截图由 controller 在合并后统一补抓（见如实说明 1） |

## 如实说明

1. **改后截图（after-*）按 worktree 纪律延后到 controller**：本任务在隔离 worktree 只做 `npm test` + `type-check` + `build` 三闸，不跑 Playwright、不截图；合并 mainline 后由 controller 用 A3 截图脚本补抓 `after-desktop-toolbox.png` / `after-mobile-toolbox.png`（1440 / 390 双份）补齐对照。
2. **折叠区默认展开**：参考稿 d21/m15 没有这一节（演示视频+PDF 是我们现有功能，brief 指定收进页尾折叠区）。默认展开的原因：① wave8-upload-center 的既有 e2e 断言 `.tool-row` 可见、点击后 `.player` / `.download-button` 可见——默认收起会全部不可见；② 该功能原是页面主体，静默收起等于功能降级。用户可手动收起，summary 行常显「演示视频与打印卡」标题与一句说明。
3. **移动端逻辑 px 口径**：m15 稿为 780×2146 @2x，全部几何按 /2 落地（题 26px、提示 14px、卡图 76px、照片圆角 22px 等）；桌面按 d21 原值（题 40px、照片 760px、卡 1240px 五列）。断点沿用 C4 的 1280px（AM8 口径）。
4. **颜色小偏差**：页面底/卡底沿用 C4 同族口径 `--color-page` / `--color-card`（参考稿 toolbox 屏底 #f4f2ed、卡底 #fbfaf8 与 token 值差半档）；大标题用 `--color-forest-deep`（#1f4630，d04 采样）近似 d21.title #1f4030。草稿胶囊三色用 C5 预留 token，逐值一致。
5. **热区是屏幕 comp 的近似几何**：热区百分比逐值取自参考站源码 HOTSPOTS 表（不是我从截图量的），因此与参考站自身渲染完全一致；e2e 钉住 5 个 href 与可见性，几何精度由源码保证。
