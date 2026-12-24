import { expect, test } from '@playwright/test'
import { BUSINESS, cleanupParent, randomPhone, registerParentOnly, setParentToken } from './helpers'

// Scenario 2: before consent, every business endpoint answers 403
// CONSENT_REQUIRED and the UI funnels the parent onto the consent page.
test('business API returns 403 CONSENT_REQUIRED before consent', async ({ request }) => {
  const phone = randomPhone()
  const { token } = await registerParentOnly(request, phone)

  const res = await request.get(`${BUSINESS}/catalog/home`, {
    headers: { Authorization: `Bearer ${token}` },
  })
  expect(res.status()).toBe(403)
  const body = (await res.json()) as { detail?: { code?: string } | string }
  const code =
    typeof body.detail === 'object' ? body.detail?.code : undefined
  expect(code).toBe('CONSENT_REQUIRED')

  const ledger = await request.get(`${BUSINESS}/ledger/me`, {
    headers: { Authorization: `Bearer ${token}` },
  })
  expect(ledger.status()).toBe(403)

  await cleanupParent(request, token)
})

test('a signed-in parent without consent is redirected to the consent page', async ({ page, request }) => {
  const phone = randomPhone()
  const { token } = await registerParentOnly(request, phone)
  await setParentToken(page, token)

  await page.goto('/parent')
  // Deferred pool (C1 residual): the 403 funnel now carries the current page
  // as ?redirect, so the home bounce URL is /consent?redirect=%2Fparent.
  await page.waitForURL('**/consent**', { timeout: 15_000 })
  expect(new URL(page.url()).pathname).toBe('/consent')
  await expect(page.getByRole('heading', { name: '开始之前，请先读一读' })).toBeVisible()
})

test('deep-linked plan page bounces through the consent gate WITH the target and returns after accept', async ({ page, request }) => {
  // Deferred pool (C1 residual): the query-less 403 funnel used to drop the
  // deep-linked target. A logged-in un-consented parent opens /parent/plan,
  // the plans API answers 403 CONSENT_REQUIRED and /consent now carries
  // ?redirect=/parent/plan — accepting returns to the plan page, not /parent.
  const phone = randomPhone()
  const { token } = await registerParentOnly(request, phone)
  await setParentToken(page, token)

  await page.goto('/parent/plan')
  await page.waitForURL('**/consent**', { timeout: 15_000 })
  expect(new URL(page.url()).searchParams.get('redirect')).toBe('/parent/plan')

  await page.locator('input[type="checkbox"]').check()
  await page.locator('button', { hasText: '同意并继续' }).click()
  await page.waitForURL('**/parent/plan', { timeout: 15_000 })
  // The plan page re-mounts and now loads for real (state leaves the error block).
  await expect(page.getByTestId('last-plan-card')).toBeVisible({ timeout: 15_000 })
  await expect(page.getByTestId('last-plan-card')).toContainText('上次保存的计划')

  await cleanupParent(request, token)
})
