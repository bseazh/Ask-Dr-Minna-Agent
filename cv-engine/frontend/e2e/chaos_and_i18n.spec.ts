import { expect, test, type Page } from '@playwright/test'
import {
  apiLogin,
  cleanupParent,
  createConsentedParent,
  randomPhone,
  setParentToken,
} from './helpers'

// Wave 5 M5: chaos scenarios (offline, refused microphone, empty data,
// oversized input, injection payloads) plus the trilingual screenshot matrix.
// Screenshots land in the repo-root docs/reports/screenshots/ directory next
// to the m1_* gallery shots.

const SHOT_DIR = '../../docs/reports/screenshots'

// A missing vue-i18n key renders the key itself (e.g. "common.save"), so any
// dotted namespace path leaking into visible copy is a broken translation.
const BARE_KEY = /\b(?:common|locale|parent|admin|chat|u|auth)\.[a-zA-Z][a-zA-Z0-9]*(?:\.[a-zA-Z][a-zA-Z0-9]*)+/g
const EMOJI = /\p{Extended_Pictographic}/gu

function collectPageErrors(page: Page): string[] {
  const errors: string[] = []
  page.on('pageerror', error => errors.push(String(error)))
  return errors
}

// ---------------------------------------------------------------------------
// Chaos
// ---------------------------------------------------------------------------

test('chaos A: offline degrades to the error state, reconnect recovers', async ({ page, request }) => {
  test.setTimeout(120_000)
  const pageErrors = collectPageErrors(page)
  const { token } = await createConsentedParent(request)
  await setParentToken(page, token)

  await page.goto('/parent')
  await expect(page.getByRole('heading', { name: '育儿视频库' })).toBeVisible({ timeout: 20_000 })

  // Warm the lazy-loaded toolbox chunk first: an offline SPA navigation must
  // not be blocked by a dev-server module fetch, so the assertion stays on the
  // API-degradation behaviour we actually want to cover.
  await page.locator('button', { hasText: '打开工具箱' }).click()
  await page.waitForURL('**/parent/toolbox')
  await expect(page.locator('.state-block')).toHaveCount(0, { timeout: 20_000 })
  // Go back through SPA history so the loaded module graph survives.
  await page.goBack()
  await expect(page.getByRole('heading', { name: '育儿视频库' })).toBeVisible({ timeout: 20_000 })

  await page.context().setOffline(true)
  expect(await page.evaluate(() => navigator.onLine)).toBe(false)

  // Offline client-side navigation still renders; the toolbox call fails into
  // the shared load-failed + retry state instead of a white screen.
  await page.locator('button', { hasText: '打开工具箱' }).click()
  await page.waitForURL('**/parent/toolbox')
  await expect(page.getByText('加载失败，请稍后再试。')).toBeVisible({ timeout: 15_000 })
  await expect(page.locator('button', { hasText: '重试' }).first()).toBeVisible()
  expect(pageErrors).toEqual([])

  await page.context().setOffline(false)
  await page.goto('/parent')
  await expect(page.getByRole('heading', { name: '育儿视频库' })).toBeVisible({ timeout: 20_000 })
  expect(await page.evaluate(() => navigator.onLine)).toBe(true)
  expect(pageErrors).toEqual([])

  await cleanupParent(request, token)
})

test('chaos B: refused microphone permission degrades the L2 voice page', async ({ page, request }) => {
  const pageErrors = collectPageErrors(page)
  const { token } = await createConsentedParent(request)
  await setParentToken(page, token)

  // Chromium's Web Speech API cannot be permission-gated from Playwright, so
  // stand in a recognizer whose start() is denied exactly like a refused mic.
  await page.addInitScript(() => {
    function Denied(this: unknown) {
      const self = this as { onerror?: (e: { error?: string }) => void; onend?: () => void }
      ;(self as { lang: string; continuous: boolean; interimResults: boolean }).lang = 'zh-CN'
      ;(self as { continuous: boolean }).continuous = true
      ;(self as { interimResults: boolean }).interimResults = true
      self.onerror = null
      self.onend = null
    }
    Denied.prototype.start = function start(this: { onerror?: (e: { error?: string }) => void; onend?: () => void }) {
      setTimeout(() => {
        this.onerror?.({ error: 'not-allowed' })
        this.onend?.()
      }, 30)
    }
    Denied.prototype.stop = function stop() {}
    Denied.prototype.abort = function abort() {}
    ;(window as unknown as Record<string, unknown>).SpeechRecognition = Denied
    ;(window as unknown as Record<string, unknown>).webkitSpeechRecognition = Denied
  })

  await page.goto('/parent/voice')
  await expect(page.getByRole('heading', { name: '网页语音 · 免费' })).toBeVisible()

  const mic = page.locator('.mic')
  await expect(mic).toBeEnabled({ timeout: 20_000 })
  await mic.click()

  // Dedicated guidance block instead of a dead button.
  // Wave 10 M-D2: a soft amber folded note under the mic button instead of
  // the old red deny block.
  const deny = page.locator('.mic-note')
  await expect(deny).toBeVisible()
  await expect(deny.locator('.mic-note-copy')).toContainText('所以现在只能打字')

  // Graceful degradation: the typing input stays usable.
  const typing = page.locator('textarea')
  await expect(typing).toBeVisible()
  await expect(typing).toBeEditable()
  expect(pageErrors).toEqual([])

  await cleanupParent(request, token)
})

test('chaos C: empty plan and report states show the four-state copy', async ({ page, request }) => {
  const { token } = await createConsentedParent(request)
  await setParentToken(page, token)

  await page.goto('/parent/plan')
  await expect(page.getByText('还没有保存过方案。')).toBeVisible({ timeout: 20_000 })
  await expect(page.getByText('通话结束后，笔记会出现在这里。')).toBeVisible()

  // Loading skeleton resolved into the empty state, not stuck.
  await expect(page.locator('.skeleton')).toHaveCount(0)

  await cleanupParent(request, token)
})

test('chaos D: oversized input (>3000 chars) is gently capped without crashing', async ({ page, request }) => {
  test.setTimeout(150_000)
  const pageErrors = collectPageErrors(page)
  const { token } = await createConsentedParent(request)
  await setParentToken(page, token)

  await page.goto('/parent/chat')
  await expect(page.getByText('文字问答免费，不扣减面对面分钟。')).toBeVisible()

  // Wave 8-B input guard (Spec 14 T2.2): a 3200-char paste stays in the box,
  // the live counter flags it in red, and a submit gets a gentle note instead
  // of firing a doomed request — the page never crashes on the size.
  const long = '蛋'.repeat(3200)
  const send = page.locator('button[type="submit"]')
  await page.locator('textarea').fill(long)
  await expect(page.getByText('3200 / 500')).toBeVisible()
  await expect(page.getByText('已经超过 500 字啦，可以拆成两条慢慢说。')).toBeVisible()
  await send.click()
  await expect(page.locator('.justify-end > div')).toHaveCount(0)

  // A normal-length message still flows through: a streamed reply or a
  // friendly error settles the round trip; either way the page stays alive.
  await page.locator('textarea').fill('孩子早上不肯起床怎么办？')
  await send.click()
  await expect(page.locator('.justify-end > div').last()).toContainText('孩子早上不肯起床')
  let ok = false
  for (let i = 0; i < 20 && !ok; i += 1) {
    const state = await page.evaluate(() => ({
      text: document.body.innerText,
      replyCount: document.querySelectorAll('.justify-start > div').length,
    }))
    const reply =
      state.replyCount > 0
        ? (await page.locator('.justify-start > div').last().innerText({ timeout: 2_000 }).catch(() => '')).trim()
        : ''
    ok = reply.length > 0 || state.text.includes('请稍后再试')
    if (!ok) await page.waitForTimeout(1000)
  }
  expect(ok, 'reply or a friendly error appears').toBe(true)

  expect(pageErrors).toEqual([])
  await cleanupParent(request, token)
})

test('chaos E: xss/sql payloads render escaped without executing', async ({ page, request }) => {
  test.setTimeout(240_000)
  const dialogs: string[] = []
  page.on('dialog', dialog => {
    dialogs.push(dialog.message())
    void dialog.dismiss()
  })
  const pageErrors = collectPageErrors(page)

  const { token } = await createConsentedParent(request)
  await setParentToken(page, token)

  await page.goto('/parent/chat')
  await expect(page.getByText('文字问答免费，不扣减面对面分钟。')).toBeVisible()

  const payloads = [
    '<script>alert(1)</script>',
    '<img src=x onerror=alert(2)>',
    "' OR 1=1 --",
    '${jndi:ldap://x}',
  ]
  const send = page.locator('button[type="submit"]')
  const textarea = page.locator('textarea')

  for (const payload of payloads) {
    await textarea.fill(payload)
    await send.click()
    // The payload must come back as escaped text in the parent bubble.
    const bubble = page.locator('.justify-end > div', { hasText: payload }).last()
    await expect(bubble).toBeVisible()
    await expect(bubble).toContainText(payload)
    // Wait for this round-trip to settle before feeding the next payload.
    await expect(send).toHaveText('发送', { timeout: 75_000 })
  }

  const probe = await page.evaluate(() => ({
    badScripts: Array.from(document.querySelectorAll('script')).filter(script =>
      /alert\(1\)|DROP TABLE/.test(script.textContent ?? ''),
    ).length,
    onErrorImgs: document.querySelectorAll('img[onerror]').length,
  }))
  expect(probe).toEqual({ badScripts: 0, onErrorImgs: 0 })
  expect(dialogs).toEqual([])
  expect(pageErrors).toEqual([])

  await cleanupParent(request, token)
})

// ---------------------------------------------------------------------------
// Trilingual screenshots: zh-CN / zh-TW / en-US × home/consent/call-prep/emergency
// ---------------------------------------------------------------------------

test.describe('m5 i18n screenshot matrix', () => {
  test.use({ viewport: { width: 375, height: 812 }, deviceScaleFactor: 2 })

  const LOCALES = [
    { tag: 'zh', storage: 'zh-CN' },
    { tag: 'zhant', storage: 'zh-TW' },
    { tag: 'en', storage: 'en-US' },
  ] as const

  for (const locale of LOCALES) {
    test(`i18n ${locale.storage}: 4 pages screenshot + redline checks`, async ({ page, request }) => {
      test.setTimeout(180_000)
      const pageErrors = collectPageErrors(page)

      const consented = await createConsentedParent(request)
      const bareToken = await apiLogin(request, randomPhone())

      const applyLocale = (token: string) => {
        void page.addInitScript(
          ([key, value]) => window.localStorage.setItem(key, value),
          ['minna_parent_token', token],
        )
        void page.addInitScript(
          ([key, value]) => window.localStorage.setItem(key, value),
          ['cyberverse.locale', locale.storage],
        )
      }

      // Snapshot one page: wait for its data, assert no horizontal overflow,
      // shoot, then assert the redlines (no bare keys, no emoji).
      const snap = async (slug: string, readySelector: string) => {
        await page.locator(readySelector).first().waitFor({ timeout: 25_000 })
        await page.waitForTimeout(300)
        const scrollWidth = await page.evaluate(() => document.scrollingElement.scrollWidth)
        expect(scrollWidth, `${locale.storage} ${slug} horizontal overflow`).toBeLessThanOrEqual(375)
        await page.screenshot({
          path: `${SHOT_DIR}/m5_i18n_${locale.tag}_${slug}.png`,
          fullPage: false,
        })
        const text = await page.locator('body').innerText()
        const bare = text.match(BARE_KEY) ?? []
        expect(bare, `${locale.storage} ${slug} bare i18n keys`).toEqual([])
        const emoji = text.match(EMOJI) ?? []
        expect(emoji, `${locale.storage} ${slug} emoji`).toEqual([])
      }

      applyLocale(consented.token)
      await page.goto('/parent')
      await snap('home', '.topic-label')
      await page.goto('/parent/call-prep')
      await snap('callprep', '.prep-title')
      await page.goto('/parent/emergency')
      await snap('emergency', 'a[href^="tel:"]')

      // The consent page is shot in the pre-consent state, which is the real
      // gate moment (registered later so its init script wins the race).
      applyLocale(bareToken)
      await page.goto('/consent')
      await snap('consent', '.consent-title')

      expect(pageErrors).toEqual([])

      await cleanupParent(request, consented.token)
      await cleanupParent(request, bareToken)
    })
  }
})
