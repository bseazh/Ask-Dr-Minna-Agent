import { expect, test } from '@playwright/test'
import { BUSINESS, cleanupParent, drainBalance, randomPhone, apiLogin, acceptConsent, setParentToken } from './helpers'

// Scenario 7: the free L2 web-voice page loads and states the remaining
// face-to-face seconds; for a drained account that line reads 0 and the page
// keeps stressing the L2 tier is free.
test('L2 voice page loads with the zero-balance notice', async ({ page, request }) => {
  const phone = randomPhone()
  const token = await apiLogin(request, phone)
  await acceptConsent(request, token)
  await drainBalance(request, token)

  const ledger = await request.get(`${BUSINESS}/ledger/me`, {
    headers: { Authorization: `Bearer ${token}` },
  })
  expect(((await ledger.json()) as { remaining_seconds: number }).remaining_seconds).toBe(0)

  await setParentToken(page, token)
  await page.goto('/parent/voice')

  await expect(page.getByRole('heading', { name: '网页语音 · 免费' })).toBeVisible()
  await expect(page.getByText('免费的网页语音，不扣减面对面分钟。')).toBeVisible()
  // Wave 11 renames the balance line to month-scoped minutes; a drained
  // account still reads an explicit 0.
  await expect(page.locator('.voice-balance')).toHaveText('本月面对面剩余约 0 分钟', {
    timeout: 15_000,
  })

  await cleanupParent(request, token)
})
