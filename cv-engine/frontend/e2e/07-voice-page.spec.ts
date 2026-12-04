import { chromium, expect, test } from '@playwright/test'
import { BUSINESS, cleanupParent, drainBalance, randomPhone, apiLogin, acceptConsent, setParentToken } from './helpers'

// Scenario 7: the free L2 web-voice page loads and states the remaining
// face-to-face seconds; for a drained account that line reads 0 and the page
// keeps stressing the L2 tier is free.
test('L2 voice page loads with the zero-balance notice', async ({ page, request }) => {
  const phone = randomPhone()
  const token = await apiLogin(request, phone)
  await acceptConsent(request, token)
  await drainBalance(request, token)

  const ledger = await request.get(`${BUSINESS}/ledger/me`, {
    headers: { Authorization: `Bearer ${token}` },
  })
  expect(((await ledger.json()) as { remaining_seconds: number }).remaining_seconds).toBe(0)

  await setParentToken(page, token)
  await page.goto('/parent/voice')

  await expect(page.getByRole('heading', { name: '网页语音 · 免费' })).toBeVisible()
  await expect(page.getByText('免费的网页语音，不扣减面对面分钟。')).toBeVisible()
  // Wave 11 renames the balance line to month-scoped minutes; a drained
  // account still reads an explicit 0.
  await expect(page.locator('.voice-balance')).toHaveText('本月面对面剩余约 0 分钟', {
    timeout: 15_000,
  })

  await cleanupParent(request, token)
})

// ---------------------------------------------------------------------------
// Wave 12 (Spec 17 FE-2): the three-language selector. Free to switch before
// a call; strictly locked (disabled + lock hint) while a call is live — and
// the session request must carry streaming_mode=livekit plus the chosen
// language.
// ---------------------------------------------------------------------------

test('language selector switches freely before the call', async ({ page, request }) => {
  const phone = randomPhone()
  const token = await apiLogin(request, phone)
  await acceptConsent(request, token)

  await setParentToken(page, token)
  await page.goto('/parent/voice')

  const switcher = page.getByTestId('voice-lang-switcher')
  await expect(switcher).toBeVisible({ timeout: 15_000 })

  // Default is 普通话; every option is enabled pre-call.
  await expect(page.getByTestId('voice-lang-option-zh-CN')).toHaveAttribute('aria-checked', 'true')
  await expect(page.getByTestId('voice-lang-option-yue')).toBeEnabled()
  await expect(page.getByTestId('voice-lang-option-en')).toBeEnabled()
  await expect(page.getByTestId('voice-lang-desc')).toContainText('普通话')

  // Free switching pre-call: 粵語 then English, description follows the pick
  // (parent-facing copy only — no voice ids, no jargon).
  await page.getByTestId('voice-lang-option-yue').click()
  await expect(page.getByTestId('voice-lang-option-yue')).toHaveAttribute('aria-checked', 'true')
  await expect(page.getByTestId('voice-lang-desc')).toContainText('粤语')
  await page.getByTestId('voice-lang-option-en').click()
  await expect(page.getByTestId('voice-lang-option-en')).toHaveAttribute('aria-checked', 'true')
  await expect(page.getByTestId('voice-lang-desc')).toContainText('英语')
  await page.getByTestId('voice-lang-option-zh-CN').click()
  await expect(page.getByTestId('voice-lang-option-zh-CN')).toHaveAttribute('aria-checked', 'true')

  // The choice persists across the surfaces: the text chat reads the same key.
  await page.goto('/parent/chat')
  await expect(page.getByTestId('chat-lang-option-zh-CN')).toHaveAttribute('aria-checked', 'true', { timeout: 15_000 })

  await cleanupParent(request, token)
})

test('live call locks the selector and the session request carries livekit + language', async ({ request }) => {
  const phone = randomPhone()
  const token = await apiLogin(request, phone)
  await acceptConsent(request, token)

  // A fake mic is required to walk past getUserMedia into the room handshake
  // (plain headless Chromium has no capture device and would stop at the
  // mic-denied card instead of the connect phase under test).
  const browser = await chromium.launch({
    args: ['--use-fake-ui-for-media-stream', '--use-fake-device-for-media-stream'],
  })
  try {
    const page = await browser.newPage({ locale: 'zh-CN' })
    await setParentToken(page, token)

    // The engine session mint is intercepted: hold it in flight on a
    // test-controlled gate so the connecting phase (and the locked selector)
    // stays observable, then answer with a LiveKit room on an unreachable
    // port so the handshake fails fast into the retry card.
    let capturedBody = ''
    const gate = Promise.withResolvers<void>()
    const minted = Promise.withResolvers<void>()
    // Exact-origin globs: /business-api/* (the minna-core admit) must pass
    // through untouched — only the cv-engine /api/v1 lanes are mocked.
    await page.route('http://127.0.0.1:5199/api/v1/characters', route =>
      route.fulfill({ status: 200, contentType: 'application/json', body: '[]' }),
    )
    await page.route('http://127.0.0.1:5199/api/v1/sessions*', async route => {
      if (route.request().method() !== 'POST') {
        await route.fulfill({ status: 204, body: '' })
        return
      }
      capturedBody = route.request().postData() ?? ''
      minted.resolve()
      await gate.promise
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          session_id: 'e2e_livekit_session',
          mode: 'standard',
          streaming_mode: 'livekit',
          avatar_enabled: false,
          audio_input: { enabled: true },
          livekit_url: 'wss://127.0.0.1:1/livekit',
          livekit_token: 'e2e-rejected-token',
        }),
      })
    })

    await page.goto('/parent/voice')
    await expect(page.getByTestId('voice-mic')).toBeEnabled({ timeout: 20_000 })

    // Pre-call pick: 粵語 must ride the session request.
    await page.getByTestId('voice-lang-option-yue').click()
    await expect(page.getByTestId('voice-lang-option-yue')).toHaveAttribute('aria-checked', 'true')

    await page.getByTestId('voice-mic').click()
    await minted.promise

    // Connecting phase (session mint in flight): the selector is strictly
    // locked — every option is disabled and the lock hint replaces the
    // description. Clicking must not switch (a forced click lands on a
    // disabled button and stays a no-op).
    await expect(page.getByTestId('voice-lang-option-zh-CN')).toBeDisabled({ timeout: 10_000 })
    await expect(page.getByTestId('voice-lang-option-yue')).toBeDisabled()
    await expect(page.getByTestId('voice-lang-option-en')).toBeDisabled()
    await expect(page.getByTestId('voice-lang-locked')).toContainText('通话中已锁定语言，结束通话后可切换')
    await page.getByTestId('voice-lang-option-zh-CN').click({ force: true })
    await expect(page.getByTestId('voice-lang-option-yue')).toHaveAttribute('aria-checked', 'true')

    // The in-flight request carries the Wave 12 contract.
    const body = JSON.parse(capturedBody) as Record<string, unknown>
    expect(body.streaming_mode).toBe('livekit')
    expect(body.audio_only).toBe(true)
    expect(body.language).toBe('yue')

    // Release the gate: the room on port 1 refuses the handshake and the
    // gentle cream-green retry card appears — never a silent downgrade to a
    // browser voice.
    gate.resolve()
    await expect(page.getByTestId('voice-retry-card')).toBeVisible({ timeout: 30_000 })

    // The call is over (error state): the selector unlocks for the next try.
    await expect(page.getByTestId('voice-lang-option-zh-CN')).toBeEnabled({ timeout: 10_000 })
    await page.getByTestId('voice-lang-option-zh-CN').click()
    await expect(page.getByTestId('voice-lang-option-zh-CN')).toHaveAttribute('aria-checked', 'true')
  } finally {
    await browser.close()
  }

  await cleanupParent(request, token)
})
