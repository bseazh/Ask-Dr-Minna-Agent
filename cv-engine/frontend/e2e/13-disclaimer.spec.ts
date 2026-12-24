import { expect, test } from '@playwright/test'
import { acceptConsent, cleanupParent, randomPhone, registerParentOnly, setParentToken } from './helpers'

// C1 (UI 对齐 07_WEBSITE d20/m14): 家长知情与确认书真页 + 登录流接线。
// 登录 → /disclaimer（四条逐条勾选，全勾才能「同意并继续」）→ /consent → 首页。
// 已同意家长直访 = 只读态（四框预勾禁用 + 只读提示）。
// 注：参考稿正文逐字（六节标题/四条勾选文案）由
// tests/unit/disclaimerSections.test.ts 钉死，这里只钉流程与门控。

test('unauthenticated visitors are bounced from /disclaimer into the login funnel', async ({ page }) => {
  // C1 把 /disclaimer 放进受保护路由组：无 token 直访 → /login?redirect=…
  await page.goto('/disclaimer')
  await page.waitForURL('**/login**', { timeout: 15_000 })
  expect(new URL(page.url()).searchParams.get('redirect')).toBe('/disclaimer')
})

test('the disclaimer gate disables 同意并继续 until all four acknowledgments are ticked', async ({ page, request }) => {
  const { token } = await registerParentOnly(request)
  await setParentToken(page, token)

  await page.goto('/disclaimer')
  await expect(page.getByRole('heading', { name: '家长知情与确认书——AI育儿教育平台（试点）' })).toBeVisible({
    timeout: 15_000,
  })

  // 六节逐字标题在页（一至六），d20 文档题居中。
  for (const heading of [
    '一、本平台是AI教育工具，不是医生，也不是心理治疗师',
    '二、您的对话将被存储60天，用于紧急情况下的安全审查',
    '三、周碧潾博士Dr Minna的审查范围是有限的',
    '四、您有权随时要求删除',
    '五、AI内容标识',
    '六、您的确认',
  ]) {
    await expect(page.locator('.disc-h2', { hasText: heading })).toHaveCount(1)
  }

  // 门控：恰好四只勾选框；不全勾时 CTA 禁用，全勾后可点。
  const boxes = page.getByTestId(/^disclaimer-check-\d$/)
  await expect(boxes).toHaveCount(4)
  const cta = page.getByTestId('disclaimer-cta')
  await expect(cta).toBeDisabled()
  await expect(cta).toHaveText('同意并继续')
  await boxes.nth(0).check()
  await boxes.nth(1).check()
  await expect(cta).toBeDisabled()
  await boxes.nth(2).check()
  await boxes.nth(3).check()
  await expect(cta).toBeEnabled()

  // 打印按钮（window.print() + @media print 只隐藏按钮行，正文保留）。
  await expect(page.getByTestId('disclaimer-print')).toBeVisible()

  await cleanupParent(request, token)
})

test('ticking all four boxes continues to /consent, finishing the 登录→确认书→开始之前 chain', async ({ page, request }) => {
  const { token } = await registerParentOnly(request)
  await setParentToken(page, token)

  await page.goto('/disclaimer')
  await expect(page.getByRole('heading', { name: '家长知情与确认书——AI育儿教育平台（试点）' })).toBeVisible({
    timeout: 15_000,
  })
  const boxes = page.getByTestId(/^disclaimer-check-\d$/)
  for (let i = 0; i < 4; i += 1) await boxes.nth(i).check()
  await page.getByTestId('disclaimer-cta').click()
  await page.waitForURL('**/consent', { timeout: 15_000 })
  // 下游 consent 门照旧：勾一行，同意，落首页（B3/B4 页面不动）。
  await expect(page.getByRole('heading', { name: '开始之前，请先读一读' })).toBeVisible()
  await page.locator('input[type="checkbox"]').check()
  await page.locator('button', { hasText: '同意并继续' }).click()
  await page.waitForURL(/\/parent$/, { timeout: 15_000 })

  await cleanupParent(request, token)
})

test('an already-consented parent sees the readonly archive (pre-ticked, disabled boxes)', async ({ page, request }) => {
  const phone = randomPhone()
  const { token } = await registerParentOnly(request, phone)
  await acceptConsent(request, token)
  await setParentToken(page, token)

  await page.goto('/disclaimer')
  const boxes = page.getByTestId(/^disclaimer-check-\d$/)
  await expect(boxes).toHaveCount(4)
  await expect(page.getByTestId('disclaimer-readonly')).toBeVisible()
  for (let i = 0; i < 4; i += 1) {
    await expect(boxes.nth(i)).toBeChecked()
    await expect(boxes.nth(i)).toBeDisabled()
  }
  // 只读态下 CTA 仍可点（走 /consent 的「你已同意」卡 → 开始使用）。
  await expect(page.getByTestId('disclaimer-cta')).toBeEnabled()

  await cleanupParent(request, token)
})

test('the redirect hint survives the whole gate: 登录?redirect → disclaimer → consent → 原目标', async ({ page, request }) => {
  // C1 fix round 1 pin (评审 Important): the first cut sent an un-consented
  // user straight to the redirect target; the page's 403 CONSENT_REQUIRED
  // funnel then bounced them to /consent with NO query (parentAuth
  // handleParentApiFailure) and the original target died at accept time.
  // The hint must now ride every hop: /disclaimer?redirect → /consent?redirect
  // → ConsentPage goAfterAccept lands on the ORIGINAL target.
  const parent = await registerParentOnly(request) // fresh account: needs_consent = true
  const digits = parent.phone.replace(/^\+86/, '')

  await page.goto('/login?redirect=/parent/plan')
  await page.getByTestId('method-a').click()
  await page.locator('input[autocomplete="username"]').fill(digits)
  await page.locator('input[autocomplete="current-password"]').fill(parent.password)
  await page.locator('form button[type="submit"]').click()

  // Hop 1: un-consented login lands on the disclaimer with the hint attached.
  await page.waitForURL(/\/disclaimer\?redirect=/, { timeout: 20_000 })
  expect(new URL(page.url()).searchParams.get('redirect')).toBe('/parent/plan')

  // Hop 2: 同意并继续 carries the hint into the consent gate.
  const boxes = page.getByTestId(/^disclaimer-check-\d$/)
  await expect(boxes).toHaveCount(4)
  for (let i = 0; i < 4; i += 1) await boxes.nth(i).check()
  await page.getByTestId('disclaimer-cta').click()
  await page.waitForURL(/\/consent\?redirect=/, { timeout: 15_000 })
  expect(new URL(page.url()).searchParams.get('redirect')).toBe('/parent/plan')
  await expect(page.getByRole('heading', { name: '开始之前，请先读一读' })).toBeVisible()

  // Hop 3: accept lands on the ORIGINAL target, not the bare home.
  await page.locator('input[type="checkbox"]').check()
  await page.locator('button', { hasText: '同意并继续' }).click()
  await page.waitForURL(/\/parent\/plan$/, { timeout: 20_000 })

  await cleanupParent(request, parent.token)
})
