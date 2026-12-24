# Task A1 · 参考资产 + 全站色板重定版 + 字体本地化（地基）

## 改前的问题（为什么要改）
1. **字体加载走 Google CDN**（`Noto Serif SC / Inter / Azeret Mono` 经 fonts.googleapis.com）：国内加载慢甚至超时，页面标题会在弱网下长时间显示系统默认黑体；客户参考设计用的是系统自带字体（衬线标题 + 苹方正文），根本不需要 CDN。
2. **两套配色并存**：`styles/tokens.css` 定义了一套色板，但 11 个页面文件完全不用它、各自硬编码另一套奶油绿（合计 1205 处十六进制色值，仅 VoiceSessionPage 一个文件就有 155 处）——同一颗主按钮在不同页深浅不一，改一个颜色要改十一个地方。
3. **色板数值本身偏离客户稿**：页面底色 `#f5ede0`、主绿 `#2b5c2e`，与客户批准稿采样（底 `#f7f3ec`、主绿 `#4a6650` 鼠尾草绿、页脚深绿 `#4b654f/#586c57`、砖红警示 `#9b4a3c`）对不上，整站观感比客户稿"黄"且"重"。
4. **照片/图标资产缺**：客户稿用到 64 个裁好的资产（Dr Minna 真实照片各页裁剪、耳机照片、木工具箱照片、8 色分类图标等），我们只有 1 张人像，其它页面用自绘 SVG 和通用图书照凑数。

## 改了什么
- 64 个客户参考资产（含 pins.json 尺寸元数据）拷入 `src/assets/ref/`，文件名原样保留，后续所有任务直接取用；
- `tokens.css` 按客户稿逐值重采样，**变量名不变**（避免全局炸），新增页脚双绿与砖红三个变量；
- 删除 Google Fonts 引用（style.css 的 @import；index.html 本就没有 link），全站换系统字体栈：衬线 `Iowan Old Style, Georgia, Songti SC`、正文 `PingFang SC`；
- `scripts/ci.sh` 新增十六进制色值**棘轮闸**：现存 1205 处为基线，只许随任务迁移逐步减少、不许增加（防止两套配色问题回潮）；
- 新增 `tests/unit/tokens.test.ts`（TDD：先红后绿）钉住色值与"无 CDN"两条。

## 对照图
- 改前：`evidence/before-baseline/ours_desktop|ours_mobile/` 全部页面（本任务是全站地基，视觉对照覆盖每个页面）
- 改后：由 Task A3 的截图脚本首次全量抓取后补入本目录（`after-full/`），并在终版 leader-report.html 中以首页/登录页/我的计划三个代表页做前后并排展示
- 与客户目标的对照：`evidence/before-baseline/ref_desktop|ref_mobile/` 同名页面即目标效果
