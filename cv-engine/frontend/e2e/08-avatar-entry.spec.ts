import { expect, test } from '@playwright/test'
import { cleanupParent, createConsentedParent, drainBalance, setParentToken } from './helpers'

// Scenario 8: the L3 entry. With the balance drained, admit answers
// degraded_audio and the prep page offers the free voice fallback — that is the
// accepted pass path (a funded admit would need an avatar character on the
// shared engine, which carries none).
test('L3 entry degrades to audio when the balance is drained', async ({ page, request }) => {
  const { phone, token } = await createConsentedParent(request)
  await drainBalance(request, token)
  await setParentToken(page, token)

  await page.goto('/parent/call-prep')
  await expect(page.getByRole('heading', { name: '和 Minna 视频通话' })).toBeVisible()

  await page.locator('button', { hasText: '开始通话' }).click()
  // The degraded panel shows the backend copy plus the i18n fallback button.
  await expect(page.getByRole('button', { name: '继续语音聊天' })).toBeVisible({ timeout: 15_000 })

  await cleanupParent(request, token)
})
