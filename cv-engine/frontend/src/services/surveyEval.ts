/**
 * Survey participation API client (WP6.2c P5/Q-4).
 *
 * `GET /survey/status` reports the pilot window and the per-kind issue state —
 * never a plaintext code. `POST /survey/code` is the one endpoint that returns
 * the code, exactly once per call; regenerating invalidates the previous code
 * (the stored hash is replaced). Outside the pilot window (or unconfigured
 * school) issuance answers 403 `SURVEY_WINDOW_CLOSED`.
 *
 * Same transport conventions as `parentDataRights.ts`: the Vite proxy fronts
 * the business API at `/business-api`, the parent JWT rides `Authorization`.
 */

import { getParentToken, handleParentApiFailure } from './parentAuth'

const BUSINESS_API_PARENT = '/business-api/api/v1'

export type SurveyKind = 'pre' | 'post'

export interface SurveyApiError extends Error {
  status: number
  code: string
}

export interface SurveyWindow {
  pilot_started_at: string
  pilot_ends_at: string
  pretest_url: string | null
  posttest_url: string | null
  in_window: boolean
}

export interface SurveyKindStatus {
  issued: boolean
  issued_at: string | null
}

export interface SurveyStatus {
  school_id: string
  window: SurveyWindow | null
  kinds: Record<SurveyKind, SurveyKindStatus>
}

export interface SurveyCodeIssued {
  kind: SurveyKind
  code: string
}

function authHeaders(): Record<string, string> {
  const headers: Record<string, string> = { 'Content-Type': 'application/json' }
  const token = getParentToken()
  if (token) headers.Authorization = `Bearer ${token}`
  return headers
}

async function parseError(res: Response): Promise<SurveyApiError> {
  let code = ''
  try {
    const body = (await res.clone().json()) as { detail?: { code?: string } | string }
    if (typeof body?.detail === 'object' && body.detail?.code) code = body.detail.code
  } catch {
    // Non-JSON error body: keep the bare status code.
  }
  const err = new Error(`API error ${res.status}${code ? ` (${code})` : ''}`) as SurveyApiError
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

/** GET /survey/status — window + per-kind issue state (no plaintext code). */
export function fetchSurveyStatus(): Promise<SurveyStatus> {
  return request('/survey/status')
}

/** POST /survey/code — issue/regenerate; the plaintext is shown exactly once. */
export function issueSurveyCode(kind: SurveyKind): Promise<SurveyCodeIssued> {
  return request('/survey/code', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ kind }),
  })
}
