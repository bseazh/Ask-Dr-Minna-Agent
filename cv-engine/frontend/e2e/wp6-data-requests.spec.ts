// WP6 / F14 (Spec DATA-2 · C-3 / D-F14-2): the parent data-request pipeline
// end to end against the real backend, through the real UI.
//
// Three user-visible contracts:
// 1. C-3 — ops accepts a delete on /admin/requests and only the confirmation
//    dialog's 确认执行 button actually executes it. Cancelling the dialog must
//    leave the request untouched (已受理, still executable); executing marks it
//    已删除 and the parent's token is dead everywhere.
// 2. D-F14-2 — the lockout point is ACCEPTANCE, not execution: the moment the
//    request is accepted the parent's existing token gets 401 ACCOUNT_DELETING
//    on every endpoint, and the browser funnel (parentAuth 401 handling) clears
//    the stale token and lands on /login instead of rendering parent data.
// 3. D-F14-1 — covered over in wp6-account-data.spec.ts (double-click yields
//    exactly one request); listed here only as the boundary trio this task
//    closes out.
import { expect, test } from '@playwright/test'
import { BUSINESS, createConsentedParent, setAdminToken, setParentToken, staffLogin } from './helpers'

test.use({ locale: 'zh-CN' })

/** Submit a delete request for the parent and return its id (201 expected). */
async function submitDeleteRequest(
  request: Parameters<typeof createConsentedParent>[0],
  token: string,
): Promise<string> {
  const submitted = await request.post(`${BUSINESS}/requests`, {
    headers: { Authorization: `Bearer ${token}` },
    data: { request_type: 'delete' },
  })
  expect(submitted.status(), 'POST /requests -> 201').toBe(201)
  return ((await submitted.json()) as { id: string }).id
}

test('ops worklist accepts and executes a delete only after confirmation', async ({
  page,
  request,
}) => {
  const parent = await createConsentedParent(request)
  const rid = await submitDeleteRequest(request, parent.token)
  const opsToken = await staffLogin(request, 'ops')
  await setAdminToken(page, opsToken)
  await page.goto('/admin/requests')

  const row = page.getByTestId(`dr-row-${rid}`)
  await expect(row).toBeVisible({ timeout: 15_000 })
  await expect(page.getByTestId(`dr-status-${rid}`)).toHaveText('待受理')
  await page.getByTestId(`dr-accept-${rid}`).click()
  await expect(page.getByTestId(`dr-status-${rid}`)).toHaveText('已受理')

  // First 执行删除 click only OPENS the dialog; the row button itself never
  // sends a request. Cancelling must leave the data exactly as it was.
  await page.getByTestId(`dr-execute-${rid}`).click()
  await expect(page.getByTestId('dr-confirm-dialog')).toBeVisible()
  await expect(page.getByTestId('dr-confirm-dialog')).toContainText('将删除该家长的对话、计划、报告与记忆')
  await page.getByTestId('dr-confirm-cancel').click() // cancel: nothing happens
  await expect(page.getByTestId('dr-confirm-dialog')).toBeHidden()
  await expect(page.getByTestId(`dr-status-${rid}`)).toHaveText('已受理')
  await expect(page.getByTestId(`dr-execute-${rid}`)).toBeEnabled()

  // Second attempt goes through the dialog's 确认执行 — the single path that
  // sends `confirm: true`. This time it really executes.
  await page.getByTestId(`dr-execute-${rid}`).click()
  await expect(page.getByTestId('dr-confirm-dialog')).toBeVisible()
  await page.getByTestId('dr-confirm-execute').click()
  await expect(page.getByTestId(`dr-status-${rid}`)).toHaveText('已删除', { timeout: 15_000 })
  await expect(page.getByTestId('dr-note')).toContainText('已执行删除')

  // The parent's token is dead: every endpoint answers 401 now.
  const gone = await request.get(`${BUSINESS}/plans`, {
    headers: { Authorization: `Bearer ${parent.token}` },
  })
  expect(gone.status()).toBe(401)
})

test('parent is locked out once the delete request is accepted', async ({ page, request }) => {
  const parent = await createConsentedParent(request)
  const rid = await submitDeleteRequest(request, parent.token)

  // Control group (P6): merely submitted, not yet accepted — the same token
  // still reads its own requests.
  const mine = await request.get(`${BUSINESS}/requests/me`, {
    headers: { Authorization: `Bearer ${parent.token}` },
  })
  expect(mine.status()).toBe(200)

  // Ops accepts through the API: the worklist UI path for acceptance is
  // already covered by the first test; this one is about the lockout point.
  const opsToken = await staffLogin(request, 'ops')
  const accepted = await request.post(`${BUSINESS}/admin/requests/${rid}/accept`, {
    headers: { Authorization: `Bearer ${opsToken}` },
  })
  expect(accepted.status()).toBe(200)

  // D-F14-2: acceptance (not execution) is the lockout. The parent's existing
  // token is refused everywhere with a code the UI can explain.
  const blocked = await request.get(`${BUSINESS}/requests/me`, {
    headers: { Authorization: `Bearer ${parent.token}` },
  })
  expect(blocked.status()).toBe(401)
  const detail = (await blocked.json()) as { detail?: { code?: string } }
  expect(detail.detail?.code).toBe('ACCOUNT_DELETING')

  // Browser side: AccountDataPage fires GET /memory/setting + /requests/me on
  // mount; each 401 runs handleParentApiFailure, which clears the stale token
  // and navigates to /login. So the parent data card must not stay rendered.
  await setParentToken(page, parent.token)
  await page.goto('/parent/account-data')
  await page.waitForURL(/\/login$/, { timeout: 15_000 })
  await expect(page.getByTestId('ad-memory-card')).toBeHidden()
})
