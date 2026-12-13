// WP5 (O5): the call-prep device gate — network first, then microphone.
// Positive path runs on the config's fake mic; the two negative scenarios use
// their own browser contexts: a really-refused permission (Chromium launched
// with --deny-permission-prompts) and a really-dropped network
// (context.setOffline), per the acceptance note "真实拒绝麦克风权限、真实断网".
import { expect, test, type Page } from '@playwright/test'
import { chromium } from '@playwright/test'
import { createConsentedParent, setParentToken } from './helpers'

test.use({ locale: 'zh-CN' })

async function gotoPrep(page: Page, token: string): Promise<void> {
  await setParentToken(page, token)
  await page.goto('/parent/call-prep')
  await expect(page.locator('main').first()).toBeVisible({ timeout: 15_000 })
}

test('device gate passes with the fake mic and reveals the start button', async ({
  browser,
  request,
}) => {
  const { token } = await createConsentedParent(request)
  const ctx = await browser.newContext({ locale: 'zh-CN' })
  const page = await ctx.newPage()
  await gotoPrep(page, token)

  // Gate settles on ready: no fix-it card, checking line gone, start visible.
  await expect(page.getByRole('button', { name: '开始通话' })).toBeVisible({
    timeout: 15_000,
  })
  await expect(page.getByRole('alert')).toHaveCount(0)
  await ctx.close()
})

test('offline parent gets a fix-it card and retry recovers when back online', async ({
  browser,
  request,
}) => {
  const { token } = await createConsentedParent(request)
  const ctx = await browser.newContext({ locale: 'zh-CN' })
  const page = await ctx.newPage()
  // Load online first (the page itself needs the dev server), then really
  // drop the network — the offline event must block the gate mid-session.
  await gotoPrep(page, token)
  await expect(page.getByRole('button', { name: '开始通话' })).toBeVisible({
    timeout: 15_000,
  })

  await ctx.setOffline(true)
  await expect(page.getByRole('alert')).toContainText('网络没连上')
  await expect(page.getByRole('button', { name: '开始通话' })).toHaveCount(0)
  await expect(page.getByRole('button', { name: '返回首页' })).toBeVisible()

  // Retrying while still offline must NOT let the parent through.
  await page.getByRole('button', { name: '重试' }).click()
  await expect(page.getByRole('alert')).toContainText('网络没连上')
  await expect(page.getByRole('button', { name: '开始通话' })).toHaveCount(0)

  // Network returns -> the online event re-runs the gate automatically.
  await ctx.setOffline(false)
  await expect(page.getByRole('button', { name: '开始通话' })).toBeVisible({
    timeout: 15_000,
  })
  await expect(page.getByRole('alert')).toHaveCount(0)
  await ctx.close()
})

test('a really refused microphone shows the permission guidance card', async ({
  request,
}) => {
  const { token } = await createConsentedParent(request)
  // Fresh browser WITHOUT the config's fake-mic flags: Chromium denies the
  // getUserMedia prompt outright, which is the real refusal path.
  const browser = await chromium.launch({ args: ['--deny-permission-prompts'] })
  const ctx = await browser.newContext({ locale: 'zh-CN' })
  const page = await ctx.newPage()
  await gotoPrep(page, token)

  await expect(page.getByRole('alert')).toContainText('还没有麦克风权限')
  await expect(page.getByRole('button', { name: '开始通话' })).toHaveCount(0)
  await expect(page.getByRole('button', { name: '返回首页' })).toBeVisible()
  await browser.close()
})
