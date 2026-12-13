/**
 * Parent data-rights API client (WP6.1 — Spec MEM-1 / DATA-2).
 *
 * Two contracts, one module:
 * - `GET/PUT /memory/setting`: the per-parent long-term-memory switch. A
 *   missing row means ON (Spec D-9); the response also mirrors the
 *   deployment-wide master switch so the UI can explain why a flip has no
 *   visible effect yet.
 * - `POST /requests` + `GET /requests/me`: parent-initiated delete/export
 *   requests. Submitting rides the G-13 state machine (`submitted` until an
 *   ops acceptance moves it on), and a same-type open request answers 409
 *   `REQUEST_ALREADY_OPEN` — the page renders that as "already in progress"
 *   instead of an error.
 *
 * Same transport conventions as `safetyAdmin.ts`: the Vite proxy fronts the
 * business API at `/business-api`, the parent JWT rides `Authorization`, and
 * 401 flows through the standard parent funnel.
 */

import { getParentToken, handleParentApiFailure } from './parentAuth'

const BUSINESS_API_PARENT = '/business-api/api/v1'

export interface DataRightsApiError extends Error {
  status: number
  code: string
}

export interface MemorySetting {
  /** The parent's own choice (missing row = true). */
  memory_enabled: boolean
  /** Deployment-wide master switch; when false the flip has no effect yet. */
  deployment_enabled: boolean
}

export type DataRequestType = 'delete' | 'export'

export type DataRequestStatus = 'submitted' | 'accepted' | 'purged'

export interface DataRequest {
  id: string
  school_id: string
  user_id: string
  request_type: DataRequestType
  trigger: string
  status: DataRequestStatus
  requested_at: string
  completed_at: string | null
}

function authHeaders(): Record<string, string> {
  const headers: Record<string, string> = { 'Content-Type': 'application/json' }
  const token = getParentToken()
  if (token) headers.Authorization = `Bearer ${token}`
  return headers
}

async function parseError(res: Response): Promise<DataRightsApiError> {
  let code = ''
  try {
    const body = (await res.clone().json()) as { detail?: { code?: string } | string }
    if (typeof body?.detail === 'object' && body.detail?.code) code = body.detail.code
  } catch {
    // Non-JSON error body: keep the bare status code.
  }
  const err = new Error(`API error ${res.status}${code ? ` (${code})` : ''}`) as DataRightsApiError
  err.status = res.status
  err.code = code
  return err
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const res = await fetch(`${BUSINESS_API_PARENT}${path}`, { ...init, headers: authHeaders() })
  if (!res.ok) {
    const error = await parseError(res)
    handleParentApiFailure(res.status, error.code)
    throw error
  }
  return (await res.json()) as T
}

/** GET /memory/setting — current switch state for the account-data page. */
export function fetchMemorySetting(): Promise<MemorySetting> {
  return request('/memory/setting')
}

/** PUT /memory/setting — persist the parent's choice (off cancels queued work). */
export function putMemorySetting(memoryEnabled: boolean): Promise<MemorySetting> {
  return request('/memory/setting', {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ memory_enabled: memoryEnabled }),
  })
}

/** POST /requests — submit a delete/export request; 409 when one is already open. */
export function submitDataRequest(requestType: DataRequestType): Promise<DataRequest> {
  return request('/requests', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ request_type: requestType }),
  })
}

/** GET /requests/me — the parent's own request history (newest first). */
export function fetchMyDataRequests(): Promise<{ requests: DataRequest[] }> {
  return request('/requests/me')
}
