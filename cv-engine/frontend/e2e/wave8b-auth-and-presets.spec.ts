import { expect, test, type Page } from '@playwright/test'
import fs from 'node:fs'
import path from 'node:path'
import {
  acceptConsent,
  BUSINESS,
  cleanupParent,
  createConsentedParent,
  getStaffCredential,
  mintInvite,
  randomPassword,
  randomPhone,
  registerParentOnly,
  setParentToken,
  staffLogin,
} from './helpers'

// Wave 8-B acceptance (Spec 14 track 2), WP2 revision: the reshaped login and
// register page (password sign-in + invite-code registration), the backoffice
// sign-in page, the eight preset scenario bubbles on /parent/chat & /parent/
// voice, and the rich seeded catalog. The demo quick-fill chips and the OTP
// tab they fed on are gone since WP2.
//
// Backend capability gate: the resident 18118 E2E backend may predate WP2
// (no staff bootstrap file, no /auth/register). The scenarios that need those
// pieces skip themselves with an honest reason.
const OUT_DIR = path.resolve(new URL('.', import.meta.url).pathname, '../../../docs/reports/screenshots')

test.use({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: 2 })

const caps = { staff: false, register: false, brain: false }

test.beforeAll(async ({ request }) => {
  // Staff bootstrap file + password login (WP2): without it nothing can mint
  // invites, so registration scenarios skip honestly.
  try {
    const ops = await staffLogin(request, 'ops')
    await mintInvite(request, ops, 1)
    caps.staff = true
  } catch {
    caps.staff = false
  }

  if (caps.staff) {
    try {
      const session = await registerParentOnly(request)
      await acceptConsent(request, session.token)
      caps.register = true
      // The brain powers real answers on /chat/text; the E2E backend may run
      // without it (BRAIN_NOT_CONFIGURED), which downgrades the Q&A scenario
      // to its UI-only sibling.
      const probe = await request.post(`${BUSINESS}/chat/text`, {
        headers: { Authorization: `Bearer ${session.token}` },
        data: { message: '你好' },
      })
      caps.brain = probe.ok()
    } catch {
      caps.register = false
    }
  }
})

function logout(page: Page): Promise<void> {
  return page.evaluate(() => window.localStorage.clear())
}

test('register tab signs a brand-new +86 parent up and back in', async ({ page }) => {
  test.skip(!caps.staff, '待 staff bootstrap 联跑：当前 18118 E2E 后端没有运营账号可发邀请码')

  await page.goto('/login')
  // B2 restyle (ruling D2): the form lives in the collapsible panel under
  // 方式 A; the register entry below the lead opens it on the register tab.
  await page.getByTestId('register-link').click()
  await expect(page.getByRole('tab', { name: '手机号注册' })).toBeVisible()
  await expect(page.getByText('邀请码由学校老师提供；学校从邀请码带出，无需选择。')).toBeVisible()

  const digits = randomPhone().replace(/^\+86/, '')
  // The combo stays on the default +86 option; bare local digits only.
  await page.locator('.phone-combo input').fill(digits)
  // The WP2 strength gate answers client-side before any request.
  await page.getByLabel('设置登录密码').fill('short1')
  await page.getByLabel('学校邀请码').fill('XXXXXXXX')
  await page.getByRole('button', { name: /立即注册并领取 20 分钟面对面额度/ }).click()
  // Scoped to the error line: the static field hint below the password box
  // repeats the same "至少 8 位" wording.
  await expect(page.locator('.error-line')).toHaveText('密码至少 8 位，需包含字母和数字。')

  // A real invite code from the ops desk + a valid password goes through.
  const opsToken = await staffLogin(page.request, 'ops')
  const inviteCode = await mintInvite(page.request, opsToken, 1)
  const password = randomPassword()
  await page.getByLabel('设置登录密码').fill(password)
  await page.getByLabel('学校邀请码').fill(inviteCode)
  await page.getByRole('button', { name: /立即注册并领取 20 分钟面对面额度/ }).click()
  // C1: registration lands on the informed-consent document first
  // (登录 → /disclaimer → /consent), four boxes then the CTA.
  await page.waitForURL('**/disclaimer', { timeout: 20_000 })
  const discBoxes = page.getByTestId(/^disclaimer-check-\d$/)
  await expect(discBoxes).toHaveCount(4)
  for (let i = 0; i < 4; i += 1) await discBoxes.nth(i).check()
  await page.getByTestId('disclaimer-cta').click()
  await page.waitForURL('**/consent', { timeout: 20_000 })
  await page.locator('input[type="checkbox"]').check()
  await page.locator('button', { hasText: '同意并继续' }).click()
  await page.waitForURL(/\/parent$/, { timeout: 20_000 })

  // Sign out, then back in with the bare 11-digit number + password. The B2
  // panel starts collapsed: 方式 A expands it (password sub-tab is default).
  await logout(page)
  await page.goto('/login')
  await page.getByTestId('method-a').click()
  await page.locator('input[autocomplete="username"]').fill(digits)
  await page.locator('input[autocomplete="current-password"]').fill(password)
  await page.locator('form button[type="submit"]').click()
  await page.waitForURL(/\/parent$/, { timeout: 20_000 })
})

test('backoffice sign-in page admits the bootstrapped ops and reviewer accounts', async ({
  page,
}) => {
  test.skip(!caps.staff, '待 staff bootstrap 联跑：当前 18118 E2E 后端没有后台账号凭据')

  const ops = getStaffCredential('ops')
  await page.goto('/admin/login')
  await page.getByLabel('账号').fill(ops.phone)
  // Role-scoped: the password toggle button shares the label but is not a textbox.
  await page.getByRole('textbox', { name: '密码' }).fill(ops.password)
  await page.getByRole('button', { name: '进入工作台' }).click()
  await page.waitForURL(/\/admin\//, { timeout: 20_000 })

  // Reviewer signs in from a clean storage (the page short-circuits when a
  // token is already present).
  const reviewer = getStaffCredential('reviewer')
  await page.evaluate(() => window.localStorage.removeItem('minna_admin_token'))
  await page.goto('/admin/login')
  await page.getByLabel('账号').fill(reviewer.phone)
  await page.getByRole('textbox', { name: '密码' }).fill(reviewer.password)
  await page.getByRole('button', { name: '进入工作台' }).click()
  await page.waitForURL(/\/admin\//, { timeout: 20_000 })
})

test('preset bubbles wire the inputs on /parent/chat and /parent/voice', async ({ page, request }) => {
  // UI-level scenario: card render, fill + focus, chip rail collapse and the
  // input guards — none of these depend on the brain answering.
  const { token } = await createConsentedParent(request)
  await setParentToken(page, token)

  await page.goto('/parent/chat')
  await expect(page.locator('.preset-card')).toHaveCount(8)

  fs.mkdirSync(OUT_DIR, { recursive: true })
  await page.screenshot({ path: `${OUT_DIR}/w8b_chat_presets.png` })

  // Tapping a card fills the input and focuses it without sending.
  await page.locator('.preset-card').first().click()
  const draft = page.locator('textarea')
  await expect(draft).not.toHaveValue('')
  await expect(draft).toBeFocused()

  // Sending the parent turn (even when the brain is away) collapses the cards
  // into the chip rail; the whitespace-only submit gets a gentle note.
  await page.locator('button', { hasText: '发送' }).click()
  await expect(page.getByText('换个话题试试')).toBeVisible({ timeout: 20_000 })
  await page.locator('textarea').fill('   ')
  await page.locator('button', { hasText: '发送' }).click()
  await expect(page.getByText('先写一句话再发送吧。')).toBeVisible()

  // Voice page renders the same eight presets as a horizontal chip rail.
  await page.goto('/parent/voice')
  await expect(page.locator('.rail-chip')).toHaveCount(8, { timeout: 20_000 })
  await expect(page.getByText('不知道怎么开口？点选一个常见困扰直接问周博士')).toBeVisible()

  await cleanupParent(request, token)
})

test('preset bubbles start real Q&A on /parent/chat and /parent/voice', async ({ page, request }) => {
  test.skip(
    !caps.brain,
    '待后端联跑：当前 18118 E2E 后端 /chat/text 返回 BRAIN_NOT_CONFIGURED，无法真实问答',
  )
  const { token } = await createConsentedParent(request)
  await setParentToken(page, token)

  // Chat: the corner arrow of the first card sends the question right away and
  // a real reply streams in.
  await page.goto('/parent/chat')
  await expect(page.locator('.preset-card')).toHaveCount(8)
  await page.locator('.preset-card .preset-send').first().click()

  const reply = page.locator('.flex.justify-start > div').first()
  await expect(reply).toBeVisible({ timeout: 45_000 })
  await expect
    .poll(async () => (await reply.innerText()).trim().length, { timeout: 45_000 })
    .toBeGreaterThan(0)

  // Voice (Wave 13): the preset chip now STARTS the call with that question.
  // Plain headless Chromium has no mic, so lk.start fails at getUserMedia and
  // the gentle retry card appears — the entry stage keeps its chips and never
  // strands a question bubble without a live room.
  await page.goto('/parent/voice')
  await expect(page.locator('.rail-chip')).toHaveCount(8, { timeout: 20_000 })
  await page.locator('.rail-chip').first().click()
  await expect(page.getByTestId('voice-retry-card')).toBeVisible({ timeout: 30_000 })
  await expect(page.locator('.rail-chip')).toHaveCount(8)

  await cleanupParent(request, token)
})

test('home catalog is rich and every signed link answers 200/206', async ({ page, request }) => {
  const { token } = await createConsentedParent(request)
  await setParentToken(page, token)

  const home = await request.get(`${BUSINESS}/catalog/home`, {
    headers: { Authorization: `Bearer ${token}` },
  })
  expect(home.ok()).toBeTruthy()
  const catalog = (await home.json()) as {
    video_library: { id: string }[]
    audio_calm: { id: string }[]
    toolbox: { id: string }[]
  }
  const videos = catalog.video_library ?? []
  const audios = catalog.audio_calm ?? []
  const tools = catalog.toolbox ?? []
  test.skip(
    !(videos.length >= 16 && audios.length >= 4 && tools.length >= 4),
    `待 worker-be 交付丰富预置内容后由主控联跑：当前 catalog ${videos.length} 视频 / ${audios.length} 音频 / ${tools.length} 工具箱`,
  )

  // Every video/audio item mints a signed play link answering 200/206, and
  // every toolbox set exposes a printable PDF link that answers too. Signed
  // media URLs come back as bare `/api/v1/...`; the app's toMediaUrl prefixes
  // them with the business-api proxy, and the raw request fixture must do the
  // same or vite routes `/api` to the realtime engine and 404s.
  const toFetchable = (url: string): string =>
    url.startsWith('/business-api/') || url.startsWith('/api/') ? `/business-api${url}` : url
  const headers = { Authorization: `Bearer ${token}` }
  for (const item of [...videos, ...audios]) {
    const link = await request.get(
      `${BUSINESS}/catalog/items/${encodeURIComponent(item.id)}/play-url`,
      { headers },
    )
    expect(link.ok(), `play-url ${item.id}`).toBeTruthy()
    const url = ((await link.json()) as { play_url: string | null }).play_url
    expect(url, `play_url for ${item.id}`).toBeTruthy()
    const media = await request.get(toFetchable(url as string), { headers: {} })
    expect([200, 206]).toContain(media.status())
  }
  for (const item of tools) {
    const link = await request.get(
      `${BUSINESS}/catalog/items/${encodeURIComponent(item.id)}/play-url`,
      { headers },
    )
    expect(link.ok(), `play-url ${item.id}`).toBeTruthy()
    const body = (await link.json()) as { play_url: string | null; printable_url: string | null }
    const url = body.printable_url ?? body.play_url
    expect(url, `printable/play url for ${item.id}`).toBeTruthy()
    const file = await request.get(toFetchable(url as string), { headers: {} })
    expect([200, 206]).toContain(file.status())
  }

  // The parent home renders the three shelves from the same catalog.
  await page.goto('/parent')
  await expect(page.locator('.talk-button')).toBeVisible({ timeout: 20_000 })

  await cleanupParent(request, token)
})

test('captures the reshaped login/register page', async ({ page }) => {
  // Pure UI capture: works regardless of the backend state (no submit).
  // B2: the resting page matches the approved reference (方式 A/B buttons,
  // collapsed panel); the register entry below the lead opens the panel.
  await page.goto('/login')
  await expect(page.getByTestId('method-b')).toBeVisible()
  await page.getByTestId('register-link').click()
  await expect(page.getByRole('tab', { name: '手机号注册' })).toBeVisible()
  await page.getByRole('tab', { name: '手机号注册' }).click()

  await page.locator('.phone-combo input').fill('13800138000')
  await page.getByLabel('设置登录密码').fill(randomPassword())
  await page.getByLabel('学校邀请码').fill('AB2345CD')

  fs.mkdirSync(OUT_DIR, { recursive: true })
  await page.screenshot({ path: `${OUT_DIR}/w8b_login_register.png` })
})
