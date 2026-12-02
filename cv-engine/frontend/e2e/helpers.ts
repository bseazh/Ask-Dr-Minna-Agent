import { expect, type APIRequestContext, type Page } from '@playwright/test'

// All E2E traffic goes through the vite dev server proxies (same origin), so a
// single baseURL serves both the UI and the business API.
export const BUSINESS = '/business-api/api/v1'
export const DEV_OTP = '123456'

/** Random +8617xxxxxxxxx test phone (11 local digits, 17x prefix marks rows
 * for after-run cleanup); Wave 8-B validates the local length on the UI. */
export function randomPhone(): string {
  const digits = Math.floor(Math.random() * 1_000_000_000)
    .toString()
    .padStart(9, '0')
  return `+8617${digits}`
}

export async function sendCode(request: APIRequestContext, phone: string): Promise<void> {
  const res = await request.post(`${BUSINESS}/auth/sms/send`, { data: { phone_e164: phone } })
  expect(res.ok(), `sms/send for ${phone}`).toBeTruthy()
}

export async function apiLogin(request: APIRequestContext, phone: string): Promise<string> {
  await sendCode(request, phone)
  const res = await request.post(`${BUSINESS}/auth/sms/verify`, {
    data: { phone_e164: phone, otp_code: DEV_OTP },
  })
  expect(res.ok(), `sms/verify for ${phone}`).toBeTruthy()
  return ((await res.json()) as { access_token: string }).access_token
}

/** Backoffice login (uploader/reviewer/ops roles bypass the consent gate). */
export async function adminLoginApi(
  request: APIRequestContext,
  phone: string,
  role: string,
): Promise<string> {
  await sendCode(request, phone)
  const res = await request.post(`${BUSINESS}/auth/sms/verify`, {
    data: { phone_e164: phone, otp_code: DEV_OTP, school_id: 'sz_pilot', role },
  })
  expect(res.ok(), `admin verify ${role} ${phone}`).toBeTruthy()
  return ((await res.json()) as { access_token: string }).access_token
}

export async function acceptConsent(request: APIRequestContext, token: string): Promise<void> {
  const res = await request.post(`${BUSINESS}/consent/accept`, {
    headers: { Authorization: `Bearer ${token}` },
    data: {},
  })
  expect(res.ok(), 'consent/accept').toBeTruthy()
}

export async function createConsentedParent(
  request: APIRequestContext,
  phone = randomPhone(),
): Promise<{ phone: string; token: string }> {
  const token = await apiLogin(request, phone)
  await acceptConsent(request, token)
  return { phone, token }
}

/** Drop the whole ledger balance so L3 admit answers degraded_audio. */
export async function drainBalance(request: APIRequestContext, token: string): Promise<void> {
  const admit = await request.post(`${BUSINESS}/sessions/admit`, {
    headers: { Authorization: `Bearer ${token}` },
    data: { mode: 'avatar_video' },
  })
  expect(admit.ok(), 'admit before drain').toBeTruthy()
  const { session_id } = (await admit.json()) as { session_id: string }
  const finish = await request.post(`${BUSINESS}/sessions/${session_id}/finish`, {
    headers: { Authorization: `Bearer ${token}` },
    data: { billable_seconds: 1200, end_reason: 'user_hangup' },
  })
  expect(finish.ok(), 'finish to drain balance').toBeTruthy()
}

/** Best-effort cleanup: end live sessions, leave the queue, withdraw consent. */
export async function cleanupParent(request: APIRequestContext, token: string): Promise<void> {
  const headers = { Authorization: `Bearer ${token}` }
  const me = await request.get(`${BUSINESS}/sessions/queue/me`, { headers }).catch(() => null)
  if (me && me.ok()) {
    const status = (await me.json()) as { status: string; session_id: string | null }
    if (status.session_id && (status.status === 'ready' || status.status === 'active')) {
      await request
        .post(`${BUSINESS}/sessions/${status.session_id}/finish`, {
          headers,
          data: { billable_seconds: 0, end_reason: 'user_hangup' },
        })
        .catch(() => {})
    }
    if (status.status === 'queued') {
      await request.post(`${BUSINESS}/sessions/queue/cancel`, { headers }).catch(() => {})
    }
  }
  await request.post(`${BUSINESS}/consent/withdraw`, { headers, data: {} }).catch(() => {})
}

/** Seed the parent JWT before any page script runs. */
export async function setParentToken(page: Page, token: string): Promise<void> {
  await page.addInitScript(
    ([key, value]) => window.localStorage.setItem(key, value),
    ['minna_parent_token', token],
  )
  // Pin the locale so Chinese copy assertions hold regardless of the headless
  // browser's navigator.language.
  await page.addInitScript(
    ([key, value]) => window.localStorage.setItem(key, value),
    ['cyberverse.locale', 'zh-CN'],
  )
}

export async function setAdminToken(page: Page, token: string): Promise<void> {
  await page.addInitScript(
    ([key, value]) => window.localStorage.setItem(key, value),
    ['minna_admin_token', token],
  )
  await page.addInitScript(
    ([key, value]) => window.localStorage.setItem(key, value),
    ['cyberverse.locale', 'zh-CN'],
  )
}

/** Wave 9: pin the admin role so ops-only switches (whitelist) render. */
export async function setAdminRole(page: Page, role: string): Promise<void> {
  await page.addInitScript(
    ([key, value]) => window.localStorage.setItem(key, value),
    ['minna_admin_role', role],
  )
}
