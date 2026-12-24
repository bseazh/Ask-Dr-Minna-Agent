# Task B11 — 视频库 + 视频播放（d11 / d12 / m08）改版笔记

## 一、改前的问题（为什么要改）

对照 diff-report 表格 §8（category 育儿视频库 d11）与 §9（video 视频页 d12/m08），
改前截图见本目录 `before-desktop-library.png` / `before-mobile-library.png`（A3 基线）：

1. **目录不是参考的「大卡」**：参考 d11 = 封面照片大卡（照片 + 时长 badge + 卡下标题，
   桌面两列）；我们是「顶部剧场播放器 + 单列课程卡」，卡片封面大多是渐变占位
   （无照片质感），时长挤在标题右边一行小字。diff-report §8：「目标是『大卡+时长
   badge』，我们是 theater+课程卡」。
2. **没有播放页版式**：参考点开视频是 d12/m08 的播放页（页题 + 播放器 + Dr Minna
   头像「提示卡」+「和 Dr Minna 聊聊」主按钮 +「下一支视频」+ 分钟小字）；我们把
   播放器和课程卡堆在一页，没有提示卡、没有下一支视频、没有分钟小字。diff-report
   §9：「需拆播放页版式（prompt 卡+聊聊 CTA+下一支）」。
3. **配色/字体还是旧深绿系**：改前整页是 A3 时代的老绿（#1b4332 系）+ 衬线标题 +
   Azeret Mono 数字，参考站是奶油底 + 鼠尾草绿 + 无衬线（约 52 处硬编码色，随改版
   全部迁入 tokens.css）。
4. **页头多余**：参考的页题就是分类名（情绪与行为）+ 返回箭头 + 心形图标；我们多了
   「ASK DR MINNA / 视频库 / 副标题」三层旧页头。

## 二、改了什么

- **页题行（d11/m08 逐层几何）**：返回 chevron（→ /parent）+ 心形图标（icon-heart.png）
  + 当前分类名大标题（桌面 59px，移动 18px）。
- **分类胶囊 rail 保留**（我们的功能件，B1 首页八格深链 `?category=` 依赖），放在页题
  行下，配色迁 token（选中 = 参考主绿）。
- **目录大卡（d11）**：桌面两列大卡（圆角 24、暖褐柔阴影 + 1px 白描边）、照片
  内嵌 9px 圆角 18、**照片内右下时长 badge**（78×42、字 26px、深绿底 #55664f——任务
  文里写「right-top」，按参考稿 d11.badge-* 坐标实为照片内右下，以参考稿为准）、卡下
  标题 33px。移动单列同构（比例缩放）。桌面容器 = max-width 1440 + border-box 48px
  内边距 → 内容 1344，卡宽 (1344−35)/2 = **654.5px**（d11 卡 654，差 0.5px；fix round 1
  修正——首版误用 1344 容器，卡宽只有 606.5px）。
- **播放态（d12/m08，同页展开）**：点卡片即播——
  - 页题：桌面在播放器上方居中（50px），移动在播放器下方（22px）；flex order 双版式。
  - 真播放器保留（`<video controls>` 不裁内容；桌面圆角 28 + 参考阴影）。
  - **提示卡**：桌面=整卡 d12（人像圆 175px + 提示文 + 双钮同卡，底 #f9f6f0）；
    移动=m08 卡只含人像（88px）+提示文，双钮/小字落卡外全宽。提示内容优先取该视频
    配套提示（现有 summary 数据），没有就用 texts/d12.prompt 逐字通用提示（新 i18n
    key `promptGeneric`，三语同步）。
  - **主按钮「和 Dr Minna 聊聊」** → `/parent/call-prep`（0 分钟回退 `/parent/voice`，
    与 HomePage 同规约）；参考聊天气泡图标一并代码化。
  - **「下一支视频」**：桌面 = d12 描边胶囊钮（标签=下一支标题）；移动 = m08 描边钮 +
    行卡（缩略图 + 播放圆 + 标题 + 时长 + 右箭头，几何 256×157@2x）。
  - **分钟小字**：「本月面对面聊天还剩 {n} 分钟」= texts/d12.caption 逐字（数字取真实
    remaining_seconds，新 key `minutesLeft`）。
- **保留件**：分类过滤（?category=）、文章条（WP3b）、播放结束 Dr Minna 邀请卡
  （wave7 逐字钉死的 .guide-card/.guide-copy/三个按钮）、加载/错误态、「看完有困惑？
  立即问 Dr Minna」提问入口（.ask-button，改为提示卡内的下划线文字钮）。
- **tokens.css 新增 B11 采样块**（d11/d12/m08 逐屏：页面底、大卡底/badge/页题、提示卡、
  聊聊钮、描边、小字灰、进度条、三组阴影），页面零十六进制字面量（快闸 1205 → 1095，
  只减不增）。
- **i18n 追加（append-only，B11 2026-12-24）**：+4 key ×3 语（promptGeneric /
  minutesLeft / backAria / nextVideoAria），叶键 pin 1157 → 1161。

### 无封面条目的封面映射表（约定：本地拿不到首帧，用参考照片兜底）

| 条件 | 封面 |
|---|---|
| `cover_url` 存在 | 真封面（toMediaUrl 加 /business-api 前缀）——种子微课全走这条 |
| `cover_url` 空，id 字符码和 % 3 == 0 | `photo-video-tantrum.jpg`（安抚拥抱） |
| `cover_url` 空，id 字符码和 % 3 == 1 | `photo-video-sofa.jpg`（沙发陪看） |
| `cover_url` 空，id 字符码和 % 3 == 2 | `photo-video-reading.jpg`（亲子共读） |

不发明新映射逻辑：仅「有真封面用真封面，没有就按 id 稳定轮换三张参考照片」。

### 有意偏差（记录在案）

1. **时长 badge 位置**：任务文写「right-top」，参考稿 d11.badge-1/2 坐标（照片内右下，
   距边 14/15px）与截图一致 → 按参考稿做右下。
2. **播放器比例**：参考 d12 画布 1244×440（2.83:1 海报裁切）；真视频按内容保 16:9
   （裁内容会切掉字幕/人脸），宽度仍对齐参考 1244px。
3. **桌面目录 + 分类 rail**：参考 d11 无 rail（参考的换类入口在首页八格）；rail 是我们
   的保留功能件（B1 深链），放页题行下，属计划内的 modern 融合。
4. **桌面目录页底**：d11 渐变 #f9f6ef→#f8f4ec、d12 渐变 #faf7f3→#f7f3ec，肉眼不可分
   （每端差 1 档），取 d11 渐变铺全页。
5. **页题行双采样**：桌面 heading 用 d11 采样（#3f5a45 59px），移动 topic 用 m08 采样
   （#4a6650 18px）——同一 token `--color-cat-heading` 取 d11 值，m08 差一档肉眼不可分，
   保持现状（review M2，挂账不修）。
6. **移动端心形**：m08 参考稿是内联 SVG 细线心，我们两版式统一用 icon-heart.png 资产
   （与 B1 首页瓦片同源）；视觉小差，保持现状（review M7，挂账不修）。

### 桌面几何复测（fix round 1，1440 视口，border-box 盒模型直算）

| 项 | 改版后 | 参考稿 | 差 |
|---|---|---|---|
| 内容宽 | 1344 | d11 卡区 48..1392 = 1344 | 0 |
| 大卡宽 | 654.5 | 654 | 0.5 |
| 返回钮 x | 50 | 52 | 2 |
| 心形 x | 132 | 136 | 4 |
| 页题 x | 274 | 280 | 6 |
| 播放器 x | 98 | 99 | 1 |
| 提示卡 x | 99 | 100 | 1 |

### 影子卡核对（A1 挂起项 A1M2，本轮关闭）

现值 `--shadow-card: 0 8px 24px rgba(120,100,70,.1)`（暖褐 retint 后）对照参考：
d11 大卡 = `0 4px 18px rgba(120,100,60,.10)` + 1px 白描边；m08 卡 =
`0 3px 14px rgba(120,100,70,.10)`。**retint 值与参考同族（暖褐 120,100,70；m08 色相
完全一致，d11 仅蓝通道 60/70 一档之差，肉眼不可分）→ retint 正确，--shadow-card 不改**；
d11 的双影精确采样为新 token `--shadow-cat-card` 供大卡使用。A1 时代的绿影
rgba(43,92,46,.08) 与参考不符（不复用）。

## 三、对照图文件名清单

- 改前（A3 基线拷贝）：`before-desktop-library.png`、`before-mobile-library.png`
- 目标（客户参考截图拷贝）：`target-desktop-library.png`（=ref_desktop/category.png，
  d11 目录）、`target-desktop-video.png`（=ref_desktop/video.png，d12 播放页）、
  `target-mobile-video.png`（=ref_mobile/video.png，m08 播放页）
- 改后：**本轮工作树禁用 Playwright（控制器合并后统一跑 e2e + 截图）**，after-* 截图
  按约定延后，由控制器在合并后补拍 `/parent/library` 桌面 1440 + 移动 390 双份。
