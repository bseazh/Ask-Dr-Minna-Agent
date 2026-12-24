# Task B2 证据说明：家长登录页 1:1 视觉改版（d06 桌面 / m03 移动，拍板 D2）

改的是 `/login`（家长登录页）。对照目标：客户批准参考包 `07_WEBSITE` 的
`d06-signin`（桌面 1440）与 `m03-signin`（手机 390）两屏；文案逐字取自
`texts/d06-signin.json`、`texts/m03-signin.json`（经 i18n 三语下发）。

## 一、改前的问题（为什么要改）

对应差异报告 §5.2「signin」：

1. **登录方式与客户稿是两套**：客户稿=两枚大按钮「方式 A · 用邮箱登录（实心绿）」+
   「方式 B · 用微信登录（描边）」；我们=「密码登录 / 手机号注册」两个小 tab + 表单，
   家长第一眼看到的页面和客户批的稿完全对不上（差异报告 §5.2 功能分歧，拍板 Q2→D2）。
2. **照片形状不对**：客户稿是「blob 异形照片」（有机圆弧、四角不等值），我们是近乎
   对称的椭圆——同一张照片，观感差一截。
3. **没有「认识 Dr Minna」入口**：客户稿登录卡里有描边胶囊「认识 Dr Minna」（链到
   介绍页）；我们登录页没有任何入口（差异报告 §2/§5.2）。
4. **没有微信登录的摆位与说明**：客户稿底部有两行微信隐私小字（“用微信登录，只是让
   微信帮你确认是你本人……”），我们完全没有这块信息。
5. **版式细节**：桌面客户稿=左照片+右白卡双栏；我们桌面是一条 400px 窄柱居中；
   大衬线「Ask Dr Minna」卡片标题、卡片阴影、圆角、底色渐变等全部缺位。

> 改前图来源说明：`before-*.png` 拷自 `before-baseline/`（任务指定来源）。另注：
> `task-A3/` 里也有 login 两张（A1/A2 全站字体/配色地基改版之后的同一页面，
> 页面代码在 B2 动刀前未被改过），两版只差全局字体色，不影响「改前问题」的结论。

## 二、改了什么

1. **版式 1:1（D2）**：
   - 手机（390，对照 m03）：左上衬线字标 → blob 异形照片（`m03-portrait.jpg` 横裁，
     border-radius 四角不等值仿 m03 blob）→ 白卡（大衬线「Ask Dr Minna」+ 说明 +
     描边胶囊「认识 Dr Minna」）→ 实心「方式 A · 用邮箱登录」→ 描边「方式 B · 用微信
     登录」→ 微信隐私小字两行（逐字）。
   - 桌面（≥1280，对照 d06）：背景径向渐变米色，左 blob 竖版照片（`d06-portrait.jpg`，
     d06 屏同款裁剪）+ 右白卡双栏；字号/圆角/描边按 d06 采样（大标题 61px 衬线等）。
2. **D2 摆位说明（客户功能分歧的落地方式）**：
   - **方式 B（微信）是占位**：按钮按客户稿原样摆出，点击只弹「微信登录即将上线」
     提示条（2.4 秒自动消失），不发任何请求——等微信登录接入后换真实现。
   - **方式 A（邮箱）打开我们现有的表单**：点「方式 A · 用邮箱登录」展开/收起表单
     面板（`aria-expanded`）；账号输入 label 按 D2 写「手机号 / 邮箱」，校验仍按现有
     手机号规则。客户稿的“邮箱登录”我们后端暂无对应能力（WP2 拍板的安全方案是
     手机号+密码+邀请码），所以 A 只是入口样式 1:1，里面还是现有能力。
   - **原有两个 tab 保留在展开区里**：面板顶部有「密码登录 / 手机号注册」两个子 tab
     （等价切换，D2 允许“子 tab 或等价切换”）；注册功能、邀请码、免责声明弹层、
     三语、忘记密码提示等全部原样保留。
   - **注册入口挪位**：说明行下方加「没有账号？联系学校获取邀请码」（链到展开区的
     注册子 tab），替换原来表单里的“还没有账号？点此用手机号 10 秒注册”。
3. **颜色全部走 token**：tokens.css 新增 B2 组 15 个采样值（背景渐变两端、卡片、
   标题绿桌/移、方式 A 实心绿桌/移、描边绿、方式 B 底桌/移、说明/小字灰、两张卡片
   阴影），页面组件零十六进制字面量（CI ratchet 1200 ≤ 1205）。
4. **i18n 三语同步**：`parent.login.*` 新增 methodA/methodB/wechatComing/wechatNote/
   accountLabel/registerAsk 六个 key（按钮与微信小字 zh=参考稿逐字），删 phoneLabel
   （被「手机号 / 邮箱」取代）；i18nKeys 钉数 1136→1141，三语键集合同构。
5. **测试更新**：`wave8b-auth-and-presets`、`20-register-login-journey`、`wave7`（登录
   用例）、`capture_gallery`（登录页标题断言）四处 e2e 按新交互更新（先点方式 A/
   注册行再填表单）；新增单测 `tests/unit/loginPage.test.ts`（7 例：逐字文案、token
   纪律、D2 结构）。

## 三、对照图清单

| 文件 | 说明 |
| --- | --- |
| `before-desktop-login.png` | 改前桌面 1440（拷自 before-baseline，登录页 B2 前未动刀） |
| `before-mobile-login.png` | 改前手机 390（同上） |
| `ref-desktop-signin.png` | 客户参考 d06-signin（对照目标，拷自 before-baseline/ref_desktop） |
| `ref-mobile-signin.png` | 客户参考 m03-signin（对照目标） |
| `after-desktop-login.png` | 改后桌面 1440×900，未登录态（B2 收官 Playwright 实截） |
| `after-mobile-login.png` | 改后手机 390×844，未登录态（同上） |

验证：npm test 147/147 绿；`wave8b-auth-and-presets` 6/6、`11-mobile-overflow` 17/17
（login scrollWidth=390）、`20-register-login-journey` 2/2、`wave7` 登录用例 1/1 绿；
`bash scripts/ci.sh` ALL GREEN。`capture_gallery` 因已知存量问题（avatar 队列争用 +
global-setup 的 psql role 报错）在本机不绿，其登录页断言（本次改动处）已通过。
