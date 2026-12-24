import { expect, test } from '@playwright/test'
import { createConsentedParent, setParentToken } from './helpers'

// ---------------------------------------------------------------------------
// B13 (2026-12-24) · 路由收尾钉子，两个小用例：
//   1. 404 兜底：router catch-all（/:pathMatch(.*)*）→ NotFoundPage（居中卡 +
//      「返回首页」→ /parent）。之前未知路径是裸白屏 + 控制台告警。
//      404 页不进守卫表——本用例特意不带 token 直访。
//   2. 工具箱死链收尾：「返回继续聊天」原来指向从未注册的 /session/:id
//      （router.push 落在 catch-all 之外是无声失败）——B13 改指 /parent/chat。
// ---------------------------------------------------------------------------

test('unknown path renders the 404 card; 返回首页 goes to /parent', async ({ page }) => {
  await page.goto('/parent/nonexistent')

  await expect(page.getByRole('heading', { level: 1, name: '这一页不存在' })).toBeVisible()
  await expect(page.getByText('404', { exact: true })).toBeVisible()

  // 未登录直访也必须停在 404 页（catch-all 不进 PARENT_CATALOG_ROUTES 守卫表）。
  expect(new URL(page.url()).pathname).toBe('/parent/nonexistent')

  await page.getByRole('link', { name: '返回首页' }).click()
  // 未登录回到 /parent 会被目录守卫送去 /login?redirect=/parent——守卫行为
  // 本身由 02/16 钉住，这里只要断言「离开了 404 页、跳转发生」。
  await page.waitForURL((url) => url.pathname !== '/parent/nonexistent', { timeout: 15_000 })
})

test('404 renders for logged-in parents too, 返回首页 lands on /parent', async ({
  page,
  request,
}) => {
  const { token } = await createConsentedParent(request)
  await setParentToken(page, token)

  await page.goto('/parent/nonexistent')
  await expect(page.getByRole('heading', { level: 1, name: '这一页不存在' })).toBeVisible()

  await page.getByRole('link', { name: '返回首页' }).click()
  await expect(page).toHaveURL(/\/parent$/)
})

test('toolbox 返回继续聊天 routes to /parent/chat (B13 dead-link fix)', async ({
  page,
  request,
}) => {
  const { token } = await createConsentedParent(request)
  await setParentToken(page, token)

  // 从通话进入工具箱的真实入口参数（Spec 12）：返回钮文案切为「返回继续聊天」。
  await page.goto('/parent/toolbox?from=session&session_id=sess_b13')
  await expect(page.getByRole('button', { name: '返回继续聊天' })).toBeVisible({ timeout: 15_000 })

  await page.getByRole('button', { name: '返回继续聊天' }).click()
  await expect(page).toHaveURL(/\/parent\/chat$/)
})
