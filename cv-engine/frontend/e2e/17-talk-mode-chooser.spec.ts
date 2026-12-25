import { expect, test, type Page } from '@playwright/test'
import { cleanupParent, createConsentedParent, drainBalance, setParentToken } from './helpers'

// 「和 Dr Minna 聊聊」模式选择框（产品负责人定案，2026-12-25）。
// 全站四个同名「和 Dr Minna 聊聊」按钮（首页分钟卡 / 视频库提示卡与看完引导卡 /
// 我的计划人像卡 / 音频页 quota 条与听完引导卡）不再直接跳转，先弹同一个选择框：
//   · 数字人视频通话（实心主按钮）→ /parent/call-prep
//   · 语音对话（描边次按钮，免费）   → /parent/voice
//   · 本月面对面分钟用完：选择框照常弹出，数字人置灰并写明「本月面对面分钟已用完」，
//     语音恒可点（首页 / 视频库原来的「0 分钟自动转语音」分流已下线）。
//   · 关闭：点遮罩 / 点「取消」/ 按 Esc；打开时焦点进弹层（aria-modal）。
// 源码级的钉在 tests/unit/talkMode.test.ts 与 talkModePages.test.ts；这里兜真实交互。
// 视频库看完引导卡、音频页听完引导卡里的「和 Dr Minna 聊聊」要先把媒体播完才会出现，
// 接线由单测钉死（与同页主按钮共用同一个处理函数），这里不重复铺媒体夹具。

const CHOOSER_TITLE = '想怎么和 Dr Minna 聊聊？'

/** 打开首页分钟卡的「和 Dr Minna 聊聊」，等选择框出现并返回其根节点。 */
async function openFromHome(page: Page): Promise<ReturnType<Page['getByTestId']>> {
  const talk = page.locator('.home-hero .talk-button')
  await expect(talk).toBeVisible({ timeout: 20_000 })
  await talk.click()
  const chooser = page.getByTestId('talk-mode-chooser')
  await expect(chooser).toBeVisible()
  return chooser
}

test.describe('talk-mode chooser · desktop 1440', () => {
  test.use({ viewport: { width: 1440, height: 900 } })

  test('home talk button opens the chooser (no auto-routing); 语音对话 → /parent/voice', async ({
    page,
    request,
  }) => {
    const { token } = await createConsentedParent(request)
    await setParentToken(page, token)
    await page.goto('/parent')
    const chooser = await openFromHome(page)

    // 弹出选择框时人还停在首页——不再按分钟数自动分流。
    await expect(page).toHaveURL(/\/parent$/)
    const dialog = page.getByRole('dialog', { name: CHOOSER_TITLE })
    await expect(dialog).toBeVisible()
    await expect(dialog).toHaveAttribute('aria-modal', 'true')
    // 打开时焦点进弹层。
    await expect(dialog).toBeFocused()
    // 两个选项 + 取消；新账号有分钟，数字人不置灰、不出现「已用完」。
    await expect(page.getByTestId('talk-mode-avatar')).toBeEnabled()
    await expect(page.getByTestId('talk-mode-voice')).toBeEnabled()
    await expect(page.getByTestId('talk-mode-cancel')).toHaveText('取消')
    await expect(chooser).not.toContainText('本月面对面分钟已用完')

    await page.getByTestId('talk-mode-voice').click()
    await expect(page).toHaveURL(/\/parent\/voice$/)
    await expect(chooser).toHaveCount(0)

    await cleanupParent(request, token)
  })

  test('数字人视频通话 → /parent/call-prep', async ({ page, request }) => {
    const { token } = await createConsentedParent(request)
    await setParentToken(page, token)
    await page.goto('/parent')
    await openFromHome(page)

    await page.getByTestId('talk-mode-avatar').click()
    await expect(page).toHaveURL(/\/parent\/call-prep$/)
    await expect(page.getByRole('heading', { name: '和 Minna 视频通话' })).toBeVisible()

    await cleanupParent(request, token)
  })

  test('Esc closes the chooser, stays on the page, and focus returns to the talk button', async ({
    page,
    request,
  }) => {
    const { token } = await createConsentedParent(request)
    await setParentToken(page, token)
    await page.goto('/parent')
    const chooser = await openFromHome(page)

    await page.keyboard.press('Escape')
    await expect(chooser).toHaveCount(0)
    await expect(page).toHaveURL(/\/parent$/)
    await expect(page.locator('.home-hero .talk-button')).toBeFocused()

    await cleanupParent(request, token)
  })

  test('clicking the veil closes the chooser', async ({ page, request }) => {
    const { token } = await createConsentedParent(request)
    await setParentToken(page, token)
    await page.goto('/parent')
    const chooser = await openFromHome(page)

    // 左上角远离居中卡片：落在遮罩上。
    await page.mouse.click(8, 8)
    await expect(chooser).toHaveCount(0)
    await expect(page).toHaveURL(/\/parent$/)

    await cleanupParent(request, token)
  })

  test('the 取消 button closes the chooser', async ({ page, request }) => {
    const { token } = await createConsentedParent(request)
    await setParentToken(page, token)
    await page.goto('/parent')
    const chooser = await openFromHome(page)

    await page.getByTestId('talk-mode-cancel').click()
    await expect(chooser).toHaveCount(0)
    await expect(page).toHaveURL(/\/parent$/)

    await cleanupParent(request, token)
  })

  test('minutes used up: the chooser still opens, 数字人视频通话 is disabled with the reason, 语音对话 still works', async ({
    page,
    request,
  }) => {
    const { token } = await createConsentedParent(request)
    await drainBalance(request, token)
    await setParentToken(page, token)
    await page.goto('/parent')
    const chooser = await openFromHome(page)

    // 0 分钟不再自动转去语音页：选择框照常出现，数字人置灰并写明原因。
    await expect(page).toHaveURL(/\/parent$/)
    await expect(page.getByTestId('talk-mode-avatar')).toBeDisabled()
    await expect(chooser).toContainText('本月面对面分钟已用完')
    await expect(page.getByTestId('talk-mode-voice')).toBeEnabled()

    await page.getByTestId('talk-mode-voice').click()
    await expect(page).toHaveURL(/\/parent\/voice$/)

    await cleanupParent(request, token)
  })

  test('library / my plan / audio: their 「和 Dr Minna 聊聊」 buttons open the same chooser', async ({
    page,
    request,
  }) => {
    const { token } = await createConsentedParent(request)
    await setParentToken(page, token)

    // 视频库提示卡主按钮（d12/m08）。
    await page.goto('/parent/library?category=emotion_behavior')
    await expect(page.locator('.theater .talk-button')).toBeVisible({ timeout: 20_000 })
    await page.locator('.theater .talk-button').click()
    await expect(page.getByRole('dialog', { name: CHOOSER_TITLE })).toBeVisible()
    await page.keyboard.press('Escape')
    await expect(page.getByTestId('talk-mode-chooser')).toHaveCount(0)
    await expect(page).toHaveURL(/\/parent\/library/)

    // 「我的计划」人像卡主按钮（d16/m12）。
    await page.goto('/parent/plan')
    await expect(page.locator('.portrait-card .chat-cta')).toBeVisible({ timeout: 20_000 })
    await page.locator('.portrait-card .chat-cta').click()
    await expect(page.getByRole('dialog', { name: CHOOSER_TITLE })).toBeVisible()
    await page.keyboard.press('Escape')
    await expect(page.getByTestId('talk-mode-chooser')).toHaveCount(0)
    await expect(page).toHaveURL(/\/parent\/plan$/)

    // 「给疲惫的你」底部 quota 条按钮（d13/m09）。
    await page.goto('/parent/audio')
    await expect(page.locator('.quota-bar .chat-cta')).toBeVisible({ timeout: 20_000 })
    await page.locator('.quota-bar .chat-cta').click()
    await expect(page.getByRole('dialog', { name: CHOOSER_TITLE })).toBeVisible()
    await page.getByTestId('talk-mode-cancel').click()
    await expect(page.getByTestId('talk-mode-chooser')).toHaveCount(0)
    await expect(page).toHaveURL(/\/parent\/audio$/)

    await cleanupParent(request, token)
  })
})

test.describe('talk-mode chooser · mobile 390 (m01)', () => {
  test.use({ viewport: { width: 390, height: 844 } })

  test('the chooser is a centered card that fits 390px; 语音对话 → /parent/voice', async ({
    page,
    request,
  }) => {
    const { token } = await createConsentedParent(request)
    await setParentToken(page, token)
    await page.goto('/parent')
    const chooser = await openFromHome(page)

    const dialog = page.getByRole('dialog', { name: CHOOSER_TITLE })
    await expect(dialog).toBeVisible()
    await expect(dialog).toBeFocused()
    // 整页（含弹层）不横向溢出。
    const scrollWidth = await page.evaluate(() => document.documentElement.scrollWidth)
    expect(scrollWidth).toBeLessThanOrEqual(390)

    await page.getByTestId('talk-mode-voice').click()
    await expect(page).toHaveURL(/\/parent\/voice$/)
    await expect(chooser).toHaveCount(0)

    await cleanupParent(request, token)
  })
})
