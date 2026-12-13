# WP6.2d AI 标识展示(F22 后半:FR-RT-08 + NFR-C-02)

- **所属里程碑**:Milestone 1 对齐 · WP6.2 第四批
- **对应功能**:F22(AI 标识与敏感输入处理)的「AI 标识展示」一半;前半(入库遮蔽)见 [wp6.2a](../wp6.2a-入库遮蔽与值守手册/report.md)
- **完成日期**:2026-12-13

## 六栏记录

| 栏 | 内容 |
| --- | --- |
| 一句话效果 | 三个会话页(文字问答/网页语音/数字人通话)都常驻「AI 数字人」标识徽章,数字人通话页顶栏徽章额外带「不是 Dr Minna 本人」说明,数字人画面右上角再加「AI 生成」角标——家长在任何通道开口之前都能看到自己在和 AI 说话,不是周博士本人。 |
| 改前 | 三个会话页都没有任何常驻 AI 标识:文字问答标题旁空白,语音页只有「网页语音·免费」,数字人通话顶栏只有语言芯片和字幕开关。AI 身份只在欢迎语里口头说过一次(「我是 Dr Minna 的 AI 分身」),画面上无处可查;数字人画面更没有任何「AI 生成」标注。 |
| 改后 | 新组件 `AiIdentityBadge.vue`(胶囊徽章:机器人图标+「AI 数字人」,可选附注;法务确认样式未到,先按平静胶囊默认落地,样式到了只改这一个文件)。三页接入:TextChatPage 标题行右侧(`chat-title-row`,行 210-214)、VoiceSessionPage 标题下(`voice-ai-badge-row`,行 766)、ParentAvatarCallPage 顶栏(带「不是 Dr Minna 本人」附注,行 699)且画面 stage 内加「AI 生成」角标(行 732,深绿半透明底、不挡操作)。文案三语齐全(zh-CN/en-US/zh-TW,`messages.ts` aiBadge 区块行 306/1454/2601)。常驻 E2E `wp6-ai-badge.spec.ts` 3 例锁定:两页断言徽章可见含「AI 数字人」,数字人页合成 launch state 断言顶栏徽章含 label+附注、画面角标含「AI 生成」。 |
| 怎么验证的 | `npm run type-check` 0 错;全量 E2E 87 passed / 4 skipped / 0 failed(基线 84 + 本批新增 3 例);变异检查:从 TextChatPage 摘除 `<AiIdentityBadge />` → wp6-ai-badge 用例红(徽章断言捕获)→ 还原复绿;前后截图 6 张(见下),before/after 同视口(1280×720)、同 E2E 后端(18118)、同合成 launch state 采集。 |
| 提交号 | feat:`2f3dc60`(组件+三页+i18n+常驻 E2E+截图);docs:`待回填`(本文件与总表/plan 一起提交后即为该提交) |
| 没做的已知问题 | ①法务对「AI 生成」角标的具体样式要求(位置/字号/措辞)尚未确认,当前按推荐默认(胶囊+角标)落地,确认后只改 `AiIdentityBadge.vue` 与 `stage-ai-tag` 样式;②FR-RT-08 后半(欢迎语说明是 AI)在改前已由 `spoken_copy.py` 欢迎语满足(「你好,我是 Dr Minna 的 AI 分身。」),本批未改欢迎语;③通话前准备页(CallPrep)未加徽章——该页不是会话界面,合同口径是「会话页常驻」,如法务要求全链路标注再补;④截图前后两 phase 各自注册了随机家长(手机号不同),页面状态等价。 |

## 前后截图

截图均在同一 E2E 后端(18118)、同一视口(1280×720)下采集;数字人页用合成 launch state(iframe about:blank),断言的是页面布局与标注,不是百度曦灵真实渲染:

- `before/text-chat.png` — 改前文字问答页:标题「文字问答」旁无任何标识。
- `after/text-chat.png` — 改后:标题行右侧出现「AI 数字人」胶囊徽章。
- `before/voice.png` — 改前网页语音页:标题下直接是说明文案,无标识。
- `after/voice.png` — 改后:标题下出现「AI 数字人」胶囊徽章。
- `before/avatar-call.png` — 改前数字人通话页:顶栏只有「正在连接/普通话/打开字幕」芯片,画面无角标。
- `after/avatar-call.png` — 改后:顶栏新增「AI 数字人 不是 Dr Minna 本人」徽章,画面右上角新增「AI 生成」角标。

## 测试入口

- 常驻 E2E:`cd cv-engine/frontend && npx playwright test e2e/wp6-ai-badge.spec.ts`(需 18118 E2E 后端与 5199 前端 dev server,见 playwright.config)
- 全量 E2E:`cd cv-engine/frontend && npx playwright test`
- 类型检查:`cd cv-engine/frontend && npm run type-check`
