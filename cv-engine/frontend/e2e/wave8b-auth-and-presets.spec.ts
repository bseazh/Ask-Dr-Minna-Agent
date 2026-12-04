import { expect, test, type Page } from '@playwright/test'
import fs from 'node:fs'
import path from 'node:path'
import { BUSINESS, cleanupParent, createConsentedParent, setParentToken } from './helpers'

// Wave 8-B acceptance (Spec 14 track 2): the reshaped 3-tab login/register
// page, the demo-account quick-fill chips (parent/vip + admin/reviewer), the
// eight preset scenario bubbles on /parent/chat & /parent/voice, and the rich
// seeded catalog (16 videos / 4 audios / 4 toolbox sets).
//
// Backend capability gate: the resident 18118 E2E backend may predate Wave
// 8-B (no /auth/register, no seeded default accounts, thin catalog). The
// scenarios that need those pieces skip themselves with an honest reason so
// the main controller can rerun them once worker-be lands — no backend code
// is patched from this track.
const OUT_DIR = path.resolve(new URL('.', import.meta.url).pathname, '../../../docs/reports/screenshots')

test.use({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: 2 })

const caps = { register: false, defaultAccounts: false, brain: false }

test.beforeAll(async ({ request }) => {
  // 404/501 means the endpoint does not exist yet; a 4xx contract error means
  // Wave 8-B auth is live.
  const reg = await request.post(`${BUSINESS}/auth/register`, {
    data: { phone: '1', country_code: '+86', password: 'x', otp_code: '123456' },
  })
  caps.register = reg.status() !== 404 && reg.status() !== 501

  const login = await request.post(`${BUSINESS}/auth/password/login`, {
    data: { account: 'parent', password: 'Minna2026!' },
  })
  caps.defaultAccounts = login.ok()

  // The brain powers real answers on /chat/text; the E2E backend may run
  // without it (BRAIN_NOT_CONFIGURED), which downgrades the Q&A scenario to
  // its UI-only sibling.
  const phone = '+8617' + Math.floor(Math.random() * 1_000_000_000).toString().padStart(9, '0')
  const sent = await request.post(`${BUSINESS}/auth/sms/send`, { data: { phone_e164: phone } })
  if (sent.ok()) {
    const verified = await request.post(`${BUSINESS}/auth/sms/verify`, {
      data: { phone_e164: phone, otp_code: '123456' },
    })
    if (verified.ok()) {
      const token = ((await verified.json()) as { access_token: string }).access_token
      await request.post(`${BUSINESS}/consent/accept`, {
        headers: { Authorization: `Bearer ${token}` },
        data: {},
      })
      const probe = await request.post(`${BUSINESS}/chat/text`, {
        headers: { Authorization: `Bearer ${token}` },
        data: { message: '你好' },
      })
      caps.brain = probe.ok()
    }
  }
})

async function randomMainlandDigits(): Promise<string> {
  // 11 digits starting with 1[3-9]; the prefix marks rows for cleanup.
  const tail = Math.floor(Math.random() * 1_000_000_000)
    .toString()
    .padStart(9, '0')
  return `17${tail}`
}

function logout(page: Page): Promise<void> {
  return page.evaluate(() => window.localStorage.clear())
}

test('quick-fill chips sign the demo parents straight into /parent', async ({ page }) => {
  test.skip(
    !caps.defaultAccounts,
    '待 worker-be 交付 4 组默认账号后由主控联跑：当前 18118 E2E 后端尚无 parent/vip 默认账号',
  )

  // Password tab is the default; the parent chip fills and signs in directly.
  await page.goto('/login')
  await expect(page.getByRole('tab', { name: '密码登录' })).toHaveAttribute('aria-selected', 'true')
  await page.getByRole('button', { name: /新家长体验号（parent）/ }).click()
  await page.waitForURL(/\/parent$/, { timeout: 20_000 })
  await expect(page.getByText(/本月面对面聊天还剩 20 分钟/)).toBeVisible({ timeout: 20_000 })

  // The vip chip lands the same home, and the seeded plan/report history shows
  // up under /parent/plan.
  await logout(page)
  await page.goto('/login')
  await page.getByRole('button', { name: /回访老家长号（vip/ }).click()
  await page.waitForURL(/\/parent$/, { timeout: 20_000 })
  await page.goto('/parent/plan')
  await expect(
    page.getByText('早上起床和孩子玩猜动物叫声小游戏').first(),
  ).toBeVisible({ timeout: 20_000 })
})

test('register tab signs a brand-new +86 parent up and back in', async ({ page }) => {
  test.skip(
    !caps.register,
    '待 worker-be 交付 POST /auth/register 后由主控联跑：当前 18118 E2E 后端为 Wave 8 代码（无注册端点）',
  )

  await page.goto('/login')
  await page.getByRole('tab', { name: '手机号注册' }).click()
  await expect(page.getByText('试点体验验证码：123456')).toBeVisible()

  const digits = await randomMainlandDigits()
  // The combo stays on the default +86 option; bare local digits only.
  await page.locator('.phone-combo input').fill(digits)
  await page.getByLabel('设置登录密码').fill('Minna2026!')
  await page.getByLabel('确认密码').fill('Minna2026!')
  // Mismatch feedback shows while typing, then clears once confirmed.
  await page.getByLabel('确认密码').fill('Minna2026?')
  await expect(page.getByText('两次输入的密码不一致，请再核对一下。')).toBeVisible()
  await page.getByLabel('确认密码').fill('Minna2026!')
  await page.getByRole('button', { name: '一键填入' }).click()
  await expect(page.locator('input[autocomplete="one-time-code"]')).toHaveValue('123456')

  await page.getByRole('button', { name: /立即注册并领取 20 分钟面对面额度/ }).click()
  await page.waitForURL('**/consent', { timeout: 20_000 })
  await page.locator('input[type="checkbox"]').check()
  await page.locator('button', { hasText: '同意并继续' }).click()
  await page.waitForURL(/\/parent$/, { timeout: 20_000 })
  await expect(page.getByText(/本月面对面聊天还剩 20 分钟/)).toBeVisible({ timeout: 20_000 })

  // Sign out, then back in with the bare 11-digit number + password.
  await logout(page)
  await page.goto('/login')
  await page.getByLabel('账号').fill(digits)
  // Role-scoped: the password toggle button shares the label but is not a textbox.
  await page.getByRole('textbox', { name: /密码/ }).fill('Minna2026!')
  await page.locator('form button[type="submit"]').click()
  await page.waitForURL(/\/parent$/, { timeout: 20_000 })
})

test('admin login quick-fill chips sign the ops and reviewer accounts in', async ({ page }) => {
  test.skip(
    !caps.defaultAccounts,
    '待 worker-be 交付 4 组默认账号后由主控联跑：当前 18118 E2E 后端尚无 admin/reviewer 默认账号',
  )

  await page.goto('/admin/login')
  await page.getByRole('button', { name: /运营上传号（admin）/ }).click()
  await page.waitForURL(/\/admin\//, { timeout: 20_000 })

  // Reviewer chip from a clean storage (the page short-circuits when a token
  // is already present).
  await page.evaluate(() => window.localStorage.removeItem('minna_admin_token'))
  await page.goto('/admin/login')
  await page.getByRole('button', { name: /独立审核号（reviewer）/ }).click()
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
  // Pure UI capture: works regardless of the backend Wave 8-B state.
  await page.goto('/login')
  await expect(page.getByRole('tab', { name: '手机号注册' })).toBeVisible()
  await page.getByRole('tab', { name: '手机号注册' }).click()

  await page.locator('.phone-combo input').fill('13800138000')
  await page.getByLabel('设置登录密码').fill('Minna2026!')
  await page.getByLabel('确认密码').fill('Minna2026!')
  await page.getByRole('button', { name: '一键填入' }).click()
  await expect(page.locator('input[autocomplete="one-time-code"]')).toHaveValue('123456')

  fs.mkdirSync(OUT_DIR, { recursive: true })
  await page.screenshot({ path: `${OUT_DIR}/w8b_login_register.png` })
})
