import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, expect, it } from 'vitest'
import { baseMessages } from '../../src/i18n/messages'

// B2 地基测试（UI 对齐 07_WEBSITE d06「登录」桌面 / m03 移动， ruling D2）：
// ① 文案逐字 —— zh 的 parent.login.methodA/methodB/wechatNote 必须与客户
//    approved strings（07_WEBSITE/src/texts/d06-signin.json、m03-signin.json）
//    完全一致（约束 1）；微信按钮是占位（ruling D2），点击只提示「即将上线」；
// ② 颜色纪律 —— 页面组件零十六进制字面量（约束 2，d06/m03 采样色已入 tokens.css）；
// ③ D2 结构 —— 方式 A 实心钮展开现有手机号/密码表单（子 tab 保留）、
//    方式 B 描边钮 → toast、认识 Dr Minna 胶囊 → /parent/about、
//    注册入口=说明行下「联系学校获取邀请码」、底部微信隐私小字两行。
// 文件文本断言，不进 DOM —— 快且稳；页面级视觉由 e2e 截图对比兜底。
const frontendRoot = resolve(import.meta.dirname, '../..')
const pageSource = readFileSync(`${frontendRoot}/src/pages/parent/LoginPage.vue`, 'utf8')
const tokensCss = readFileSync(`${frontendRoot}/src/styles/tokens.css`, 'utf8')

type MsgNode = Record<string, unknown>

function loginBlock(locale: string): MsgNode {
  const parent = (baseMessages as Record<string, MsgNode>)[locale]!.parent as MsgNode
  return parent.login as MsgNode
}

// 逐字值：methodA/methodB/wechatNote 来自 texts/d06-signin.json + m03-signin.json
// （两屏 zh 值一致）；accountLabel/wechatComing/registerAsk/registerInvite/
// formToggleAria 是 ruling D2 拍板的占位/入口文案（客户稿无对应 string）。
const ZH_LOGIN_NEW = {
  methodA: '方式 A · 用邮箱登录',
  methodB: '方式 B · 用微信登录',
  wechatNote:
    '用微信登录，只是让微信帮你确认是你本人。\n你和 Dr Minna 的 AI 分身聊的内容不会经过微信，学校也看不到。',
  accountLabel: '手机号 / 邮箱',
  wechatComing: '微信登录即将上线',
  registerAsk: '没有账号？',
  registerInvite: '联系学校获取邀请码',
} as const

// B2 fix round 1：说明行补回参考稿显式断行（texts/d06-signin.json d06.lead 逐字，
// m03-signin.json m03.body 同值）；title 只做 /login 浏览器标签题。
const ZH_SUBTITLE_VERBATIM =
  '请先登录。登录后，就可以看视频、听录音、\n用工具，也可以和 Dr Minna 的 AI 分身聊天。'

describe('B2 login 页（d06/m03 逐字文案、token 纪律与 D2 结构）', () => {
  it('zh 文案与参考 approved strings / D2 拍板文案逐字一致', () => {
    const zh = loginBlock('zh-CN')
    for (const [key, value] of Object.entries(ZH_LOGIN_NEW)) {
      expect(zh[key], `parent.login.${key}`).toBe(value)
    }
  })

  it('B2 fix round 1：说明行= d06.lead 逐字（含显式断行）；繁体同步断行，英文自然换行；title 只做标签题', () => {
    expect(loginBlock('zh-CN').subtitle).toBe(ZH_SUBTITLE_VERBATIM)
    expect(loginBlock('zh-TW').subtitle).toContain('聽音檔、\n用工具')
    expect(loginBlock('en-US').subtitle).not.toContain('\n')
    expect(loginBlock('zh-CN').title).toBe('登录')
    expect(loginBlock('en-US').title).toBe('Sign in')
    expect(loginBlock('zh-TW').title).toBe('登入')
  })

  it('B2 fix round 1：桌面方式按钮 26px（d06 采样）；.login-lead 保留 pre-line；aria-controls 收起时不悬空', () => {
    // 桌面按钮字号（d06.btn-a-text/btn-b-text = 26px + letterSpacing 1.5）。
    const desktopBlock = pageSource.slice(pageSource.indexOf('@media (min-width: 1280px)'))
    expect(desktopBlock).toMatch(/\.login-method-a,\s*\n\s*\.login-method-b \{[^}]*font-size: 26px/)
    // 说明行渲染断行（与 wechatNote 同一手法）。
    const leadBlock = pageSource.match(/\.login-lead \{[^}]*\}/)?.[0] ?? ''
    expect(leadBlock).toContain('white-space: pre-line')
    // 面板收起时 aria-controls 指向不存在的 id → 条件挂载。
    expect(pageSource).toContain(":aria-controls=\"formOpen ? 'login-panel' : undefined\"")
  })

  it('新增键三语同构（缺一即白屏/裸 key）', () => {
    const keys = Object.keys(ZH_LOGIN_NEW)
    for (const locale of ['en-US', 'zh-TW']) {
      const block = loginBlock(locale)
      for (const key of keys) {
        expect(block[key], `parent.login.${key} @ ${locale}`).toBeTruthy()
      }
    }
  })

  it('页面组件零十六进制字面量（颜色只走 token，约束 2）', () => {
    const hexLiterals = pageSource.match(/#[0-9a-fA-F]{6}\b/g) ?? []
    expect(hexLiterals, `LoginPage.vue 出现十六进制颜色 ${JSON.stringify(hexLiterals)}`).toEqual([])
  })

  it('d06/m03 采样的登录色板已进 tokens.css（hex 只增在 token 文件一处）', () => {
    for (const token of [
      '--color-login-page: #f2eee8',
      '--color-login-page-hero: #f7f4ee',
      '--color-login-page-mobile: #faf5ec',
      '--color-login-card: #fcfaf8',
      '--color-login-title: #2d4a36',
      '--color-login-title-mobile: #3f5a45',
      '--color-login-lead-mobile: #333b34',
      '--color-login-cap-mobile: #7d8079',
      '--color-login-a: #637e65',
      '--color-login-a-mobile: #506b52',
      '--color-login-line: #5a715f',
      '--color-login-b-bg: #faf9f6',
      '--color-login-b-bg-mobile: #fdfbf8',
    ]) {
      expect(tokensCss).toContain(token)
    }
  })

  it('D2 结构：方式 A 可展开表单（aria-expanded）、方式 B 是占位 toast、认识胶囊链到 /parent/about', () => {
    // 方式 A：实心钮，展开/收起现有表单（可访问名=可见文本，状态走 aria-expanded）。
    expect(pageSource).toMatch(/class="login-method-a"[^>]*:aria-expanded/)
    expect(pageSource).toContain("t('parent.login.methodA')")
    // 方式 B：占位——点击只出「即将上线」提示（role=status），不发任何请求。
    expect(pageSource).toContain("t('parent.login.methodB')")
    expect(pageSource).toContain('data-testid="wechat-toast"')
    expect(pageSource).toContain("t('parent.login.wechatComing')")
    // 认识 Dr Minna：描边胶囊 → 真实 about 页（C2 已合并）。
    expect(pageSource).toContain("to=\"/parent/about\"")
    expect(pageSource).toContain("t('parent.about.title')")
    // 微信隐私小字：两行逐字（pre-line 保留换行）。
    expect(pageSource).toContain("t('parent.login.wechatNote')")
    expect(pageSource).toContain('white-space: pre-line')
  })

  it('D2 结构：展开区保留 密码登录/注册 两个子 tab，账号 label 改「手机号 / 邮箱」', () => {
    // 子 tab 等价切换（原顶层 tabs 功能保留在展开区内）。
    expect(pageSource).toContain('role="tablist"')
    expect(pageSource).toContain("t('parent.login.tabPassword')")
    expect(pageSource).toContain("t('parent.login.tabRegister')")
    // 账号输入 label：ruling D2「手机号 / 邮箱」；手机号校验规则不变（remaining 校验逻辑不动）。
    expect(pageSource).toContain("t('parent.login.accountLabel')")
    expect(pageSource).not.toContain("t('parent.login.phoneLabel')")
  })

  it('账号框是手机号/邮箱双用，不得强迫数字键盘（2026-12-25 用户实测：inputmode=tel 让手机只剩数字、邮箱没法输）', () => {
    // 密码登录表单的账号 input 块（从 v-model 到 label 结束）。
    const block = pageSource.slice(
      pageSource.indexOf('v-model="account"'),
      pageSource.indexOf("t('parent.login.accountHintPlain')"),
    )
    expect(block).not.toMatch(/inputmode="(?:tel|numeric)"/)
    expect(block).toMatch(/type="text"/)
    expect(block).toMatch(/autocapitalize="none"/)
    // 注册页手机号框不受影响：它只收手机号，就该保持数字键盘。
    const regBlock = pageSource.slice(
      pageSource.indexOf('v-model="regPhone"'),
      pageSource.indexOf('v-model="regPassword"'),
    )
    expect(regBlock).toMatch(/inputmode="numeric"/)
  })

  it('D2 结构：注册入口在说明行下（联系学校获取邀请码），blob 照片用 d06/m03 双裁剪', () => {
    expect(pageSource).toContain("t('parent.login.registerAsk')")
    expect(pageSource).toContain("t('parent.login.registerInvite')")
    expect(pageSource).toContain('m03-portrait.jpg')
    expect(pageSource).toContain('d06-portrait.jpg')
    // 现有功能保留：免责声明 sheet（footer 行打开）与两张表单的提交钮。
    expect(pageSource).toContain('disclaimerOpen')
    expect(pageSource).toContain('parent.login.disclaimerFooter')
  })
})
