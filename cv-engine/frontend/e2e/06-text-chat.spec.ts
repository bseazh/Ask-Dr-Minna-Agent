import { expect, test } from '@playwright/test'
import { createConsentedParent, cleanupParent, setParentToken } from './helpers'

// Scenario 6: L1 text Q&A streams a real brain reply through the proxy.
test('L1 text chat streams an answer', async ({ page, request }) => {
  const { phone, token } = await createConsentedParent(request)
  await setParentToken(page, token)

  await page.goto('/parent/chat')
  await expect(page.getByText('文字问答免费，不扣减面对面分钟。')).toBeVisible()

  await page.locator('textarea').fill('孩子两岁，最近特别爱说不要，怎么办？')
  await page.locator('button', { hasText: '发送' }).click()

  // The Minna reply row (justify-start) streams in via SSE; any copy counts.
  const reply = page.locator('.flex.justify-start > div').first()
  await expect(reply).toBeVisible({ timeout: 45_000 })
  await expect
    .poll(async () => (await reply.innerText()).trim().length, { timeout: 45_000 })
    .toBeGreaterThan(0)

  await cleanupParent(request, token)
})
