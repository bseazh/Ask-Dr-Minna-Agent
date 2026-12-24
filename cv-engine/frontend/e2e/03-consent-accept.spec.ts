import { expect, test } from '@playwright/test'
import { BUSINESS, acceptConsent, cleanupParent, randomPhone, registerParentOnly, setParentToken } from './helpers'

// Scenario 3: accepting the disclaimer unblocks the business API.
test('accepting the consent unlocks business endpoints', async ({ page, request }) => {
  const phone = randomPhone()
  const { token } = await registerParentOnly(request, phone)
  await setParentToken(page, token)

  await page.goto('/consent')
  await expect(page.getByRole('heading', { name: '开始之前，请先读一读' })).toBeVisible()
  await page.locator('input[type="checkbox"]').check()
  await page.locator('button', { hasText: '同意并继续' }).click()
  await page.waitForURL('**/parent**', { timeout: 15_000 })

  const ledger = await request.get(`${BUSINESS}/ledger/me`, {
    headers: { Authorization: `Bearer ${token}` },
  })
  expect(ledger.ok()).toBeTruthy()
  const body = (await ledger.json()) as { remaining_seconds: number }
  expect(body.remaining_seconds).toBeGreaterThan(0)

  await cleanupParent(request, token)
})

test('consent page matches the reference (d08/m05): three cards, nickname input, verbatim copy', async ({ page, request }) => {
  // B3 (UI 对齐 2026-12-24): the page follows the approved reference —
  // no bilingual preamble, three icon cards with the exact d08/m05 copy,
  // the 「你希望 AI 分身怎么称呼你？」 input (optional, ≤12 chars) and the
  // checkbox line 「我已阅读并同意以上关于 AI 使用和隐私的说明。」.
  const { token } = await registerParentOnly(request)
  await setParentToken(page, token)

  await page.goto('/consent')
  await expect(page.getByRole('heading', { name: '开始之前，请先读一读' })).toBeVisible()
  // The bilingual preamble (summary_zh/summary_en blockquotes) is gone.
  await expect(page.locator('.summary-line')).toHaveCount(0)

  const cards = page.locator('.ref-card')
  await expect(cards).toHaveCount(3)
  const titles = ['关于 AI 分身', '关于你的资料', '关于称呼']
  const bodyFragments = [
    '不是 Dr Minna 本人。它的回答由人工智能生成',
    '只有获得授权的工作人员才能查看',
    '只需要说孩子的年龄和小名',
  ]
  for (let i = 0; i < 3; i += 1) {
    await expect(cards.nth(i).locator('.card-title')).toHaveText(titles[i])
    await expect(cards.nth(i).locator('.card-body')).toContainText(bodyFragments[i])
    // Reference icon assets (icon-ai-head / icon-shield-lock / icon-people).
    await expect(cards.nth(i).locator('img.card-icon')).toBeVisible()
  }

  // Nickname input: optional, capped at 12 chars.
  const nickname = page.getByLabel('你希望 AI 分身怎么称呼你？')
  await expect(nickname).toBeVisible()
  await expect(nickname).toHaveAttribute('maxlength', '12')

  // Verbatim checkbox line, and the submit stays disabled until it is ticked.
  await expect(page.getByText('我已阅读并同意以上关于 AI 使用和隐私的说明。')).toBeVisible()
  const submit = page.locator('button', { hasText: '同意并继续' })
  await expect(submit).toBeDisabled()
  await nickname.fill('小豆丁')
  await page.locator('input[type="checkbox"]').check()
  await expect(submit).toBeEnabled()
  await submit.click()
  await page.waitForURL('**/parent**', { timeout: 15_000 })

  // Full nickname chain: the accept stored it and /consent/latest hands it back.
  const latest = await request.get(`${BUSINESS}/consent/latest`, {
    headers: { Authorization: `Bearer ${token}` },
  })
  expect(latest.ok()).toBeTruthy()
  const latestBody = (await latest.json()) as { accepted: boolean; nickname: string | null }
  expect(latestBody.accepted).toBe(true)
  expect(latestBody.nickname).toBe('小豆丁')

  await cleanupParent(request, token)
})

test('already-consented parent visiting /consent sees the accepted card, not a blank page', async ({ page, request }) => {
  // B3 白屏修复 pin: after accepting (here via the API), a direct /consent
  // visit must render the 「你已同意，可以开始使用」 card — never a blank
  // page, never a redirect loop — and the CTA must land on /parent.
  const { token } = await registerParentOnly(request)
  await acceptConsent(request, token)
  await setParentToken(page, token)

  await page.goto('/consent')
  await expect(page.getByText('你已同意，可以开始使用')).toBeVisible({ timeout: 10_000 })
  // No form remnant: the agree checkbox and the submit button are gone.
  await expect(page.locator('input[type="checkbox"]')).toHaveCount(0)
  await expect(page.locator('button', { hasText: '同意并继续' })).toHaveCount(0)

  await page.locator('button', { hasText: '开始使用' }).click()
  await page.waitForURL('**/parent**', { timeout: 15_000 })
  // The home must stick (no CONSENT_REQUIRED bounce back to the gate).
  // B13: sampled watch over the FULL bounce window. Fix round 1 (review
  // Important): the first cut's expect.poll passed on sample #1 (waitForURL
  // already guarantees /parent at that instant), collapsing the window to
  // zero — so sample on a fixed 12 × 250ms loop instead and fail if ANY
  // sample catches a non-/parent pathname (the old 3s sleep, but observed).
  const bounced: string[] = []
  for (let i = 0; i < 12; i++) {
    await page.waitForTimeout(250)
    const url = page.url()
    if (!new URL(url).pathname.startsWith('/parent')) bounced.push(url)
  }
  expect(
    bounced,
    `home bounced back off /parent within the 3s window: ${bounced.join(' , ')}`,
  ).toEqual([])
  await expect(page.getByText('你已同意，可以开始使用')).toHaveCount(0)

  await cleanupParent(request, token)
})

test('H1 follows the active locale after the policy payload loads (en-US pin)', async ({ page, request }) => {
  // B3 fix round 1 (review Important): the first cut derived the H1 from
  // policy.title_zh once /consent/latest resolved, so en-US parents saw the
  // simplified-Chinese heading. With en-US active the H1 must be the EN
  // title — before AND after the policy has loaded (nickname input visible
  // proves the payload resolved).
  const { token } = await registerParentOnly(request)
  await setParentToken(page, token)
  await page.addInitScript(([k, v]) => localStorage.setItem(k, v), ['cyberverse.locale', 'en-US'])

  await page.goto('/consent')
  await expect(page.locator('.nick-input')).toBeVisible({ timeout: 15_000 })
  await expect(page.getByRole('heading', { name: 'Before we start, please read this' })).toBeVisible()
  await expect(page.getByRole('heading', { name: '开始之前，请先读一读' })).toHaveCount(0)

  await cleanupParent(request, token)
})

test('consent accept API also works headless without the UI', async ({ request }) => {
  const phone = randomPhone()
  const { token } = await registerParentOnly(request, phone)
  await acceptConsent(request, token)

  const home = await request.get(`${BUSINESS}/catalog/home`, {
    headers: { Authorization: `Bearer ${token}` },
  })
  expect(home.ok()).toBeTruthy()

  await cleanupParent(request, token)
})
