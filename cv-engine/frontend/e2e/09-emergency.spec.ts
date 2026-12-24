import { expect, test } from '@playwright/test'
import { cleanupParent, createConsentedParent, setParentToken } from './helpers'

// Scenario 9 (B9 重排后): the emergency panel leads with the brick danger card
// (999/110/120 pills, tel: preserved), keeps the emotional-support hotlines,
// never claims that staff were notified, and the two-step report lands in the
// on-call queue. The 「这段对话已经标记…」 line (m13.flag) renders only after a
// real alert id exists — never before the report is filed.
test('emergency panel reports to the desk without claiming notification', async ({ page, request }) => {
  const { phone, token } = await createConsentedParent(request)
  await setParentToken(page, token)

  await page.goto('/parent/emergency')
  await expect(page.getByRole('heading', { name: '如有即时危险，请马上拨打' })).toBeVisible({ timeout: 15_000 })

  // ① 砖红卡：三枚实心胶囊按参考稿标签（来自真实热线种子数据），tel: 保留。
  const pills = page.locator('a.danger-pill')
  await expect(pills).toHaveCount(3, { timeout: 15_000 })
  await expect(pills.filter({ hasText: '999' })).toHaveAttribute('href', 'tel:999')
  await expect(pills.filter({ hasText: '110' })).toHaveAttribute('href', 'tel:110')
  await expect(pills.filter({ hasText: '120' })).toHaveAttribute('href', 'tel:120')

  // ② 情绪支援热线（保留我们多出的热线行：撒玛利亚之外还有生命热线等）。
  await expect(page.getByText('情绪支援热线')).toBeVisible()
  await expect(page.locator('a[href^="tel:"]').first()).toBeVisible()

  // ③ 红字已标记行：上报前不得出现。
  await expect(page.locator('.marked-line')).toHaveCount(0)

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

  // ③ 上报成功后（alert 真实落库）已标记行出现；诚实状态行保持不变。
  await expect(page.locator('.marked-line')).toContainText('这段对话已经标记')

  const bodyAfter = await page.locator('body').innerText()
  expect(bodyAfter).not.toContain('已通知')
  expect(bodyAfter).not.toContain('已报警')

  await cleanupParent(request, token)
})
