import { expect, test, type Page } from '@playwright/test'
import fs from 'node:fs'
import path from 'node:path'
import { createConsentedParent, setAdminToken, setParentToken, staffLogin } from './helpers'

// Wave 10 acceptance (Spec 16 track 2): the six-module frontend reshape.
//  1. /parent home renders the cream ParentHeader (brand, nav, minutes badge,
//     language pills, account capsule) plus the quick-ask Dr Minna box
//  2. /parent/library renders the commercial course library (category rail,
//     16:9 theater player, course card grid)
//  3. /parent/voice renders the polished realtime stage (centered avatar
//     halo, free-realtime badge, two-state transcript pill, wrapped presets)
//  4. /parent/avatar-call/:id renders the immersive face-to-face call stage
//     (B4, d09/m06) with a synthesized launch state (layout proof: status
//     pill, minutes pill, three reference controls, caption bubble,
//     conversation overlay — the Baidu H5 iframe stays on its
//     connecting veil, exactly like a real cold start)
//  5. /admin/upload drives the real 4-stage pipeline on a tiny AV fixture and
//     screenshots the true transcript chars + reader + inline replay
//  6. the 375px mobile viewport shows the parent home top-to-bottom
// Screenshots land in docs/reports/screenshots/ as w10_*.png.
const OUT_DIR = path.resolve(new URL('.', import.meta.url).pathname, '../../../docs/reports/screenshots')
const FIXTURE_DIR = path.resolve(new URL('.', import.meta.url).pathname, 'fixtures')

test.use({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: 2 })

test('parent home: cream header with reference nav, minutes hero and sign-out pill', async ({
  page,
}) => {
  const { token } = await createConsentedParent(page.request)
  await setParentToken(page, token)
  await page.goto('/parent')

  // Header (A2): brand returns home, nav covers the reference destinations,
  // the 退出登录 outline pill + account capsule are visible (R3), and the
  // minutes badge is gone from the bar (R4).
  // 2026-12-25：顶栏的「给疲惫的你」「我的计划」先隐藏，可见导航由六项变四项
  // （路由与页面保留，见 10-shell.spec.ts）。
  await expect(page.locator('.ph-root')).toBeVisible()
  await expect(page.getByTestId('ph-minutes')).toHaveCount(0)
  await expect(page.getByTestId('ph-signout')).toBeVisible()
  await expect(page.getByTestId('ph-account')).toBeVisible()
  const navLinks = page.locator('.ph-nav-link')
  await expect(navLinks).toHaveCount(4)

  // B1 (D3): the quick-ask bar is gone — the eight fixed reference tiles and
  // the minutes hero remain the home's interactive surface.
  await expect(page.getByTestId('quick-ask-input')).toHaveCount(0)
  await expect(page.getByTestId('home-category-card').first()).toBeVisible({ timeout: 15_000 })
  await expect(page.getByTestId('home-category-card')).toHaveCount(8)
  await expect(page.locator('.home-hero .talk-button')).toBeVisible()

  await expect(page.getByTestId('site-footer')).toBeVisible()
  fs.mkdirSync(OUT_DIR, { recursive: true })
  await page.screenshot({ path: `${OUT_DIR}/w10_home_and_header.png` })
})

test('parent library: category rail, theater player and course card grid', async ({ page }) => {
  const { token } = await createConsentedParent(page.request)
  await setParentToken(page, token)
  await page.goto('/parent/library')

  await expect(page.getByTestId('library-theater')).toBeVisible()
  await expect(page.locator('.cat-rail .cat-pill').first()).toBeVisible()
  await expect(page.locator('.course-card').first()).toBeVisible()
  await expect(page.locator('.theater-meta')).toBeVisible()
  await expect(page.locator('.ask-button')).toBeVisible()

  fs.mkdirSync(OUT_DIR, { recursive: true })
  await page.screenshot({ path: `${OUT_DIR}/w10_video_course_library.png`, fullPage: true })
})

test('parent voice: centered halo avatar, free badge and two-state pill', async ({ page }) => {
  const { token } = await createConsentedParent(page.request)
  await setParentToken(page, token)
  await page.goto('/parent/voice')

  // No retry card before the parent ever taps the mic (Wave 12: failures
  // surface only after a deliberate tap, never on page load).
  await expect(page.getByTestId('voice-retry-card')).toHaveCount(0)
  await expect(page.getByTestId('voice-free-badge')).toBeVisible()
  await expect(page.getByTestId('voice-asr-toggle')).toBeVisible()
  await expect(page.getByTestId('voice-asr-toggle')).toHaveAttribute('aria-pressed', 'true')
  await expect(page.locator('.voice-halo')).toBeVisible()

  fs.mkdirSync(OUT_DIR, { recursive: true })
  await page.screenshot({ path: `${OUT_DIR}/w10_voice_realtime_polished.png` })
})

test('avatar call: cream stage with status pill, controls and conversation card', async ({ page }) => {
  const { token } = await createConsentedParent(page.request)
  await setParentToken(page, token)

  // Synthesize the launch state CallPrepPage would have stored: a Baidu
  // Xiling room whose iframe stays on the connecting veil, matching a real
  // cold start. Layout is the assertion, not the vendor render.
  const sessionId = `w10-layout-${Date.now()}`
  const launchState = {
    session_id: sessionId,
    character_id: 'char_w10_e2e',
    mode: 'standard',
    streaming_mode: 'direct',
    return_path: '/parent',
    avatar_enabled: true,
    idle_strategy: 'cached_video',
    baidu_xiling: {
      iframe_url: 'about:blank',
      origin: 'https://h5.xiling.baidu.com',
      figure_id: 'fig_e2e_layout',
      width: 1280,
      height: 720,
      audio_sample_rate: 16000,
      audio_max_pcm_bytes: 262144,
    },
  }
  await page.addInitScript(
    ([key, value]) => window.sessionStorage.setItem(key, value),
    [`cyberverse.session.launch.${sessionId}`, JSON.stringify(launchState)],
  )

  await page.goto(`/parent/avatar-call/${sessionId}`)
  await expect(page.getByTestId('avatar-call-page')).toBeVisible()
  await expect(page.getByTestId('avatar-call-status')).toContainText(/正在连接|欢迎词/)
  await expect(page.getByTestId('avatar-call-minutes')).toContainText(/\d{1,2}:\d{2}/)

  // B4 immersive chrome: no site header; the reference control row is exactly
  // 显示字幕 pill | big mic | 返回首页 pill (the pill keeps the hangup→小结
  // flow), and the caption bubble shows the approved idle copy.
  await expect(page.locator('header.ph-root')).toHaveCount(0)
  await expect(page.getByTestId('avatar-call-controls').locator('.ctl')).toHaveCount(3)
  await expect(page.getByTestId('avatar-call-captions')).toContainText('隐藏字幕')
  await expect(page.getByTestId('avatar-call-mic')).toBeVisible()
  await expect(page.getByTestId('avatar-call-end')).toContainText('返回首页')
  await expect(page.getByTestId('avatar-call-caption')).toContainText('我还在听，你可以接着说。')

  // The conversation overlay opens from the 对话记录 chip (log + composer).
  const chatToggle = page.getByTestId('avatar-call-chat-toggle')
  await expect(chatToggle).toContainText('展开对话记录')
  await chatToggle.click()
  await expect(page.getByTestId('avatar-call-chat')).toBeVisible()
  await expect(page.locator('.chat-form .chat-input')).toBeVisible()

  fs.mkdirSync(OUT_DIR, { recursive: true })
  await page.screenshot({ path: `${OUT_DIR}/w10_avatar_call_cream.png` })
})

test('admin upload: real AV intake drives the true transcript reader', async ({ page }) => {
  test.setTimeout(180_000)
  const token = await staffLogin(page.request, 'ops')
  await setAdminToken(page, token)
  await page.goto('/admin/upload')

  await expect(page.getByTestId('kb-panel')).toBeVisible()
  await page
    .getByTestId('kb-panel')
    .locator('.dropzone input[type="file"]')
    .setInputFiles(path.join(FIXTURE_DIR, 'w8_tiny_video.mp4'))
  await page.getByTestId('kb-panel').getByLabel('标题').fill(`W10 真实转写验收 ${Date.now() % 100000}`)
  await page.getByTestId('kb-panel').getByPlaceholder('例如：Dr Minna 官方教学包 2026').fill('E2E 内部测试授权 2026')
  await page.getByTestId('kb-panel').getByRole('button', { name: /上传并进入解析/ }).click()

  // True byte progress, then the transcript reader with the real ASR output
  // and the inline replay of the original video.
  await expect(page.locator('.transcript-box')).toBeVisible({ timeout: 120_000 })
  await expect(page.getByTestId('kb-panel').locator('video.preview-player')).toBeVisible({ timeout: 30_000 })

  // The retrieval probe hits the knowledge base and shows the whitelist badge.
  await page.getByRole('button', { name: /用这段内容立即试检索/ }).click()
  await page.getByTestId('upload-center-probe-input').fill('孩子半夜哭闹怎么办')
  await page.getByTestId('upload-center-probe-run').click()
  await expect(page.locator('.probe-box .search-meta')).toBeVisible({ timeout: 30_000 })

  fs.mkdirSync(OUT_DIR, { recursive: true })
  await page.screenshot({ path: `${OUT_DIR}/w10_admin_upload_real_asr.png`, fullPage: true })
})

test.describe('mobile 375', () => {
  test.use({ viewport: { width: 375, height: 812 }, deviceScaleFactor: 2 })

  test('mobile home: the full cream flow top to bottom', async ({ page }) => {
    const { token } = await createConsentedParent(page.request)
    await setParentToken(page, token)
    await page.goto('/parent')

    // R4 (A2): the minutes chip left the header — minutes live on the home
    // quota card / avatar-call pill / myplan line only.
    await expect(page.getByTestId('ph-minutes')).toHaveCount(0)
    // B1 (D3): no quick-ask bar on mobile either; the stacked reference flow
    // (photo card + minutes card + eight tiles) fills the page instead.
    await expect(page.getByTestId('quick-ask-input')).toHaveCount(0)
    await expect(page.getByTestId('home-category-card').first()).toBeVisible({ timeout: 15_000 })
    // D1 (A2): phone navigation is the hamburger drawer — the WP4 bottom tab
    // bar is gone, and the header shows wordmark + hamburger only (m01).
    await expect(page.locator('.ph-nav')).toBeHidden()
    await expect(page.getByTestId('parent-bottom-nav')).toHaveCount(0)
    const toggle = page.getByTestId('ph-drawer-toggle')
    await expect(toggle).toBeVisible()
    await toggle.click()
    const drawer = page.getByTestId('ph-drawer')
    await expect(drawer).toBeVisible()
    await expect(drawer).toContainText('认识 Dr Minna')
    // Opening the drawer locks body scroll (Review Focus 2).
    expect(await page.evaluate(() => getComputedStyle(document.body).overflow)).toBe('hidden')

    fs.mkdirSync(OUT_DIR, { recursive: true })
    await page.screenshot({ path: `${OUT_DIR}/w10_mobile_375_full.png`, fullPage: true })
  })
})
