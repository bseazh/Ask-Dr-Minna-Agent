import { expect, test } from '@playwright/test'
import { createConsentedParent, setParentToken } from './helpers'

// ---------------------------------------------------------------------------
// A3 · 390px 横向溢出冒烟闸（实施计划约束 5：390 下整页不得出现横向滚动）。
//
// 规则：逐条家长路由在 390×844（dsf 2）加载，等页面稳定后断言
//   document.documentElement.scrollWidth <= 392   （392 = 390 + 2px 取整容差）
// 同时校验没有发生「守卫重定向回 /login」（防止 token 失效时全表假绿）。
//
// 基线事实（2026-12-24，A2 之后实测）：16 条路由今天全部通过。
// diff-report §四 点名的 8 个「零媒体查询」页面（audio/toolbox/call-prep/
// queue/call-summary/plan/emergency/billing）在 390 下不溢出——它们的问题是
// 桌面端 375px 窄柱（视觉问题，由 B 系列逐页改版 + 截图对比处理），固定窄列
// 宽度 375 < 390 视口，不会产生横向滚动。所以本闸当前 0 个 fixme，
// 后续若某页回潮溢出，把该行 gate 改为 false 并写明 reason（test.fixme
// 占位），由负责该页的任务摘牌跑绿。
//
// 跳过项（有意为之，非遗漏）：
//   /parent/avatar-call/:id —— 路由带动态 session id，需要一条真实通话会话才
//   能渲染；溢出检查由 B 系列通话相关任务在会话内自查。此处不设用例。
//   （/parent/about 与 /disclaimer 已由 C2/C1 转正入表；C4 五份手册由 B13 入表。）
// ---------------------------------------------------------------------------

interface GateRoute {
  /** 文件名/表格里的短名（evidence 截图同名）。 */
  name: string
  path: string
  /** true = 需要 minna_parent_token（无 token 会被守卫重定向到 /login）。 */
  auth: boolean
  /**
   * true = 跑真断言；false = test.fixme 占位（已知溢出/环境问题），
   * reason 必填——总表里可见，不允许静默跳过。
   */
  gate: boolean
  reason?: string
}

const ROUTES: GateRoute[] = [
  { name: 'login', path: '/login', auth: false, gate: true },
  { name: 'consent', path: '/consent', auth: true, gate: true },
  { name: 'parent', path: '/parent', auth: true, gate: true },
  { name: 'chat', path: '/parent/chat', auth: true, gate: true },
  { name: 'library', path: '/parent/library', auth: true, gate: true },
  { name: 'articles', path: '/parent/articles', auth: true, gate: true },
  { name: 'audio', path: '/parent/audio', auth: true, gate: true },
  { name: 'toolbox', path: '/parent/toolbox', auth: true, gate: true },
  { name: 'voice', path: '/parent/voice', auth: true, gate: true },
  { name: 'call-prep', path: '/parent/call-prep', auth: true, gate: true },
  { name: 'queue', path: '/parent/queue', auth: true, gate: true },
  { name: 'call-summary', path: '/parent/call-summary', auth: true, gate: true },
  { name: 'plan', path: '/parent/plan', auth: true, gate: true },
  { name: 'emergency', path: '/parent/emergency', auth: true, gate: true },
  { name: 'billing', path: '/parent/billing', auth: true, gate: true },
  { name: 'account-data', path: '/parent/account-data', auth: true, gate: true },
  // C2：about 正式页（d07/m04）入闸（占位期未在表；追加行，不动既有条目）。
  { name: 'about', path: '/parent/about', auth: true, gate: true },
  // C1：确认书真页（d20/m14）入闸——长正文段落是重点检查对象（占位期未在表；
  // 追加行，不动既有条目；auth=true 走已同意账号，验证只读态渲染）。
  { name: 'disclaimer', path: '/disclaimer', auth: true, gate: true },
  // B13 (2026-12-24)：C4 五份手册入闸（/disclaimer 真页此前已入闸）。手册
  // 正文是长段落 + 大标题，是 390 溢出的重点检查对象；C4 时已在 16-manual
  // 里逐条量过 390，这里补进总表让冒烟闸常态覆盖。
  { name: 'manual-zones', path: '/parent/manual-zones', auth: true, gate: true },
  { name: 'manual-pride', path: '/parent/manual-pride', auth: true, gate: true },
  { name: 'manual-planb', path: '/parent/manual-planb', auth: true, gate: true },
  { name: 'manual-thermometer', path: '/parent/manual-thermometer', auth: true, gate: true },
  { name: 'manual-schedule', path: '/parent/manual-schedule', auth: true, gate: true },
]

const OVERFLOW_LIMIT = 392 // 390 视口 + 2px 取整容差

test.use({
  viewport: { width: 390, height: 844 },
  deviceScaleFactor: 2,
  isMobile: true,
  hasTouch: true,
})

// 一个家长账号供全部 auth 路由复用（workers=1，串行跑，开机一次即可）。
let parentToken = ''
test.beforeAll(async ({ request }) => {
  const session = await createConsentedParent(request)
  parentToken = session.token
})

/** 逐条实测结果，afterAll 打总表（后续任务照表摘牌）。 */
const measured: Array<{ name: string; scrollWidth: number | null }> = []

for (const route of ROUTES) {
  const title = `390 无横向溢出 · ${route.name} (${route.path})`
  const body = async ({ page }: { page: import('@playwright/test').Page }) => {
    if (route.auth) await setParentToken(page, parentToken)
    await page.goto(route.path, { waitUntil: 'load' })
    try {
      await page.waitForLoadState('networkidle', { timeout: 5_000 })
    } catch {
      // 长轮询/SSE 页面永远到不了 networkidle——等不到就算了，宽度照量。
    }
    // 给路由懒加载 chunk 和首屏数据一次渲染机会。
    await page.waitForTimeout(600)

    // 守卫没有把我们弹回 /login（弹回则整表假绿，直接失败并指路）。
    const landed = new URL(page.url()).pathname
    expect(
      landed,
      `${route.path} 被重定向到 ${landed}：token 未生效或路由守卫变动，先修这个再谈溢出`,
    ).toBe(route.path)

    const scrollWidth = await page.evaluate(() => document.documentElement.scrollWidth)
    measured.push({ name: route.name, scrollWidth })
    expect(
      scrollWidth,
      `${route.path} 在 390px 视口横向溢出：scrollWidth=${scrollWidth} > ${OVERFLOW_LIMIT}（该页 B 任务负责修绿；本页暂时把 gate 改 false 摘牌）`,
    ).toBeLessThanOrEqual(OVERFLOW_LIMIT)
    console.log(`[overflow-gate] ${route.name}: scrollWidth=${scrollWidth} <= ${OVERFLOW_LIMIT} OK`)
  }
  if (route.gate) test(title, body)
  else test.fixme(title, body)
}

test.afterAll(() => {
  const rows = ROUTES.map(route => {
    if (!route.gate) return `fixme  ${route.name.padEnd(13)} ${route.reason ?? ''}`
    const hit = measured.find(m => m.name === route.name)
    if (!hit || hit.scrollWidth === null) return `未跑    ${route.name.padEnd(13)} (前置失败或被中断)`
    const ok = hit.scrollWidth <= OVERFLOW_LIMIT
    return `${ok ? 'PASS  ' : 'FAIL  '} ${route.name.padEnd(13)} scrollWidth=${hit.scrollWidth}`
  })
  console.log(
    [
      '',
      '=== 390 溢出闸 · per-route 结果总表 ===',
      ...rows,
      `闸值 scrollWidth <= ${OVERFLOW_LIMIT}；回潮溢出的页面把 ROUTES 该行 gate 改 false（写 reason），修绿后再摘牌。`,
      '=============================================',
    ].join('\n'),
  )
})
