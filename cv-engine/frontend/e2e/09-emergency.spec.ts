import { expect, test } from '@playwright/test'
import { cleanupParent, createConsentedParent, setParentToken } from './helpers'

// Scenario 9: the emergency panel leads with hotlines, never claims that staff
// were notified, and the two-step report lands in the on-call queue.
test('emergency panel reports to the desk without claiming notification', async ({ page, request }) => {
  const { phone, token } = await createConsentedParent(request)
  await setParentToken(page, token)

  await page.goto('/parent/emergency')
  await expect(page.getByRole('heading', { name: '如有即时危险，请马上拨打' })).toBeVisible({ timeout: 15_000 })
  await expect(page.locator('a[href^="tel:"]').first()).toBeVisible()

  // Red line: the panel must not imply that anyone has been reached.
  const bodyText = await page.locator('body').innerText()
  expect(bodyText).not.toContain('已通知')
  expect(bodyText).not.toContain('已报警')

  await page.locator('button', { hasText: '上报给值班台' }).click()
  await page.locator('button', { hasText: '再按一次，确认上报' }).click()

  await expect(page.getByText('已进入值班队列。值守人员会尽快查看；当前页面不会显示送达或处理标记。')).toBeVisible({
    timeout: 15_000,
  })
  await expect(page.getByText('上报编号')).toBeVisible()

  const bodyAfter = await page.locator('body').innerText()
  expect(bodyAfter).not.toContain('已通知')
  expect(bodyAfter).not.toContain('已报警')

  await cleanupParent(request, token)
})
