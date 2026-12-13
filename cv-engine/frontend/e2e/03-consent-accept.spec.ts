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

test('consent page renders the three grouped explainer cards', async ({ page, request }) => {
  // WP4.1 (customer mockup): the backend groups the flat policy body into
  // three cards (avatar / data / names); the page must render them grouped,
  // never the flat list, while grouping data is available.
  const { token } = await registerParentOnly(request)
  await setParentToken(page, token)

  await page.goto('/consent')
  const groups = page.locator('.consent-group')
  await expect(groups).toHaveCount(3)
  const titles = ['关于 AI 分身', '关于你的资料', '关于称呼']
  for (let i = 0; i < 3; i += 1) {
    await expect(groups.nth(i).locator('.group-title')).toHaveText(titles[i])
    // The opener prefix ("关于 X：") must be stripped from the card lines.
    const firstItem = groups.nth(i).locator('.group-item').first()
    await expect(firstItem).not.toContainText('关于')
    await expect(groups.nth(i).locator('.group-icon svg')).toBeVisible()
  }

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
