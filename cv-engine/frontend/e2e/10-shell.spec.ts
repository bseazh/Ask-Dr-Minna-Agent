import { expect, test } from '@playwright/test'
import { createConsentedParent, setParentToken } from './helpers'

// A2 外壳验收（UI 对齐 07_WEBSITE）：Header/汉堡抽屉/全站 Footer。
//  - 移动 390（对照 m01/m02）：头部只有 字标+叶标+汉堡；底部导航消失；
//    抽屉含四项可见导航 + 账号入口 + 语言胶囊；打开抽屉锁 body 滚动。
//  - 桌面 1440（对照 d01）：四项导航 + 「退出登录」描边胶囊 + 账号胶囊；
//    分钟 chip 不再出现（R4）。
//  - 全站 Footer（d05/m02）：联系 Dr Minna / 电话 / WhatsApp / 紧急一行。
// 2026-12-25 产品负责人：顶部导航的「给疲惫的你」（/parent/audio）与「我的计划」
// （/parent/plan）先隐藏——桌面顶栏与移动抽屉读的是同一份可见列表，两项都不渲染；
// 只摘导航入口，路由 / 页面 / 首页页内链接保留。

/** 顶栏 / 抽屉仍可见的四项（参考 d01 顺序）。 */
const VISIBLE_NAV_LABELS = ['首页', '认识 Dr Minna', '育儿视频库', '实用工具箱']
/** 先隐藏的两项：桌面顶栏与移动抽屉都不该再出现。 */
const HIDDEN_NAV_LABELS = ['给疲惫的你', '我的计划']

test.describe('A2 shell · mobile 390 (m01/m02)', () => {
  test.use({ viewport: { width: 390, height: 844 } })

  test('hamburger opens the drawer, body scroll locks, drawer nav reaches /parent/about', async ({ page, request }) => {
    const { token } = await createConsentedParent(request)
    await setParentToken(page, token)
    await page.goto('/parent')
    await expect(page.locator('.ph-root')).toBeVisible()

    // m01: wordmark + leaf + hamburger ONLY — the WP4 bottom tab bar is gone.
    await expect(page.getByTestId('ph-drawer-toggle')).toBeVisible()
    await expect(page.getByTestId('parent-bottom-nav')).toHaveCount(0)

    await page.getByTestId('ph-drawer-toggle').click()
    const drawer = page.getByTestId('ph-drawer')
    await expect(drawer).toBeVisible()
    // 抽屉与桌面顶栏共用同一份可见列表：四项在，先隐藏的两项不在。
    for (const label of VISIBLE_NAV_LABELS) {
      await expect(drawer.getByRole('button', { name: label, exact: true })).toBeVisible()
    }
    for (const label of HIDDEN_NAV_LABELS) {
      await expect(drawer.getByRole('button', { name: label, exact: true })).toHaveCount(0)
    }
    // 账号入口与语言胶囊进了抽屉底部（R3 的有意偏离，桌面保留胶囊）。
    await expect(drawer).toContainText('账号与数据')
    await expect(drawer.locator('.ph-langs')).toBeVisible()

    // Review Focus 2: opening the drawer must lock body scrolling.
    expect(await page.evaluate(() => getComputedStyle(document.body).overflow)).toBe('hidden')

    // Drawer navigation reaches the /parent/about placeholder (C2 replaces it).
    await drawer.getByRole('button', { name: '认识 Dr Minna' }).click()
    await expect(page).toHaveURL(/\/parent\/about$/)
    await expect(drawer).not.toBeVisible()
    expect(await page.evaluate(() => getComputedStyle(document.body).overflow)).not.toBe('hidden')
  })

  test('Esc closes the drawer and unlocks body scroll', async ({ page, request }) => {
    const { token } = await createConsentedParent(request)
    await setParentToken(page, token)
    await page.goto('/parent')

    await page.getByTestId('ph-drawer-toggle').click()
    await expect(page.getByTestId('ph-drawer')).toBeVisible()
    await page.keyboard.press('Escape')
    await expect(page.getByTestId('ph-drawer')).not.toBeVisible()
    expect(await page.evaluate(() => getComputedStyle(document.body).overflow)).not.toBe('hidden')
  })

  test('footer carries reference contact lines + emergency copy; page has no horizontal overflow', async ({ page, request }) => {
    const { token } = await createConsentedParent(request)
    await setParentToken(page, token)
    await page.goto('/parent')
    await expect(page.locator('.ph-root')).toBeVisible()

    const footer = page.getByTestId('site-footer')
    await expect(footer).toBeVisible()
    await expect(footer).toContainText('联系 Dr Minna')
    await expect(footer).toContainText('+852 2563 4800')
    await expect(footer).toContainText('WhatsApp +852 6022 9088')
    await expect(footer).toContainText('遇到紧急情况，请马上拨打 999')

    // Review Focus 1: the whole page (header + home + footer) fits 390px.
    const scrollWidth = await page.evaluate(() => document.documentElement.scrollWidth)
    expect(scrollWidth).toBeLessThanOrEqual(390)
  })
})

test.describe('A2 shell · desktop 1440 (d01/d05)', () => {
  test.use({ viewport: { width: 1440, height: 900 } })

  test('four visible nav items (给疲惫的你 / 我的计划 hidden), 退出登录 outline pill, account capsule, no minutes chip', async ({ page, request }) => {
    const { token } = await createConsentedParent(request)
    await setParentToken(page, token)
    await page.goto('/parent')
    await expect(page.locator('.ph-root')).toBeVisible()

    const nav = page.locator('.ph-nav')
    await expect(nav.locator('.ph-nav-link')).toHaveCount(VISIBLE_NAV_LABELS.length)
    for (const label of VISIBLE_NAV_LABELS) {
      await expect(nav.locator('.ph-nav-link', { hasText: label })).toBeVisible()
    }
    // 2026-12-25：这两项先从导航隐藏（路由与页面保留，只是顶栏不再出现）。
    for (const label of HIDDEN_NAV_LABELS) {
      await expect(nav.locator('.ph-nav-link', { hasText: label })).toHaveCount(0)
    }

    // R3: the reference header has no account area, but our functions survive —
    // 退出登录 pill (reference-faithful) + capsule + locale pills (deviation).
    await expect(page.getByTestId('ph-signout')).toBeVisible()
    await expect(page.getByTestId('ph-account')).toBeVisible()
    await expect(page.locator('.ph-langs')).toBeVisible()

    // R4: minutes never render in the header anymore.
    await expect(page.getByTestId('ph-minutes')).toHaveCount(0)

    // Fix round 1: the nav must clear the locale pills (the A3 capture caught
    // 我的计划 touching 简/繁/EN at 1440).
    await expectNavClearOfLangs(page)

    // d05: the site footer sits under the page content.
    const footer = page.getByTestId('site-footer')
    await expect(footer).toBeVisible()
    await expect(footer).toContainText('联系 Dr Minna')
    await expect(footer).toContainText('+852 2563 4800')
  })
})

test.describe('A2 shell · desktop 1280 (laptop tier)', () => {
  test.use({ viewport: { width: 1280, height: 800 } })

  test('header still fits: nav clears the locale pills, all R3 elements present', async ({ page, request }) => {
    const { token } = await createConsentedParent(request)
    await setParentToken(page, token)
    await page.goto('/parent')
    await expect(page.locator('.ph-root')).toBeVisible()

    await expect(page.locator('.ph-nav-link')).toHaveCount(VISIBLE_NAV_LABELS.length)
    for (const label of VISIBLE_NAV_LABELS) {
      await expect(page.locator('.ph-nav-link', { hasText: label })).toBeVisible()
    }
    for (const label of HIDDEN_NAV_LABELS) {
      await expect(page.locator('.ph-nav-link', { hasText: label })).toHaveCount(0)
    }
    await expect(page.getByTestId('ph-signout')).toBeVisible()
    await expect(page.getByTestId('ph-account')).toBeVisible()
    await expect(page.locator('.ph-langs')).toBeVisible()
    await expectNavClearOfLangs(page)
  })
})

/** Fix round 1 guard: last nav item's right edge must stay left of the
 *  简/繁/EN pills with real clearance (≥12px), at the current viewport. */
async function expectNavClearOfLangs(page: import('@playwright/test').Page): Promise<void> {
  const clearance = await page.evaluate(() => {
    const links = document.querySelectorAll<HTMLElement>('.ph-nav-link')
    const last = links[links.length - 1]?.getBoundingClientRect()
    const langs = document.querySelector<HTMLElement>('.ph-langs')?.getBoundingClientRect()
    if (!last || !langs) return Number.NEGATIVE_INFINITY
    return langs.left - last.right
  })
  expect(clearance, `nav↔pills clearance ${clearance}px must be positive`).toBeGreaterThanOrEqual(12)
}
