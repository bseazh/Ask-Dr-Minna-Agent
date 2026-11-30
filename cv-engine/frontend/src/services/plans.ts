/**
 * Action plans & post-session reports client (Spec 06 / Wave 3).
 *
 * Mirrors parentAuth.ts: same `/business-api` proxy, same bearer token header
 * and the same auth funnel (401 -> /login, 403 CONSENT_REQUIRED -> /consent).
 *
 * Redline: the plan is only written when the parent explicitly opts in, so
 * `savePlan` always sends an explicit `opt_in_confirmed` flag and the declined
 * answer (`{saved: false}`) carries no stored record.
 */

import { getParentToken, handleParentApiFailure } from './parentAuth'
import type { ParentApiError } from './parentAuth'

const BUSINESS_API = '/business-api/api/v1'

export type { ParentApiError }

export interface ActionPlan {
  id: string
  session_id: string | null
  title: string
  detail: string
  status: string
  opt_in_confirmed: boolean
  created_at: string
  updated_at: string | null
}

export interface SavePlanResponse {
  saved: boolean
  reason?: string
  plan?: ActionPlan
}

export interface PlanListResponse {
  plans: ActionPlan[]
}

export interface UpdatePlanResponse {
  plan: ActionPlan
}

export interface DeletePlanResponse {
  deleted: boolean
  plan_id: string
}

export interface ReturnGreetingResponse {
  has_saved_plan: boolean
  plan_id?: string
  greeting_zh: string | null
}

export type ReportStatus = 'pending' | 'ready' | 'failed'

export interface TriggerReportResponse {
  queued: boolean
  report_id: string
  session_id: string
  report_status: ReportStatus
}

export interface SessionReportDetail {
  report_id: string
  session_id: string
  status: ReportStatus
  report_status: ReportStatus
  created_at: string | null
  style_check_passed: boolean
  core_concern?: string | null
  empathy_affirmation?: string | null
  next_step_try?: string | null
  summary_zh?: string | null
  style_reasons?: string[]
}

export interface SessionReportListItem {
  report_id: string
  session_id: string | null
  status: ReportStatus
  core_concern: string | null
  empathy_affirmation: string | null
  next_step_try: string | null
  style_check_passed: boolean
  created_at: string | null
}

export interface ReportListResponse {
  reports: SessionReportListItem[]
}

export interface LedgerEntry {
  id: string
  delta_seconds: number
  balance_after_seconds: number
  event_type: string
  ref_id: string | null
  created_at: string
}

export interface LedgerResponse {
  remaining_seconds: number
  entries: LedgerEntry[]
}

function authHeaders(extra?: HeadersInit): Record<string, string> {
  const headers: Record<string, string> = { 'Content-Type': 'application/json' }
  const token = getParentToken()
  if (token) headers.Authorization = `Bearer ${token}`
  if (extra) Object.assign(headers, extra)
  return headers
}

async function parseError(res: Response): Promise<ParentApiError> {
  let code = ''
  try {
    const body = (await res.clone().json()) as { detail?: { code?: string } | string }
    if (typeof body?.detail === 'object' && body.detail?.code) code = body.detail.code
  } catch {
    // Non-JSON error body: keep the bare status code.
  }
  const err = new Error(`API error ${res.status}${code ? ` (${code})` : ''}`) as ParentApiError
  err.status = res.status
  err.code = code
  return err
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const res = await fetch(`${BUSINESS_API}${path}`, { ...init, headers: authHeaders(init.headers as HeadersInit) })
  if (!res.ok) {
    const error = await parseError(res)
    handleParentApiFailure(res.status, error.code)
    throw error
  }
  return (await res.json()) as T
}

/** POST /plans — writes only when the parent explicitly opts in. */
export function savePlan(
  sessionId: string,
  title: string,
  detail: string,
  optInConfirmed: boolean,
): Promise<SavePlanResponse> {
  return request('/plans', {
    method: 'POST',
    body: JSON.stringify({
      session_id: sessionId,
      title,
      detail,
      opt_in_confirmed: optInConfirmed,
    }),
  })
}

/** GET /plans — the parent's saved plans (newest handled by the page). */
export function listPlans(): Promise<PlanListResponse> {
  return request('/plans')
}

/** PATCH /plans/{id} — edit title / detail. */
export function updatePlan(planId: string, fields: { title?: string; detail?: string }): Promise<UpdatePlanResponse> {
  return request(`/plans/${planId}`, { method: 'PATCH', body: JSON.stringify(fields) })
}

/** DELETE /plans/{id} — the follow-up greeting dies with the plan. */
export function deletePlan(planId: string): Promise<DeletePlanResponse> {
  return request(`/plans/${planId}`, { method: 'DELETE' })
}

/** GET /plans/return-greeting — finalised follow-up line for the next call. */
export function returnGreeting(): Promise<ReturnGreetingResponse> {
  return request('/plans/return-greeting')
}

/** POST /sessions/{id}/report — hangup trigger; queues, never blocks. */
export function triggerReport(sessionId: string): Promise<TriggerReportResponse> {
  return request(`/sessions/${sessionId}/report`, { method: 'POST', body: JSON.stringify({}) })
}

/** GET /sessions/{id}/report — pending or structured ready report. */
export function fetchReport(sessionId: string): Promise<SessionReportDetail> {
  return request(`/sessions/${sessionId}/report`)
}

/** GET /reports — report history for the record page. */
export function listReports(): Promise<ReportListResponse> {
  return request('/reports')
}

/** GET /ledger/me — remaining face-to-face minutes for the summary page. */
export function fetchMyLedger(): Promise<LedgerResponse> {
  return request('/ledger/me')
}
