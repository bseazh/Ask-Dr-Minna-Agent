# Task B1 · home 首页 1:1（d01–d05 / m01–m02）

改版对象：`/parent`（家长首页），对照客户批准参考包 07_WEBSITE 的
d01–d05（桌面 1440）与 m01–m02（移动 390）。原始审计基线截图在
`evidence/before-baseline/`（ours_desktop/ours_mobile，diff-report §5.1 的取证来源）；
本目录的 before-* 取自 A3 收尾时全站截图（与基线同状态：A2 壳已落、home 未动）。

## 一、改前的问题（为什么要改）

1. **桌面 hero 镜像错位**：参考是「左边文案+分钟卡，右边满幅 Dr Minna 照片」；
   我们是照片在左、白卡在右，正好左右颠倒（diff-report §5.1 第一条）。
2. **桌面版式整体缺失**：页面只有一条 480px 窄柱（900px 断点起才变两栏），
   「育儿视频库 / 给疲惫的你 / 实用工具箱」都是手机样式的堆叠，桌面没有参考稿的
   分区底色（米绿/米色）、大标题与 4×2 大瓦片版式。
3. **实用工具箱是 8 行长列表**：参考稿是固定 3 张照片 teaser 卡
   （视觉时间表/行为记录表/孩子发展检查清单），我们按目录数据渲染成一行一条的长列表，
   桌面上非常空，且入口与参考的三条链路不一致。
4. **快捷提问条是自造功能**：参考站没有这个输入条（D3 拍板移除；文字入口保留在
   导航与聊天页）。
5. **分类图标与客户 8 色图标不符**：我们自绘 SVG 心/脑/拼图等，颜色形状都和客户
   交付的 8 色图标 PNG 不一致；「青春期」还用错了图标。
6. **移动端偏离**：分钟数字偏小、卡片间距/圆角/字号与 m01/m02 不一致；
   移动端也有自造的快捷提问条。
7. **断点错配**：home 自身 900px 就切桌面两栏，而顶栏 1279px 以下已经是汉堡移动头，
   900–1279 的窗口会出现「汉堡头 + 桌面身」的错配（AM8）。
8. （A2 已处理，B1 复核）双 footer：页面自带旧页脚与全站 SiteFooter 重复——
   现在页面不再有页脚，由 App.vue 挂一处（e2e 钉死 site-footer 只能有一个）。

## 二、改了什么

- **d01/m01 hero**：桌面=左衬线大标题「Ask Dr Minna」+ 分钟卡（本月面对面聊天还剩 /
  衬线大数字 20 / 分钟 / 说明 / 主按钮「和 Dr Minna 聊聊」→ /parent/call-prep /
  下划线「我的计划 →」→ /parent/plan），右=满幅 `d01-portrait.jpg`（radial mask 弧缘融入底色）；
  移动=m01 的照片卡在上、分钟卡在下（33px 大数字居中）。分钟数接真实
  `GET /catalog/home` 的 remaining_seconds（原逻辑保留）；0 分钟时按钮仍降级去
  /parent/voice（功能不砍）。
- **d02/m01 育儿视频库**：固定八格（参考顺序与逐字文案，含「电子产品与/游戏」的
  参考换行位），图标用参考 `icon-heart/brain/puzzle/book/monitor/parents/cap/group.png`
  八色 PNG；每格深链 `/parent/library?category=<真实分类 code>`（LibraryPage 读的
  就是 `?category=`），八格与后端八分类一一对应，没有落空的链接。
- **d03/m02 给疲惫的你**：桌面=整幅米色带（radius 20）+ 右侧 `d03-photo.jpg` 渐隐照片 +
  真实音频目录前 2 条行卡（播放圆钮/标题/时长）+「听一听」→ /parent/audio；
  移动=米色窄带（`m02-headphones.jpg` 右侧渐隐）+ 行卡在下 + 胶囊「听一听」。
  行卡标题沿用现有 itemTitle 取词逻辑（title_zh/title_en 原样，没有新造清洗——
  「W8 放松音频 143215」这类测试数据裸名按数据现状保留），行卡保留 `?item=` 深链。
- **d04/m02 实用工具箱**：固定 3 张 teaser 卡：视觉时间表（photo-tool-schedule）→
  `/parent/manual-schedule`（新建「建设中」占位页，C4 建真页）、行为记录表
  （photo-tool-behaviour）→ /parent/toolbox、孩子发展检查清单（photo-tool-checklist）→
  `/parent/checklist`（新建「建设中」占位页，C3 建真页；A2 实际没有留下这个占位，
  本次一并补上）。两条占位路由都进了登录守卫与 ROUTE_TITLES。
- **D3**：快捷提问条（输入框+问问按钮+提示文案）整体移除。
- **断点**：home 版式断点从 900px 上移到 1280px，与顶栏汉堡断点同源——
  <1280 一律移动版式，不再有汉堡头+桌面身错配。
- **颜色全部走 token**：新增 14 个参考采样 token（分区底/米色带/深绿标题/三档鼠尾草/
  瓦片标题灰等），页面零十六进制字面量（CI 快闸 hex 计数 1205→1200，只减不增）。
- **i18n**：新增 parent.home.cat*（8 条分类名）+ parent.home.tool*（3 条工具名），
  简/繁/EN 同步（EN 按现有翻译惯例）；i18nKeys 钉数 1074→1085。
  旧 quickAsk* 三条 key 暂留未删（不再被页面引用，避免无关 diff）。

## 三、对照图清单

| 文件 | 内容 |
| --- | --- |
| `before-desktop-home.png` | 改前桌面 /parent（A3 收尾全站截图，即改前真实状态） |
| `before-mobile-home.png` | 改前移动 /parent（同上） |
| `after-desktop-home.png` | 改后桌面 /parent 1440 全页（hero 右照片、八格大瓦片、疲惫带、三卡工具箱、单页脚） |
| `after-mobile-home.png` | 改后移动 /parent 390 全页（照片卡+分钟卡+四列小卡+窄带+行卡+三横条） |

参考对照（客户稿）：07_WEBSITE replica 的 `ref-home-desktop/mobile`（audit shots/ 与
`evidence/before-baseline/` 同目录体系），逐屏几何来源 d01–d05 / m01–m02。

## 四、给 Leader 的一句话

家长首页现在和客户批准的参考稿逐屏对齐：桌面五段（hero/视频库/疲惫的你/工具箱/页脚）、
移动两屏（m01 上半 + m02 下半），删掉了参考没有的快捷提问条，工具箱变成参考的三张卡，
八个分类格全部点得进真实视频库分类；单测 112 绿、家长端 16 路由 390 溢出闸全绿、
CI 快闸全绿。
