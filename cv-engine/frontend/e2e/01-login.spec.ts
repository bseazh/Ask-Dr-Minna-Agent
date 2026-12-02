import { expect, test } from '@playwright/test'
import { cleanupParent, randomPhone } from './helpers'

// Scenario 1: parent sign-in with the +86 dev OTP funnel (Wave 8-B moved the
// OTP form to the third tab; the country-code combo auto-peels pasted +86).
test('login with +86 dev OTP lands fresh accounts on the consent gate', async ({ page, request }) => {
  const phone = randomPhone()
  const otpSent = page.waitForResponse(res =>
    res.url().includes('/business-api/api/v1/auth/sms/send') && res.ok(),
  )

  await page.goto('/login')
  await expect(page.getByText('家长登录')).toBeVisible()
  await page.getByRole('tab', { name: '验证码登录' }).click()
  await expect(page.getByText('试点体验验证码：123456')).toBeVisible()

  await page.locator('input[type="tel"]').fill(phone)
  await page.getByRole('button', { name: /获取验证码/ }).click()
  await otpSent
  await expect(page.getByText('验证码已发送，请查看短信。')).toBeVisible()

  await page.locator('input[autocomplete="one-time-code"]').fill('123456')
  await page.locator('form button[type="submit"]').click()

  // A brand-new account must be funnelled into the consent page, and the JWT
  // must be in localStorage for the rest of the suite.
  await page.waitForURL('**/consent', { timeout: 15_000 })
  await expect(page.getByRole('heading', { name: '开始之前，请先读一读' })).toBeVisible()
  const token = await page.evaluate(() => window.localStorage.getItem('minna_parent_token'))
  expect(token).toBeTruthy()
})
