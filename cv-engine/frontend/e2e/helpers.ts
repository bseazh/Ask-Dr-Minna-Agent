import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { expect, type APIRequestContext, type Page } from '@playwright/test'

// All E2E traffic goes through the vite dev server proxies (same origin), so a
// single baseURL serves both the UI and the business API.
export const BUSINESS = '/business-api/api/v1'

// --- WP2 auth: explicit provisioning, no fixed OTP / no repo credentials ----

// The OTP login bypass (sms/send + sms/verify with a fixed code and a
// request-supplied role) is gone since WP2. Everything below provisions
// accounts through the same chain production uses: an ops account mints a
// school invite, parents register with phone + password + invite code, staff
// sign in by password. No credential lives in this repo — global-setup.ts
// bootstraps the staff accounts with random secrets and parks them in a
// gitignored JSON file next to this helper.
const HERE = path.dirname(fileURLToPath(import.meta.url))
const STAFF_CREDENTIALS_FILE = path.join(HERE, '.staff-credentials.json')

interface StaffCredential {
  phone: string
  password: string
}

function loadStaffCredentials(role: 'ops' | 'reviewer'): StaffCredential {
  if (!fs.existsSync(STAFF_CREDENTIALS_FILE)) {
    throw new Error(
      `[e2e] staff credentials missing (${STAFF_CREDENTIALS_FILE}); ` +
        'global-setup.ts must run scripts/bootstrap_staff.py first',
    )
  }
  const all = JSON.parse(fs.readFileSync(STAFF_CREDENTIALS_FILE, 'utf8')) as Record<
    string,
    StaffCredential
  >
  const cred = all[role]
  if (!cred) throw new Error(`[e2e] no ${role} credential in ${STAFF_CREDENTIALS_FILE}`)
  return cred
}

/** Credentials for typing into a real login page (UI journey specs). */
export function getStaffCredential(role: 'ops' | 'reviewer'): StaffCredential {
  return loadStaffCredentials(role)
}

/** Random +8617xxxxxxxxx test phone (11 local digits, 17x prefix marks rows
 * for after-run cleanup); the register endpoint validates the local length. */
export function randomPhone(): string {
  const digits = Math.floor(Math.random() * 1_000_000_000)
    .toString()
    .padStart(9, '0')
  return `+8617${digits}`
}

/** Random 12-char alphanumeric password (≥8 chars with letters and digits —
 * the WP2 strength rule). Lives only in process memory / the gitignored file. */
export function randomPassword(): string {
  const alphabet = 'abcdefghijkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789'
  for (;;) {
    const raw = Array.from(
      { length: 12 },
      () => alphabet[Math.floor(Math.random() * alphabet.length)],
    ).join('')
    if (/[0-9]/.test(raw) && /[a-zA-Z]/.test(raw)) return raw
  }
}

export interface ParentSession {
  phone: string
  password: string
  userId: string
  token: string
}

/** Password login (phone or account string + password). */
export async function passwordLogin(
  request: APIRequestContext,
  phone: string,
  password: string,
): Promise<string> {
  const res = await request.post(`${BUSINESS}/auth/password/login`, {
    data: { account: phone, password },
  })
  expect(res.ok(), `password login for ${phone} -> ${res.status()}`).toBeTruthy()
  return ((await res.json()) as { access_token: string }).access_token
}

/** Ops/reviewer staff token: the bootstrap accounts created by global-setup. */
export async function staffLogin(
  request: APIRequestContext,
  role: 'ops' | 'reviewer',
): Promise<string> {
  const cred = loadStaffCredentials(role)
  return passwordLogin(request, cred.phone, cred.password)
}

/** Mint a school invite code with the given quota (ops only, WP2 step 8). */
export async function mintInvite(
  request: APIRequestContext,
  opsToken: string,
  maxUses: number,
): Promise<string> {
  const res = await request.post(`${BUSINESS}/admin/invites`, {
    headers: { Authorization: `Bearer ${opsToken}` },
    data: { school_id: 'sz_pilot', max_uses: maxUses, ttl_days: 1 },
  })
  expect(res.ok(), `admin/invites -> ${res.status()}`).toBeTruthy()
  return ((await res.json()) as { code: string }).code
}

/** Invite-code registration only — consent NOT accepted. Fresh accounts must
 * land on the consent gate, so most specs want createConsentedParent. */
export async function registerParentOnly(
  request: APIRequestContext,
  phone = randomPhone(),
): Promise<ParentSession> {
  const opsToken = await staffLogin(request, 'ops')
  const inviteCode = await mintInvite(request, opsToken, 1)
  const password = randomPassword()
  const res = await request.post(`${BUSINESS}/auth/register`, {
    data: {
      phone: phone.replace(/^\+86/, ''),
      country_code: '+86',
      password,
      invite_code: inviteCode,
    },
  })
  expect(res.ok(), `auth/register for ${phone} -> ${res.status()}`).toBeTruthy()
  const body = (await res.json()) as { access_token: string; user_id: string }
  return { phone, password, userId: body.user_id, token: body.access_token }
}

/** Invite-code registration + consent accept: a parent ready for the app. */
export async function createConsentedParent(
  request: APIRequestContext,
  phone = randomPhone(),
): Promise<ParentSession> {
  const session = await registerParentOnly(request, phone)
  await acceptConsent(request, session.token)
  return session
}

/** Designate a freshly-registered parent as an uploader (ops PATCH). Roles
 * are only assigned by an existing admin since WP2, so this walks the real
 * admin path instead of the removed role-on-login bypass. */
export async function ensureUploader(request: APIRequestContext): Promise<string> {
  const opsToken = await staffLogin(request, 'ops')
  const session = await registerParentOnly(request)
  const promote = await request.patch(`${BUSINESS}/admin/users/${session.userId}`, {
    headers: { Authorization: `Bearer ${opsToken}` },
    data: { role: 'uploader' },
  })
  expect(promote.ok(), `promote uploader -> ${promote.status()}`).toBeTruthy()
  // Re-login so the token is minted after the role change.
  return passwordLogin(request, session.phone, session.password)
}

export async function acceptConsent(request: APIRequestContext, token: string): Promise<void> {
  const res = await request.post(`${BUSINESS}/consent/accept`, {
    headers: { Authorization: `Bearer ${token}` },
    data: {},
  })
  expect(res.ok(), 'consent/accept').toBeTruthy()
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
