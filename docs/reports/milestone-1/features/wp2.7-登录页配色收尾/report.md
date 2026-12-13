# WP2.7 登录页配色 tokens 收尾 · 记录

## 一句话效果

家长登录/注册页残留的 38 处十六进制散色全部换成 `tokens.css` 设计变量，页面底色、卡片、按钮、边框与全站九色暖绿完全一致（WP1 定的「换色只改一处」覆盖到最后一页）。

## 改前

> 本目录 `before/login-375-before-tokens.png`（375 视口实拍）。

登录页（WP2.9 重做时）的 `<style>` 里还写着 16 种硬编码 hex：页面底 `#f7f6ee`（偏冷的米白）、tab 激活底 `#2d6a4f`、错误字 `#a8433f`、提醒字 `#a8743f` 等——和 WP1 之后全站的 `--color-page`（暖米 `#f5ede0`）有肉眼可见的色差，改色要动这一个文件。

## 改后

- `LoginPage.vue` 仅 `<style scoped>` 内替换：38 处 hex → `var(--color-*)`，替换后样式块十六进制字面量为零（脚本核对）；模板与逻辑零改动。
- 映射示例：`#f7f6ee`→`--color-page`、`#3d5d49`/`#2d6a4f`→`--color-primary`、`#a8433f`→`--color-urgent`、`#a8743f`→`--color-warn`、`#fffdf5`→`--color-card`。
- 半透明蒙层与阴影本来就是 `rgba()` 不在 WP1 扫描口径内，未动。

## 怎么验证的

| 验证 | 结果 |
|---|---|
| 类型检查 | `vue-tsc --noEmit` 0 错误 |
| E2E | 登录/注册全部既有用例零改动通过（纯样式，类名与结构不变） |
| 改前改后截图 | 375 视口一对：页面底色由冷米白变为全站暖米色，其余布局无变化 |

## 提交号

- 见 git log `feat(m1-wp2.7)`（提交后回填于此）。

## 没做的、已知问题

- plan 里「其余页面批次在 WP4 后扫尾」的 toolbox/voice/emergency/queue 与 TextChatPage 局部色值仍未扫（WP4 收尾批次的活，不在本条）。
