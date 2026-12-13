# F23 语音与界面语言 · 核对关单

- **所属里程碑**:Milestone 1 对齐 · 收尾核对批
- **对应功能**:F23(语音与界面语言)
- **完成日期**:2026-12-13
- **性质**:**核对关单,零代码变更**——界面三语与语音语言链路在既有波次已交付,本批核对映射并登记证据;粤语/英语的语音识别/合成按合同明文后置。

## 六栏记录

| 栏 | 内容 |
| --- | --- |
| 一句话效果 | 界面三语齐备:家长端与后台支持简体中文/繁体中文/英文(zh-HK/zh-MO/zh-Hant 自动归到繁体),三语 × 四页有截图矩阵用例锁定(无裸键、无 emoji、无横向溢出);会话语音可选普通话/粤语/English,通话前可换、通话中锁定并随会话请求下发,大脑回答、降级话术、紧急话术均按语言出对应版本;语音合成带语言 boost。 |
| 改前 | 总表 F23 标「未开始」。 |
| 改后 | 能力映射:**界面三语**=`src/i18n/index.ts` `SUPPORTED_LOCALES=['zh-CN','zh-TW','en-US']`(17-18 行繁体系 locale 归一);E2E `chaos_and_i18n.spec.ts` m5 矩阵——三语 × 首页/同意/通话前/紧急四页,断言无横向溢出、无裸 i18n 键、无 emoji;本批(WP6.2d)新加的 AI 徽章与全部新增文案也保持三语。**会话语言**=文字页 `chat-lang-switcher`、语音页语言选择(普通话/粤语/English,`07-voice-page.spec.ts`「language selector switches freely before the call」+「live call locks the selector and the session request carries livekit + language」)、数字人页 `call-lang-chip`;三层链路:选择器→Session.Language(`handlers.go` 会话 pin,空即 zh-CN)→大脑 `X-Minna-Language` 指令注入+文字通道自动检测覆盖→TTS `language_boost_for`(`voice-agent/minimax_tts.py:63`);话术语言版本=`EMERGENCIES`/`FALLBACKS`/`DEGRADES_BY_CHANNEL` 四语字典(zh-CN/yue/en/zh-Hant,F26 已核对)。 |
| 怎么验证的 | 三语截图矩阵与语言选择用例全部在刚推送的全量浏览器 E2E **87 passed / 4 skipped / 0 failed**(2026-12-13 实测)内;话术四语与语言链路测试在 minna-core 全量 **831 passed**(test_brain_lang_and_degrade 等)内。零新增测试,零代码改动。 |
| 提交号 | docs:`待回填`(本记录与总表一起提交) |
| 没做的已知问题 | ①粤语/英语的 **ASR 语种与 TTS 音色**按合同明文后置(01 文档 546 行「开发期默认普通话;粤语/英语的 ASR 语种、TTS 音色、话术模板后置(配置化设计已在 02 预留)」),当前粤语/英语只在文字通道与大脑回答侧完整;②繁体注意点:MiniMax 音色契约无 zh-Hant 语音,语音/总结通道不做语言自动检测、保持请求 pin(AC-T9,代码注释已注明);③后台管理界面目前以简体为主,三语覆盖重点是家长端(合同口径 TC-I18N-01 面向家长会话)。 |

## 测试入口

- 三语矩阵:`cd cv-engine/frontend && npx playwright test e2e/chaos_and_i18n.spec.ts -g "i18n"`(需 E2E 栈)
- 语言链路:`cd minna-core && MINNA_DATABASE_URL='...' PYTHONPATH=. ../cv-engine/.venv/bin/pytest tests/domains/test_brain_lang_and_degrade.py -q`
