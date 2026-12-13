# WP4.0 底部导航与顶栏精简 · 记录

## 一句话效果

手机宽度（<900px）的家长端导航原来藏在右上角汉堡按钮的折叠面板里，现在换成了固定在屏幕底部的四格标签栏（首页、语音、文字、我的计划，plan 已定），拇指可达、当前页高亮；文字聊天、语音会话、数字人通话三个沉浸式页面不挂底栏（它们自己的输入/控制就在底部，不能被挡）；桌面端顶栏四项导航保持不变。

## 改前

> 改前基线见 `docs/reports/milestone-1/reference/ours-before/mobile-home.png`（main@d9aba61 实拍），本目录 `before/` 有拷贝。

1. **手机导航藏在汉堡里**：<900px 顶栏四项链接隐藏，右上角汉堡按钮（`ph-burger`）展开折叠面板（`ph-mobile-nav`）才能跳转——两次点击且不可见。
2. **无底部导航**：全仓搜 bottom-nav/tabbar 零命中。
3. **顶栏过载**：品牌 + 汉堡 + 分钟徽章 + 三语胶囊 + 账号胶囊挤在一行（375 宽度）。

## 改后

- 新组件 `ParentBottomNav.vue`：固定底部四格（首页 `/parent`、语音 `/parent/voice`、文字 `/parent/chat`、我的计划 `/parent/plan`），内联 SVG 图标继承 tokens 变量，`<900px` 显示，`env(safe-area-inset-bottom)` 适配全面屏，当前页 `aria-current="page"` + 高亮；`data-testid="parent-bottom-nav"`。
- `ParentHeader.vue` 加 `immersive` prop：文字聊天/语音会话/数字人通话三页传 `<ParentHeader immersive />`，不渲染底栏（输入框在页面底部，底栏会盖住）；顶栏的汉堡按钮与折叠面板整体删除（E2E 零引用，样式一并清掉），桌面 ≥900px 顶栏四项导航原样保留（`--parent-header-h` 的 ResizeObserver 逻辑不动，chat/voice 页仍靠它撑高度）。
- `style.css` 末尾全局规则：`<900px` 时滚动型家长页（`main.parent-page`）预留底栏高度的 padding-bottom，列表末项不被盖住；特异性高于各页 scoped 样式。
- i18n 三语（zh-CN/en-US/zh-TW）新增 `parent.bottomNav` 段（ariaLabel/home/voice/chat/plan）。

## 怎么验证的

| 验证 | 结果 |
|---|---|
| E2E 全量 | 74 passed / 4 skipped / 0 failed（与 WP3 后基线持平；wave10 mobile 375 用例新增断言：底栏可见、4 格、当前页「首页」高亮） |
| 变异检查 | 临时把底栏挂载改成 `v-if="false"` → wave10 mobile 用例变红（底栏可见断言失败）；还原后单跑复绿 |
| 沉浸页负面对照 | wave15 五页循环（home/voice/chat/avatar/library）全过——chat/voice/avatar 无底栏、无横向溢出，输入行仍贴底 |
| 类型检查 | `vue-tsc --noEmit` 0 错误 |
| 改前改后截图 | `before/mobile-home-375.png`（汉堡时代）vs `after/mobile-home-375-with-bottom-nav.png`（底栏时代，375×812 实拍全页） |

## 提交号

- `84e97d6`：全部改动主体提交（组件、Header 精简、全局留白、三语键、E2E 断言、截图与记录）。

## 没做的、已知问题

- **底栏入口不含视频库/工具箱**：按 plan「底部导航四项已定（首页、语音、文字、我的计划）」，视频库和工具箱从首页进（顶栏桌面导航仍有入口）。
- **「语音」标签指向免费语音页**（`/parent/voice`）；数字人视频通话仍从首页「和 Dr Minna 聊聊」按钮进（`/parent/call-prep`）。
- **minna-core/引擎测试未重跑**：本功能只动前端组件与样式，后端零改动；E2E 全量已覆盖前后端联动。
