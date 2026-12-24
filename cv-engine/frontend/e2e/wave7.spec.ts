import { expect, test } from '@playwright/test'
import fs from 'node:fs'
import path from 'node:path'
import { createConsentedParent, setParentToken } from './helpers'

// Wave 7 acceptance (Spec 12 track 1): the six prototype-loop regressions.
//  1. "/" opens the parent home, never the CyberVerse landing page
//  2. signing in lands on /parent (not /parent/chat)
//  3. all eight category icons resolve + the talk button stays on one line
//  4. finishing a video opens the Dr Minna guide card with the exact copy
//  5. /parent/audio?item=<id> auto-expands and auto-plays that recording
//  6. ending the free voice session lands on /parent/call-summary with the
//     plan opt-in still unticked
// The media-backed tests (4, 5) play the seed rows (catalog/videos/
// emotion_01.mp4, catalog/audio/calm_01.mp3). The seeds are DB rows only, so
// each test installs the tiny bundled fixture onto the expected storage key
// before playing - the backend resolves storage keys per request, no restart
// needed. Paths stay local: E2E runs on the same machine as the backend.
const OUT_DIR = path.resolve(new URL('.', import.meta.url).pathname, '../../../docs/reports/screenshots')
const FIXTURE_DIR = path.resolve(new URL('.', import.meta.url).pathname, 'fixtures')
const STORAGE_ROOT = process.env.MINNA_STORAGE_LOCAL_DIR || '/tmp/minna_storage'

/** Install the tiny fixtures onto the seed storage keys (idempotent). */
function seedMediaFixtures(): void {
  fs.mkdirSync(path.join(STORAGE_ROOT, 'catalog', 'videos'), { recursive: true })
  fs.mkdirSync(path.join(STORAGE_ROOT, 'catalog', 'audio'), { recursive: true })
  fs.copyFileSync(
    path.join(FIXTURE_DIR, 'w7_tiny_video.mp4'),
    path.join(STORAGE_ROOT, 'catalog', 'videos', 'emotion_01.mp4'),
  )
  fs.copyFileSync(
    path.join(FIXTURE_DIR, 'w7_tiny_audio.mp3'),
    path.join(STORAGE_ROOT, 'catalog', 'audio', 'calm_01.mp3'),
  )
}

// Exact prototype copy (frontend-prototype/requirements Confirmed-decisions).
const LIBRARY_GUIDE_COPY =
  '看完这段视频，你有什么想聊的吗？如果你愿意，我们可以聊聊。你也可以再看看这个主题的其他视频。'
const EIGHT_CATEGORY_LABELS = [
  '情绪与行为',
  'ADHD 注意力问题',
  '自闭谱系',
  '学习困难',
  // B1：瓦片文案取 d02 逐字值（自带换行位），textContent 里保留 \n。
  '电子产品与\n游戏',
  '亲子关系',
  '学校问题',
  '青春期',
]

test.use({ viewport: { width: 375, height: 812 }, deviceScaleFactor: 2 })

test('root path redirects to the parent home', async ({ page, request }) => {
  const { token } = await createConsentedParent(request)
  await setParentToken(page, token)
  await page.goto('/')
  await page.waitForURL(/\/parent$/, { timeout: 15_000 })
  // No second hop to /parent/chat: the bare parent home is the landing spot.
  await expect(page).toHaveURL(/\/parent$/)
  await expect(page.locator('.talk-button')).toBeVisible({ timeout: 15_000 })
})

test('signing in lands an existing parent on /parent', async ({ page, request }) => {
  // WP2: sign-in is phone + password (the account came from invite-code
  // registration, which returns the generated password to the test).
  const { phone, password } = await createConsentedParent(request)

  await page.goto('/login')
  // B2 restyle (ruling D2): 方式 A expands the sign-in panel; the password
  // sub-tab is the default inside it.
  await page.getByTestId('method-a').click()
  await page.locator('input[autocomplete="username"]').fill(phone)
  await page.locator('input[autocomplete="current-password"]').fill(password)
  await page.locator('form button[type="submit"]').click()

  await page.waitForURL(/\/parent$/, { timeout: 15_000 })
  await expect(page.locator('.talk-button')).toBeVisible({ timeout: 15_000 })
})

test('eight category icons resolve and the talk button stays on one line', async ({
  page,
  request,
}) => {
  const { token } = await createConsentedParent(request)
  await setParentToken(page, token)
  await page.goto('/parent')
  await expect(page.locator('.topic-card').first()).toBeVisible({ timeout: 20_000 })

  // Every backend category must be present with a real icon — the WP4.2
  // brand PNG (img.topic-icon) or the SVG fallback (svg.topic-icon path) for
  // categories the brand set does not list yet. Extra uploaded items may pad
  // the grid; the eight fixed categories are what must always be covered.
  const cards = await page.locator('.topic-card').evaluateAll(elements =>
    elements.map(card => ({
      label: card.querySelector('.topic-label')?.textContent?.trim() ?? '',
      hasIcon: Boolean(card.querySelector('img.topic-icon, svg.topic-icon path')),
    })),
  )
  const labels = cards.map(card => card.label)
  for (const expected of EIGHT_CATEGORY_LABELS) {
    expect(labels, `category ${expected} rendered`).toContain(expected)
  }
  for (const card of cards) {
    expect(card.hasIcon, `icon for ${card.label}`).toBe(true)
  }

  // The primary button must render as a single nowrap line at 375px.
  const talk = await page.locator('.talk-button').evaluate(el => ({
    scrollWidth: el.scrollWidth,
    clientWidth: el.clientWidth,
    clientHeight: el.clientHeight,
  }))
  expect(talk.scrollWidth, 'talk button does not wrap').toBeLessThanOrEqual(talk.clientWidth)
  expect(talk.clientHeight, 'talk button is one text line').toBeLessThan(60)

  // A2: the home page's own footer is replaced by the global site footer
  // (d05/m02 copy), and billing/emergency stay reachable from the drawer
  // (constraint 7 — no orphan parent pages).
  const siteFooter = page.getByTestId('site-footer')
  await expect(siteFooter).toBeVisible()
  await expect(siteFooter).toContainText('遇到紧急情况，请马上拨打 999')
  await page.getByTestId('ph-drawer-toggle').click()
  const drawer = page.getByTestId('ph-drawer')
  await expect(drawer).toBeVisible()
  await expect(drawer).toContainText('分钟账单')
  await expect(drawer).toContainText('紧急求助')
  await page.keyboard.press('Escape')
  await expect(drawer).not.toBeVisible()

  fs.mkdirSync(OUT_DIR, { recursive: true })
  await page.screenshot({ path: `${OUT_DIR}/w7_home_mobile_final.png`, fullPage: true })
})

test('finishing a video opens the exact Dr Minna guide card', async ({ page, request }) => {
  seedMediaFixtures()
  const { token } = await createConsentedParent(request)
  await setParentToken(page, token)
  await page.goto('/parent/library?category=emotion_behavior')

  const row = page.locator('.course-card').first()
  await expect(row).toBeVisible({ timeout: 20_000 })
  await row.click()

  const video = page.locator('video.theater-player').first()
  await expect(video).toBeVisible({ timeout: 15_000 })
  await page.waitForFunction(
    () => {
      const v = document.querySelector('video')
      return !!v && v.readyState >= 1 && Number.isFinite(v.duration) && v.duration > 0
    },
    null,
    { timeout: 30_000 },
  )

  // Selecting the title auto-plays it (no second click needed).
  const playState = await video.evaluate(el => ({ paused: el.paused, current: el.currentTime }))
  expect(playState.paused, 'video auto-plays on selection').toBeFalsy()

  // Jump to the tail and let it finish naturally -> the @ended guide card.
  await video.evaluate(el => {
    el.muted = true
    el.currentTime = Math.max(0, el.duration - 0.2)
    void el.play()
  })
  const guide = page.locator('.guide-card')
  await expect(guide).toBeVisible({ timeout: 20_000 })
  await expect(guide.locator('.guide-copy')).toHaveText(LIBRARY_GUIDE_COPY)
  await expect(guide.locator('.guide-button', { hasText: '看同类其他视频' })).toBeVisible()
  await expect(guide.locator('.guide-button', { hasText: '和 Dr Minna 聊聊' })).toBeVisible()
  await expect(guide.locator('.guide-button', { hasText: '返回首页' })).toBeVisible()
})

test('audio page auto-expands the ?item= recording and guides after it ends', async ({
  page,
  request,
}) => {
  seedMediaFixtures()
  const { token } = await createConsentedParent(request)
  await setParentToken(page, token)

  await page.goto('/parent/audio?item=aud_01')

  // Auto-expanded: the audio element renders without clicking 听一听.
  const audio = page.locator('audio.player').first()
  await expect(audio).toBeVisible({ timeout: 20_000 })
  await page.waitForFunction(
    () => {
      const a = document.querySelector('audio')
      return !!a && a.readyState >= 1 && Number.isFinite(a.duration) && a.duration > 0
    },
    null,
    { timeout: 30_000 },
  )

  // Let the recording finish -> the same guide card closes the loop.
  await audio.evaluate(el => {
    el.currentTime = Math.max(0, el.duration - 0.2)
    void el.play()
  })
  const guide = page.locator('.guide-card')
  await expect(guide).toBeVisible({ timeout: 20_000 })
  await expect(guide.locator('.guide-button', { hasText: '听另一段录音' })).toBeVisible()
  await expect(guide.locator('.guide-button', { hasText: '和 Dr Minna 聊聊' })).toBeVisible()
  await expect(guide.locator('.guide-button', { hasText: '返回首页' })).toBeVisible()
})

test('ending the free voice session with no turns stays on the page (footer guarded)', async ({
  page,
  request,
}) => {
  // Wave 13: hangup now renders an in-page report card instead of the
  // call-summary route. With fewer than 2 transcript turns the footer button
  // stays disabled — the page never shows an empty summary.
  const { token } = await createConsentedParent(request)
  await setParentToken(page, token)

  await page.goto('/parent/voice')
  const mic = page.locator('button.mic')
  await expect(mic).toBeEnabled({ timeout: 20_000 })

  const footerBtn = page.locator('.voice-footer button').first()
  await expect(footerBtn).toBeDisabled()
  expect(page.url()).toContain('/parent/voice')
})
