import { expect, test } from '@playwright/test'
import { BUSINESS, createConsentedParent, cleanupParent, randomPhone, apiLogin, acceptConsent, setParentToken } from './helpers'

// Scenario 5: with MINNA_MAX_CONCURRENT_AVATAR=1 on the E2E backend, two
// fillers occupy the room and the FIFO queue; finishing them promotes the UI
// parent, whose queue page exits the waiting state (the engine handoff itself
// needs an avatar character that the shared dev engine does not carry, so the
// assertion is the queue card leaving the waiting state, not a session room).
test('queue page shows the position and is promoted after a hangup', async ({ page, request }) => {
  // Filler 1 occupies the only avatar slot; filler 2 takes queue position 1.
  const f1 = await createConsentedParent(request)
  const f2 = await createConsentedParent(request)
  const admit = async (token: string) =>
    await request.post(`${BUSINESS}/sessions/admit`, {
      headers: { Authorization: `Bearer ${token}` },
      data: { mode: 'avatar_video' },
    })
  const finish = async (token: string, sid: string) =>
    await request.post(`${BUSINESS}/sessions/${sid}/finish`, {
      headers: { Authorization: `Bearer ${token}` },
      data: { billable_seconds: 0, end_reason: 'user_hangup' },
    })

  const f1Admit = await (await admit(f1.token)).json()
  expect(f1Admit.status).toBe('ready')
  const f2Admit = await (await admit(f2.token)).json()
  expect(f2Admit.status).toBe('queued')

  // The UI parent must join last so FIFO puts them behind both fillers.
  const phone = randomPhone()
  const token = await apiLogin(request, phone)
  await acceptConsent(request, token)
  await setParentToken(page, token)

  // The queue page admits on mount — arm the listener before navigating so the
  // response cannot slip past us.
  const admitPromise = page.waitForResponse(
    res => res.url().includes('/business-api/api/v1/sessions/admit') && res.ok(),
  )
  await page.goto('/parent/queue')
  const initialAdmit = await admitPromise
  expect(((await initialAdmit.json()) as { status: string }).status).toBe('queued')

  await expect(page.getByText('你排在第 2 位，前面还有 1 位家长。')).toBeVisible({ timeout: 15_000 })
  await expect(page.getByText('排队不扣时间，计时从你开口说话开始。')).toBeVisible()

  // Hang up both fillers: FIFO promotes filler 2, then the UI parent.
  await finish(f1.token, f1Admit.session_id)
  await finish(f2.token, f2Admit.session_id)

  const me = await request.get(`${BUSINESS}/sessions/queue/me`, {
    headers: { Authorization: `Bearer ${token}` },
  })
  const meBody = (await me.json()) as { status: string; session_id: string | null }
  expect(meBody.status).toBe('ready')
  expect(meBody.session_id).toBeTruthy()

  // The 5s poll picks up the promotion and leaves the waiting state.
  await expect(page.locator('.queue-card')).toBeHidden({ timeout: 15_000 })

  await cleanupParent(request, token)
  await cleanupParent(request, f1.token)
  await cleanupParent(request, f2.token)
})
