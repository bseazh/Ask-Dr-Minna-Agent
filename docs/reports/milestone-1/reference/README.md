# 参考图：客户的目标稿、我们改前的样子、素材

这三样原来都放在仓库外面，2026-12-13 拷了一份进来，为的是在别的机器上也能照着改、做改前改后的对比。原文件没有动。

| 目录 | 是什么 | 来源 | 说明 |
|---|---|---|---|
| `customer-web/` | 客户网页复刻版的手机版截图，22 张。界面的目标样子 | `000-Assets/User_requirements/07_WEBSITE/`（2026-11-07 版） | 登录页看 `mobile-signin.png`，首页看 `mobile-home.png`，同意页看 `mobile-consent.png`。其余按文件名找；拿不准的，打开客户原型对照：`frontend-prototype/prototype/Ask-Dr-Minna-final-requirements-prototype-v1.13.html` |
| `ours-before/` | 我们现在的样子，手机版，14 张 | 2026-12-13 在 `main@d9aba61` 上截的 | 五个重点页对应 `mobile-login.png`、`mobile-consent.png`、`mobile-home.png`、`mobile-call-prep.png`，通话页按实际页面确认 |
| `replica-assets/` | 客户网页里的照片、底图和图标 | 同上，`replica/assets/` | `d01-portrait-v1.jpg` 是周博士的照片；`d13-bg-v1.jpg` 是底图；`d14-video-v1.jpg` 是视频封面图；`icon-*.png`、`logo-leaf.png`、`decor-leaves.png` 是缩到 256 像素的图标和装饰 |

每个功能自己的改前改后对比图不放这里，放在 `docs/reports/milestone-1/features/<编号>-<功能名>/` 下面的 `before/` 和 `after/`。
