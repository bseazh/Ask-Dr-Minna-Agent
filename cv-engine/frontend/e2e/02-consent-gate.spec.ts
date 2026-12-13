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
  await page.waitForURL('**/consent', { timeout: 15_000 })
  await expect(page.getByRole('heading', { name: '开始之前，请先读一读' })).toBeVisible()
})
