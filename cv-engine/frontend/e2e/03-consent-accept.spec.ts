import { expect, test } from '@playwright/test'
import { BUSINESS, acceptConsent, cleanupParent, randomPhone, registerParentOnly, setParentToken } from './helpers'

// Scenario 3: accepting the disclaimer unblocks the business API.
test('accepting the consent unlocks business endpoints', async ({ page, request }) => {
  const phone = randomPhone()
  const { token } = await registerParentOnly(request, phone)
  await setParentToken(page, token)

  await page.goto('/consent')
  await expect(page.getByRole('heading', { name: '开始之前，请先读一读' })).toBeVisible()
  await page.locator('input[type="checkbox"]').check()
  await page.locator('button', { hasText: '同意并继续' }).click()
  await page.waitForURL('**/parent**', { timeout: 15_000 })

  const ledger = await request.get(`${BUSINESS}/ledger/me`, {
    headers: { Authorization: `Bearer ${token}` },
  })
  expect(ledger.ok()).toBeTruthy()
  const body = (await ledger.json()) as { remaining_seconds: number }
  expect(body.remaining_seconds).toBeGreaterThan(0)

  await cleanupParent(request, token)
})

test('consent accept API also works headless without the UI', async ({ request }) => {
  const phone = randomPhone()
  const { token } = await registerParentOnly(request, phone)
  await acceptConsent(request, token)

  const home = await request.get(`${BUSINESS}/catalog/home`, {
    headers: { Authorization: `Bearer ${token}` },
  })
  expect(home.ok()).toBeTruthy()

  await cleanupParent(request, token)
})
