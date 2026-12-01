import { expect, test } from '@playwright/test'
import { createConsentedParent, cleanupParent, setParentToken } from './helpers'

// Scenario 4: the parent home renders the seeded video library categories and
// the free toolbox block (minna-core seeds its catalog per school on first hit).
test('parent home renders video library and toolbox', async ({ page, request }) => {
  const { phone, token } = await createConsentedParent(request)
  await setParentToken(page, token)

  await page.goto('/parent')
  await expect(page.getByRole('heading', { name: '育儿视频库' })).toBeVisible()
  await expect(page.getByRole('heading', { name: '实用工具箱' })).toBeVisible()

  // The catalog seed ships at least the emotion_behavior category chip.
  await expect(page.locator('.topic-label').first()).toBeVisible({ timeout: 15_000 })

  // Toolbox and library navigation entries exist.
  await expect(page.locator('button', { hasText: '全部视频' })).toBeVisible()
  await expect(page.locator('button', { hasText: '打开工具箱' })).toBeVisible()

  await cleanupParent(request, token)
})
