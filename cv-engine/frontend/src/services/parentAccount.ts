/**
 * Parent account-center API client (Spec 16 M-A1/M-A2).
 *
 * `GET /auth/me` powers the global ParentHeader (current account, school,
 * remaining face-to-face seconds, consent version). The endpoint ships in
 * parallel on the backend track, so every consumer must tolerate a missing
 * payload: `fetchParentMe` resolves to `null` on 404/network failure instead
 * of throwing, and callers fall back to the ledger balance.
 *
 * `POST /auth/password/set` lets a parent change the password from the header
 * dropdown. It runs on a bare fetch on purpose: an unshipped endpoint (404)
 * surfaces a gentle "coming soon" note instead of tripping the 401 funnel.
 */

import { getParentToken, handleParentApiFailure, type ParentApiError } from './parentAuth'

// Same business API base as parentAuth (Vite proxies /business-api -> minna-core).
const BUSINESS_API_PARENT = '/business-api/api/v1'

/** GET /auth/me payload (Spec 16 M-A1 contract; tolerant of extra fields). */
export interface ParentMe {
  user_id: string
  display_account: string
  /** 访客账号（/guest 入口）没有手机号，后端返回 null。 */
  phone_masked: string | null
  role: string
  school_id: string
  balance_seconds: number
  consent_version: string
  /** 访客账号标记（/guest 入口，2026-12-25）；旧后端不返回时为 undefined。 */
  guest?: boolean
}

function authHeaders(): Record<string, string> {
  const headers: Record<string, string> = { 'Content-Type': 'application/json' }
  const token = getParentToken()
  if (token) headers.Authorization = `Bearer ${token}`
  return headers
}

/**
 * GET /auth/me — current parent profile for the global header. Resolves to
 * `null` when the endpoint has not shipped yet or the request fails; the
 * header then hides the account details and falls back to the ledger balance.
 */
export async function fetchParentMe(): Promise<ParentMe | null> {
  let res: Response
  try {
    res = await fetch(`${BUSINESS_API_PARENT}/auth/me`, { headers: authHeaders() })
  } catch {
    return null
  }
  if (!res.ok) {
    // Endpoint not delivered yet (404) or transient failure: degrade quietly.
    // A 401 still flows through the standard funnel (token expired).
    if (res.status !== 401) return null
    const err = new Error('API error 401') as ParentApiError
    err.status = 401
    err.code = ''
    handleParentApiFailure(401)
    return null
  }
  try {
    return (await res.json()) as ParentMe
  } catch {
    return null
  }
}

export interface SetPasswordResult {
  ok: boolean
  /** Friendly copy for the inline note; empty when the call succeeded. */
  note: string
}

/**
 * POST /auth/password/set — change the parent password from the header
 * dropdown. Sends both `account` and `phone_e164` spellings so either backend
 * field name works; a 404 (endpoint not shipped) resolves with `ok:false`
 * instead of throwing.
 */
export async function setParentPassword(account: string, password: string): Promise<SetPasswordResult> {
  let res: Response
  try {
    res = await fetch(`${BUSINESS_API_PARENT}/auth/password/set`, {
      method: 'POST',
      headers: authHeaders(),
      body: JSON.stringify({ account, phone_e164: account, password }),
    })
  } catch {
    return { ok: false, note: 'network' }
  }
  if (res.status === 404) return { ok: false, note: 'unavailable' }
  if (!res.ok) return { ok: false, note: 'rejected' }
  return { ok: true, note: '' }
}
