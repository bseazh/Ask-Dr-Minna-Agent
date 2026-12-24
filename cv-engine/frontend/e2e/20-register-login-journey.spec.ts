import { expect, test, type Browser, type Page } from '@playwright/test'
import {
  acceptConsent,
  randomPassword,
  randomPhone,
  registerParentOnly,
  setAdminToken,
  staffLogin,
} from './helpers'

// WP2 step 12 (WP2.9): the register-login journey, flow.md J-ACC-01 (B1-B8)
// and J-ACC-02 (B9-B16) walked in the real UI — invite desk -> register form
// (invalid code, taken phone, success) -> consent -> home; then wrong
// passwords, the lockout state, and the ops reset that releases it (G-4).
// S1/S2 (the server-side validations) are reached through these real requests.
test.use({ viewport: { width: 375, height: 812 } })

const caps = { staff: false }

test.beforeAll(async ({ request }) => {
  try {
    await staffLogin(request, 'ops')
    caps.staff = true
  } catch {
    caps.staff = false
  }
})

/** Open the parent journey page (mobile) with a clean storage. */
async function parentPage(browser: Browser): Promise<Page> {
  const context = await browser.newContext({
    viewport: { width: 375, height: 812 },
    locale: 'zh-CN',
  })
  return context.newPage()
}

/** Ops workbench page (desktop) signed in with the bootstrapped ops account. */
async function opsPage(browser: Browser): Promise<Page> {
  const context = await browser.newContext({
    viewport: { width: 1280, height: 800 },
    locale: 'zh-CN',
  })
  const page = await context.newPage()
  await setAdminToken(page, await staffLogin(page.request, 'ops'))
  return page
}

function logout(page: Page): Promise<void> {
  return page.evaluate(() => window.localStorage.clear())
}

test('J-ACC-01: invite desk issues the code, the family registers and consents in', async ({
  browser,
  request,
}) => {
  test.skip(!caps.staff, '待 staff bootstrap 联跑：当前 18118 E2E 后端没有运营账号')

  // B1 · 学校线下发码 (N7 邀请管理): the ops desk generates the code in the
  // real admin UI and reads it off the fresh-code line. The school keeps ONE
  // active code, so every registration below must go through this very code —
  // minting another (e.g. the helpers' own invite) would retire it.
  const ops = await opsPage(browser)
  await ops.goto('/admin/invites')
  await expect(ops.getByText('生成在用邀请码')).toBeVisible({ timeout: 15_000 })
  await ops.getByLabel('名额数').fill('3')
  await ops.getByRole('button', { name: '生成邀请码' }).click()
  const freshLine = ops.getByText(/新邀请码：/)
  await expect(freshLine).toBeVisible({ timeout: 15_000 })
  const inviteCode = ((await freshLine.innerText()).match(/[A-Z2-9]{8}/) ?? [])[0]
  expect(inviteCode, 'fresh invite code on the desk').toBeTruthy()

  // An already-registered phone for the B6 branch, registered through the
  // desk-issued code (consumes 1 of 3 uses, keeps the code active).
  const takenPhone = randomPhone()
  const reg = await request.post('/business-api/api/v1/auth/register', {
    data: {
      phone: takenPhone.replace(/^\+86/, ''),
      country_code: '+86',
      password: randomPassword(),
      invite_code: inviteCode,
    },
  })
  expect(reg.ok(), 'B6 setup: taken phone registered via the desk code').toBeTruthy()

  const page = await parentPage(browser)
  // B2 · 点注册 (N1 -> N2): the register invite line (below the lead, B2
  // restyle) opens the panel on the register tab.
  await page.goto('/login')
  await page.getByTestId('register-link').click()
  await expect(page.getByRole('tab', { name: '手机号注册' })).toBeVisible()
  await expect(page.getByText('邀请码由学校老师提供；学校从邀请码带出，无需选择。')).toBeVisible()

  // B4 · 码无效或用完 (S1 -> N2E): a made-up code is rejected and the form
  // stays on N2 for another try.
  const password = randomPassword()
  const digits = randomPhone().replace(/^\+86/, '')
  await page.locator('.phone-combo input').fill(digits)
  await page.getByLabel('设置登录密码').fill(password)
  await page.getByLabel('学校邀请码').fill('ZZ9999ZZ')
  await page.getByRole('button', { name: /立即注册并领取 20 分钟面对面额度/ }).click()
  await expect(page.getByText('邀请码不对，请核对后重新输入。')).toBeVisible()
  await expect(page).toHaveURL(/\/login/)

  // B5 · 重新输入 (N2E -> N2) + B6 · 手机号已注册 (S1 -> N1 hint): with the
  // real code but the taken number, the answer points back to password login.
  await page.getByLabel('学校邀请码').fill(inviteCode)
  await page.locator('.phone-combo input').fill(takenPhone.replace(/^\+86/, ''))
  await page.getByRole('button', { name: /立即注册并领取 20 分钟面对面额度/ }).click()
  await expect(page.getByText('这个手机号已经注册过啦，可以直接用密码登录。')).toBeVisible()

  // B7 · 通过 | 建家长号 (S1 -> N3): fresh number + the desk-issued code.
  // C1: 注册成功先进「家长知情与确认书」（登录 → disclaimer → consent）。
  await page.locator('.phone-combo input').fill(digits)
  await page.getByRole('button', { name: /立即注册并领取 20 分钟面对面额度/ }).click()
  await page.waitForURL('**/disclaimer', { timeout: 20_000 })
  await expect(page.getByRole('heading', { name: '家长知情与确认书——AI育儿教育平台（试点）' })).toBeVisible()

  // C1 · 逐条勾选四项确认（全勾才能继续），进 consent 门。
  const discBoxes = page.getByTestId(/^disclaimer-check-\d$/)
  await expect(discBoxes).toHaveCount(4)
  for (let i = 0; i < 4; i += 1) await discBoxes.nth(i).check()
  await page.getByTestId('disclaimer-cta').click()
  await page.waitForURL('**/consent', { timeout: 20_000 })
  await expect(page.getByRole('heading', { name: '开始之前，请先读一读' })).toBeVisible()

  // B8 · 勾选并同意声明 (N3 -> N4): consent unlocks the parent home.
  await page.locator('input[type="checkbox"]').check()
  await page.locator('button', { hasText: '同意并继续' }).click()
  await page.waitForURL(/\/parent$/, { timeout: 20_000 })
  await expect(page.locator('.talk-button')).toBeVisible({ timeout: 15_000 })

  await ops.context().close()
  await page.context().close()
})

test('J-ACC-02: wrong passwords lock the account and the ops reset releases it', async ({
  browser,
  request,
}) => {
  test.skip(!caps.staff, '待 staff bootstrap 联跑：当前 18118 E2E 后端没有运营账号')

  // An existing parent with a known password, consented via the API (the
  // journey under test here is sign-in, not registration).
  const parent = await registerParentOnly(request)
  await acceptConsent(request, parent.token)
  const digits = parent.phone.replace(/^\+86/, '')

  const page = await parentPage(browser)
  // B9 · 提交登录 (N1 -> S2). B2 restyle: 方式 A expands the sign-in panel.
  await page.goto('/login')
  await page.getByTestId('method-a').click()
  await page.locator('input[autocomplete="username"]').fill(digits)

  // B11 · 密码错误 | 少于五次 (S2 -> N5): each wrong try answers politely and
  // stays on the login page.
  const wrong = randomPassword()
  for (let attempt = 0; attempt < 5; attempt++) {
    await page.locator('input[autocomplete="current-password"]').fill(wrong)
    await page.locator('form button[type="submit"]').click()
    await expect(page.getByText('手机号或密码不正确。')).toBeVisible({ timeout: 15_000 })
  }

  // B13 · 第六次失败 (S2 -> N5L): the sixth try is refused before the password
  // is even compared, and the page shows the lockout copy with the recovery
  // hint (N6, B14 · 等解锁或找回).
  await page.locator('input[autocomplete="current-password"]').fill(wrong)
  await page.locator('form button[type="submit"]').click()
  await expect(page.getByText('尝试次数太多，已临时锁定，请 10 分钟后再试。')).toBeVisible({
    timeout: 15_000,
  })
  await expect(page.getByText('忘记密码？联系学校老师或运营客服重置。')).toBeVisible()

  // B15 · 线下向学校求助 (N6 -> N8) + B16 · 核实身份后重置 (N8 -> N1): on the
  // ops desk the staff resets the password (no pre-filled default, real
  // prompt dialog) — and per G-4 the reset also clears the failure counter,
  // so the very next sign-in works while the lock would still be on.
  const ops = await opsPage(browser)
  await ops.goto('/admin/users')
  await ops.locator('input[type="search"]').fill(parent.userId)
  await ops.keyboard.press('Enter')
  const row = ops.locator('tbody tr', { hasText: parent.userId }).first()
  await expect(row).toBeVisible({ timeout: 15_000 })
  const newPassword = randomPassword()
  ops.once('dialog', dialog => dialog.accept(newPassword))
  await row.getByRole('button', { name: '重置密码' }).click()
  await expect(ops.getByText('密码已重置。')).toBeVisible({ timeout: 15_000 })

  // Back on N1: the fresh password signs in immediately.
  await logout(page)
  await page.goto('/login')
  await page.getByTestId('method-a').click()
  await page.locator('input[autocomplete="username"]').fill(digits)
  await page.locator('input[autocomplete="current-password"]').fill(newPassword)
  await page.locator('form button[type="submit"]').click()
  await page.waitForURL(/\/parent$/, { timeout: 20_000 })
  await expect(page.locator('.talk-button')).toBeVisible({ timeout: 15_000 })

  await ops.context().close()
  await page.context().close()
})
