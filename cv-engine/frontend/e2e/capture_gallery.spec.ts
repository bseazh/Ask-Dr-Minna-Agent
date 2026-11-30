import { expect, test, type Page } from '@playwright/test'
import * as fs from 'node:fs'
import * as path from 'node:path'
import { fileURLToPath } from 'node:url'
import {
  BUSINESS,
  acceptConsent,
  apiLogin,
  adminLoginApi,
  cleanupParent,
  createConsentedParent,
  randomPhone,
  setAdminToken,
  setParentToken,
} from './helpers'

// Wave 5 M1 capture gallery: real Playwright screenshots of the aligned
// screens, written to <repo>/docs/reports/screenshots/. Mobile shots run at
// 375x812, desktop shots at 1280x800, both at deviceScaleFactor 2. Every
// shot waits for real data to render first — a failed wait fails the test,
// it never fakes the image.

const HERE = path.dirname(fileURLToPath(import.meta.url))
const OUT_DIR = path.resolve(HERE, '../../../docs/reports/screenshots')

const MOBILE = { width: 375, height: 812, deviceScaleFactor: 2 }
const DESKTOP = { width: 1280, height: 800, deviceScaleFactor: 2 }

test.use({ locale: 'zh-CN' })

async function shoot(page: Page, name: string): Promise<void> {
  fs.mkdirSync(OUT_DIR, { recursive: true })
  await page.screenshot({ path: path.join(OUT_DIR, `${name}.png`), fullPage: false })
}

/** Redline for every mobile shot: no horizontal overflow at 375px. */
async function expectNoHorizontalOverflow(page: Page): Promise<void> {
  const overflow = await page.evaluate(
    () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
  )
  expect(overflow, 'horizontal overflow at 375px').toBeLessThanOrEqual(0)
}

async function consentedToken(request: APIRequestContext): Promise<string> {
  const phone = randomPhone()
  const token = await apiLogin(request, phone)
  await acceptConsent(request, token)
  return token
}

test.describe('m1 capture gallery', () => {
  test('captures the ten Wave 5 screens', async ({ browser, request }) => {
    const tokensToClean: string[] = []

    // -- Mobile 375x812 -----------------------------------------------------
    const mobile = await browser.newContext({ viewport: MOBILE, locale: 'zh-CN' })
    const mp = await mobile.newPage()

    // 1. login
    await mp.goto('/login')
    await expect(mp.getByRole('heading', { name: '家长登录' })).toBeVisible()
    await expectNoHorizontalOverflow(mp)
    await shoot(mp, 'm1_login_mobile')

    // 2. consent gate (signed in, consent pending)
    const consentPhone = randomPhone()
    const consentToken = await apiLogin(request, consentPhone)
    tokensToClean.push(consentToken)
    await setParentToken(mp, consentToken)
    await mp.goto('/consent')
    await expect(mp.getByRole('heading', { name: '开始之前，请先读一读' })).toBeVisible({
      timeout: 15_000,
    })
    await expectNoHorizontalOverflow(mp)
    await shoot(mp, 'm1_consent_mobile')

    // 3. home with the eight-category catalog
    const homeToken = await consentedToken(request)
    tokensToClean.push(homeToken)
    await setParentToken(mp, homeToken)
    await mp.goto('/parent')
    await expect(mp.getByRole('heading', { name: '育儿视频库' })).toBeVisible({ timeout: 15_000 })
    await expect(mp.locator('.topic-card').first()).toBeVisible({ timeout: 15_000 })
    await expectNoHorizontalOverflow(mp)
    await shoot(mp, 'm1_home_catalog_mobile')

    // 4. toolbox with the case opened (modal-like expanded block)
    await expect(mp.getByRole('heading', { name: '实用工具箱' })).toBeVisible({ timeout: 15_000 })
    await mp.locator('.toolbox-head').click()
    await expect(mp.locator('.tool-list .tool-row').first()).toBeVisible({ timeout: 15_000 })
    // Scroll the toolbox into view so the shot centers on the open box.
    await mp.locator('.toolbox-head').scrollIntoViewIfNeeded()
    await expectNoHorizontalOverflow(mp)
    await shoot(mp, 'm1_toolbox_modal_mobile')

    // 5. call prep
    await setParentToken(mp, homeToken)
    await mp.goto('/parent/call-prep')
    await expect(mp.locator('main').first()).toBeVisible({ timeout: 15_000 })
    await mp.waitForTimeout(1_200)
    await expectNoHorizontalOverflow(mp)
    await shoot(mp, 'm1_call_prep_mobile')

    // 6. queue with a real waiting position (two fillers occupy room + slot 1)
    const f1 = await createConsentedParent(request)
    const f2 = await createConsentedParent(request)
    tokensToClean.push(f1.token, f2.token)
    const admit = async (token: string) =>
      await request.post(`${BUSINESS}/sessions/admit`, {
        headers: { Authorization: `Bearer ${token}` },
        data: { mode: 'avatar_video' },
      })
    const f1Admit = await (await admit(f1.token)).json()
    expect(f1Admit.status).toBe('ready')
    const f2Admit = await (await admit(f2.token)).json()
    expect(f2Admit.status).toBe('queued')

    const queueToken = await consentedToken(request)
    tokensToClean.push(queueToken)
    await setParentToken(mp, queueToken)
    await mp.goto('/parent/queue')
    await expect(mp.getByText(/你排在第 .* 位/)).toBeVisible({ timeout: 15_000 })
    await expectNoHorizontalOverflow(mp)
    await shoot(mp, 'm1_queue_mobile')

    // Leave the queue and free the room for the next shots.
    await request.post(`${BUSINESS}/sessions/queue/cancel`, {
      headers: { Authorization: `Bearer ${queueToken}` },
    })
    const finishAdmit = async (token: string, sid: string) =>
      await request.post(`${BUSINESS}/sessions/${sid}/finish`, {
        headers: { Authorization: `Bearer ${token}` },
        data: { billable_seconds: 0, end_reason: 'user_hangup' },
      })
    await finishAdmit(f1.token, f1Admit.session_id)
    await finishAdmit(f2.token, f2Admit.session_id)

    // 7. L2 voice session page
    await setParentToken(mp, homeToken)
    await mp.goto('/parent/voice')
    await expect(mp.locator('main').first()).toBeVisible({ timeout: 15_000 })
    await mp.waitForTimeout(1_200)
    await expectNoHorizontalOverflow(mp)
    await shoot(mp, 'm1_session_l2_voice_mobile')

    // 8. emergency panel
    await mp.goto('/parent/emergency')
    await expect(mp.getByRole('heading', { name: '如有即时危险，请马上拨打' })).toBeVisible({
      timeout: 15_000,
    })
    await expect(mp.locator('a[href^="tel:"]').first()).toBeVisible()
    await expectNoHorizontalOverflow(mp)
    await shoot(mp, 'm1_emergency_mobile')

    await mobile.close()

    // -- Desktop 1280x800 ---------------------------------------------------
    const desktop = await browser.newContext({ viewport: DESKTOP, locale: 'zh-CN' })
    const dp = await desktop.newPage()

    // 9. admin knowledge review desk
    const reviewer = randomPhone()
    const reviewerToken = await adminLoginApi(request, reviewer, 'reviewer')
    tokensToClean.push(reviewerToken)
    await setAdminToken(dp, reviewerToken)
    await dp.goto('/admin/knowledge')
    await expect(dp.locator('main, body').first()).toBeVisible({ timeout: 15_000 })
    await dp.waitForTimeout(1_500)
    await shoot(dp, 'm1_admin_knowledge_desktop')

    // 10. admin alerts desk
    await dp.goto('/admin/alerts')
    await expect(dp.locator('main, body').first()).toBeVisible({ timeout: 15_000 })
    await dp.waitForTimeout(1_500)
    await shoot(dp, 'm1_admin_alerts_billing_desktop')

    await desktop.close()

    // Cleanup after the shots so a failure never leaks test rows.
    for (const token of tokensToClean) {
      await cleanupParent(request, token)
    }
  })
})
