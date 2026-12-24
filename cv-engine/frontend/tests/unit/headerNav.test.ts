// tests/unit/headerNav.test.ts
// A2 外壳测试（UI 对齐 07_WEBSITE）：Header/汉堡抽屉/全站 Footer/删底部导航。
// 仓库没有 @vue/test-utils，沿用 A1 tokens.test.ts 的做法：读源码文本 +
// 断言 i18n 词典值，不进 DOM；页面级行为由 e2e/10-shell.spec.ts 兜底。
import { existsSync, readdirSync, readFileSync, statSync } from 'node:fs'
import { join, resolve } from 'node:path'
import { describe, expect, it } from 'vitest'
import { baseMessages } from '../../src/i18n/messages'

const frontendRoot = resolve(import.meta.dirname, '../..')
const srcRoot = join(frontendRoot, 'src')

const headerSrc = readFileSync(`${srcRoot}/components/parent/ParentHeader.vue`, 'utf8')
const drawerSrc = readFileSync(`${srcRoot}/components/parent/MobileDrawer.vue`, 'utf8')
const footerSrc = readFileSync(`${srcRoot}/components/parent/SiteFooter.vue`, 'utf8')
const navItemsSrc = readFileSync(`${srcRoot}/components/parent/navItems.ts`, 'utf8')
const appSrc = readFileSync(`${srcRoot}/App.vue`, 'utf8')
const routerSrc = readFileSync(`${srcRoot}/router/index.ts`, 'utf8')
const styleCss = readFileSync(`${srcRoot}/style.css`, 'utf8')

type MsgNode = Record<string, unknown>

function deepGet(node: MsgNode, path: string): unknown {
  let value: unknown = node
  for (const part of path.split('.')) value = (value as MsgNode)[part]
  return value
}

function zh(path: string): string {
  const value = deepGet((baseMessages as Record<string, MsgNode>)['zh-CN'], path)
  expect(value, `messages missing ${path}`).toBeTypeOf('string')
  return value as string
}

/** Every .vue/.ts/.css source file under src/ (for repo-wide greps). */
function walkSources(dir: string): string[] {
  const out: string[] = []
  for (const entry of readdirSync(dir, { withFileTypes: true })) {
    const full = join(dir, entry.name)
    if (statSync(full).isDirectory()) out.push(...walkSources(full))
    else if (/\.(vue|ts|css)$/.test(entry.name)) out.push(full)
  }
  return out
}

describe('A2 桌面 Header：参考站六项导航（d01）', () => {
  const NAV_PATHS = ['/parent', '/parent/about', '/parent/library', '/parent/audio', '/parent/toolbox', '/parent/plan']

  it('导航按参考顺序覆盖六项路由（认识 Dr Minna → about 占位，给疲惫的你 → audio）', () => {
    let cursor = -1
    for (const path of NAV_PATHS) {
      const at = navItemsSrc.indexOf(`path: '${path}'`)
      expect(at, `shared nav list missing ${path}`).toBeGreaterThan(cursor)
      cursor = at
    }
    // 桌面 Header 与移动抽屉共用同一份列表（单一来源）。
    expect(headerSrc).toContain('PARENT_NAV_ITEMS')
    expect(drawerSrc).toContain('PARENT_NAV_ITEMS')
  })

  it('导航文案逐字取自参考 approved strings（zh）', () => {
    expect(zh('parent.header.navHome')).toBe('首页')
    expect(zh('parent.header.navAbout')).toBe('认识 Dr Minna')
    expect(zh('parent.header.navLibrary')).toBe('育儿视频库')
    expect(zh('parent.header.navTired')).toBe('给疲惫的你')
    expect(zh('parent.header.navToolbox')).toBe('实用工具箱')
    expect(zh('parent.header.navPlan')).toBe('我的计划')
  })

  it('R4：分钟 chip 从 header 移除（分钟只在首页卡/通话页胶囊/我的计划行）', () => {
    expect(headerSrc).not.toContain('ph-minutes')
    expect(headerSrc).not.toContain('getMyLedger')
    expect(headerSrc).not.toContain('minutesLeft')
  })

  it('R3：桌面保留账号胶囊 + 语言胶囊，并新增「退出登录」描边胶囊', () => {
    expect(headerSrc).toContain('ph-account')
    expect(headerSrc).toContain('ph-langs')
    expect(headerSrc).toContain('ph-signout')
  })

  it('桌面栏高沿用参考 d01 的 107px，字标为衬线两行 + 叶标', () => {
    expect(headerSrc).toContain('107px')
    expect(headerSrc).toContain('logo-leaf')
    expect(headerSrc).toContain('--font-serif')
  })
})

describe('A2 移动端：汉堡抽屉（m01）替换底部导航（D1）', () => {
  it('ParentBottomNav 组件已删除，且 src 下无任何引用', () => {
    expect(existsSync(`${srcRoot}/components/parent/ParentBottomNav.vue`)).toBe(false)
    const offenders = walkSources(srcRoot).filter(file => readFileSync(file, 'utf8').includes('ParentBottomNav'))
    expect(offenders, `files still referencing ParentBottomNav: ${offenders.join(', ')}`).toEqual([])
  })

  it('词典不再携带 parent.bottomNav 键', () => {
    expect(deepGet((baseMessages as Record<string, MsgNode>)['zh-CN'], 'parent.bottomNav')).toBeUndefined()
  })

  it('MobileDrawer 存在：导航项与桌面同列表 + 退出登录', () => {
    expect(drawerSrc).toContain('signOutAction')
  })

  it('抽屉打开锁 body 滚动（Review Focus 2），Esc/遮罩可关', () => {
    expect(drawerSrc).toContain("document.body.style.overflow = open ? 'hidden' : ''")
    expect(drawerSrc).toContain('Escape')
    expect(drawerSrc).toContain('@click.self')
  })

  it('移动端账号入口与语言胶囊进抽屉（R3），Header 挂载抽屉组件', () => {
    expect(drawerSrc).toContain('ph-account-data')
    expect(drawerSrc).toContain('changePassword')
    expect(drawerSrc).toContain('withdrawConsent')
    expect(drawerSrc).toContain('ph-langs')
    expect(headerSrc).toContain('MobileDrawer')
  })
})

describe('A2 全站 Footer（d05 / m02）', () => {
  it('App.vue 挂载 SiteFooter，prop 为 desktop | mobile 双版式', () => {
    expect(appSrc).toContain('SiteFooter')
    expect(footerSrc).toContain("'desktop' | 'mobile'")
  })

  it('Footer 文案逐字取自参考（电话 / WhatsApp / 紧急一行）', () => {
    expect(zh('parent.footer.contactTitle')).toBe('联系 Dr Minna')
    expect(zh('parent.footer.phone')).toBe('电话 +852 2563 4800\nWhatsApp +852 6022 9088')
    expect(zh('parent.footer.aboutLink')).toBe('认识 Dr Minna')
    expect(zh('parent.footer.signOutLink')).toBe('退出登录')
    // 紧急一行复用现有 parent.home.footerEmergency（与 d05.emergency 逐字一致）。
    expect(zh('parent.home.footerEmergency')).toBe('遇到紧急情况，请马上拨打 999（香港、澳门），或 110、120（内地）。')
  })

  it('Footer 链接：认识 Dr Minna → /parent/about，退出登录 → /login', () => {
    expect(footerSrc).toContain("'/parent/about'")
    expect(footerSrc).toContain("'/login'")
  })
})

describe('A2 占位路由与样式清理', () => {
  it('router 注册 /parent/about 与 /disclaimer，占位页组件存在', () => {
    expect(routerSrc).toContain("'../pages/parent/AboutPage.vue'")
    expect(routerSrc).toContain("'../pages/parent/DisclaimerPage.vue'")
    expect(existsSync(`${srcRoot}/pages/parent/AboutPage.vue`)).toBe(true)
    expect(existsSync(`${srcRoot}/pages/parent/DisclaimerPage.vue`)).toBe(true)
  })

  it('style.css 删除底部导航的 84px 预留块', () => {
    expect(styleCss).not.toContain('84px')
  })
})
