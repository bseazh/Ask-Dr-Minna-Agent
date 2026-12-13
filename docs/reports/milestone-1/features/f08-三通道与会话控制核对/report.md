# F08 转语音、文字输入、会话控制 · 核对关单

- **所属里程碑**:Milestone 1 对齐 · 收尾核对批
- **对应功能**:F08(转语音、文字输入、会话控制)
- **完成日期**:2026-12-13
- **性质**:**核对关单,零代码变更**——三个会话通道与全部会话控制在 Wave 9-16 已交付,本批核对映射并登记证据。

## 六栏记录

| 栏 | 内容 |
| --- | --- |
| 一句话效果 | 家长有三个会话通道:文字问答(流式回答、引用 pill)、网页实时语音(免费、不扣分钟)、数字人通话(视频+字幕+打字兜底);通话中可打断、静音、开关字幕、切换打字、结束通话,通话前语言可自由切换、开始后锁定,余额耗尽自动降级到音频通道——全部有浏览器端到端用例锁定。 |
| 改前 | 总表 F08 标「未开始」,给人这三个通道还没做的印象。 |
| 改后 | 通道与控制映射:**文字输入**=`TextChatPage.vue`(`06-text-chat.spec.ts` 流式回答+皮肤用例);**网页语音**=`VoiceSessionPage.vue`(`07-voice-page.spec.ts` 免费 Realtime 徽章+ASR 日志开关;`wave10-full-modules.spec.ts` 光环头像+两态按钮);**数字人通话**=`ParentAvatarCallPage.vue`(`08-avatar-entry.spec.ts` 入口;`wave10-full-modules.spec.ts` 舞台+状态 pill+控制条+对话卡;`wave16-citations-captions.spec.ts` 字幕默认关、打开显对话记录)。**会话控制**=控制条 `avatar-call-controls`(麦克风/打断/工具箱/静音)、`avatar-call-end` 结束通话、`avatar-call-captions` 字幕、`avatar-call-chat-toggle` 打字兜底、`avatar-call-minutes` 分钟徽章;**语言控制**=`wave10-full-modules.spec.ts`「通话前语言自由切换」+「live call locks the selector and the session request carries livekit + language」(通话中锁定、会话请求带语言);**额度降级**=「L3 entry degrades to audio when the balance is drained」(余额耗尽降级音频);**设备与网络**=`wave16-prep-checks.spec.ts`(假麦克风过闸出开始按钮/断网修复卡+恢复/真拒麦克风给权限指引)。 |
| 怎么验证的 | 上述用例全部包含在刚推送的全量浏览器 E2E **87 passed / 4 skipped / 0 failed**(2026-12-13 实测)内;跨服务语言约定(选择器→Session.Language→LLM 指令注入+TTS pinned)有 brain/引擎两侧既有测试;minna-core 全量 831 passed。零新增测试,零代码改动。 |
| 提交号 | docs:`待回填`(本记录与总表一起提交) |
| 没做的已知问题 | ①「打断」的端到端真实音频打断(说话盖过 TTS)依赖真实麦克风与厂商通道,E2E 断言的是控制条与状态机,真实打断在真机冒烟(`baidu_xiling_smoke`)覆盖;②网页语音的 ASR 断句、TTS 音色在 voice-agent 有独立 pytest(`cv-engine/voice-agent/`),不在本表展开;③视频通话的画面质量/时延是体验指标,无自动化断言。 |

## 测试入口

- `cd cv-engine/frontend && npx playwright test e2e/06-text-chat.spec.ts e2e/07-voice-page.spec.ts e2e/08-avatar-entry.spec.ts e2e/wave10-full-modules.spec.ts e2e/wave16-citations-captions.spec.ts e2e/wave16-prep-checks.spec.ts`(需 E2E 栈)
