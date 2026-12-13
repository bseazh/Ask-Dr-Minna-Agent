/**
 * Safety loop & billing backoffice API client (Spec 07 / Wave 3).
 *
 * Parent pages talk to the minna-core business API with the parent JWT from
 * `parentAuth` (`minna_parent_token`); the ops desk reuses the admin JWT from
 * `adminKnowledge` (`minna_admin_token`) so both roles can stay signed in side
 * by side during pilot QA. Everything is proxied by Vite through
 * `/business-api` -> 127.0.0.1:18110.
 *
 * Redline: no client path can render a "notified" badge — the backend returns
 * `show_notified_badge: false` until a real on-call operator claims the alert,
 * and this module never synthesises a truthy value for it.
 */

import { getAdminToken } from './adminKnowledge'
import { getParentToken, handleParentApiFailure } from './parentAuth'

const BUSINESS_API = '/business-api/api/v1'

export interface SafetyApiError extends Error {
  status: number
  code: string
}

export interface Hotline {
  region: string
  name: string
  number: string
  tel: string
}

export interface EmergencyResources {
  emergency_copy_zh: string
  staff_notified: boolean
  show_notified_badge: boolean
  hotlines: Hotline[]
}

export interface EmergencyTriggerResult {
  alert_id: string
  status: string
  delivery_confirmed: boolean
  emergency_copy_zh: string
  hotlines: Hotline[]
  show_notified_badge: boolean
}

export type AlertStatusValue = 'open' | 'acknowledged' | 'resolved'

// WP6.2b (P7/Q-6): triage tier — the desk sorts urgent on top and filters by
// this. ``watch`` is reserved for future light-signal rules.
export type AlertTierValue = 'watch' | 'followup' | 'urgent'

export interface SafetyAlert {
  id: string
  user_id: string
  school_id: string
  session_id: string | null
  severity: string
  trigger_category: string
  source: string
  status: AlertStatusValue
  delivery_confirmed: boolean
  handled_by: string | null
  handled_note: string
  tier: AlertTierValue
  created_at: string
  acknowledged_at: string | null
  resolved_at: string | null
}

export interface AlertList {
  alerts: SafetyAlert[]
  count: number
}

export type ProofStatus = 'pending' | 'approved' | 'rejected'

export interface PaymentProof {
  id: string
  user_id: string
  school_id: string
  proof_type: string
  storage_key: string
  checksum_sha256: string
  requested_seconds: number
  requested_minutes: number
  plan_code: string | null
  note_fp: string
  status: ProofStatus
  reviewed_by: string | null
  reviewed_at: string | null
  created_at: string
}

export interface MyBilling {
  proofs: PaymentProof[]
  balance_seconds: number
}

export interface ProofList {
  proofs: PaymentProof[]
  count: number
}

export interface VerifyResult {
  status: 'approved' | 'rejected'
  proof_id: string
  credited_seconds?: number
  ledger_entry_id?: string
  new_balance_seconds?: number
  reject_reason?: string
  reviewed_by: string
}

export interface SchoolSummaryRow {
  parent_count: number
  session_count: number
  billable_seconds: number
  manual_topup_seconds: number
  manual_topup_count: number
  open_alert_count: number
  // WP6.1 (P11): the ops worklist knob — the per-school threshold (the
  // backend default is 3 when the column is NULL) plus its strictly-above flag.
  alert_threshold: number
  over_threshold: boolean
}

export interface SchoolsSummary {
  schools: Record<string, SchoolSummaryRow>
  generated_at: string
}

function tokenFor(scope: 'parent' | 'admin'): string {
  return scope === 'parent' ? (getParentToken() ?? '') : getAdminToken()
}

function authHeaders(scope: 'parent' | 'admin', extra?: HeadersInit): Record<string, string> {
  const headers: Record<string, string> = {}
  const token = tokenFor(scope)
  if (token) headers.Authorization = `Bearer ${token}`
  if (extra) Object.assign(headers, extra)
  return headers
}

async function parseError(res: Response): Promise<SafetyApiError> {
  let code = ''
  try {
    const body = (await res.clone().json()) as { detail?: { code?: string } | string }
    if (typeof body?.detail === 'object' && body.detail?.code) code = body.detail.code
  } catch {
    // Non-JSON error body: keep the bare status code.
  }
  const err = new Error(`API error ${res.status}${code ? ` (${code})` : ''}`) as SafetyApiError
  err.status = res.status
  err.code = code
  return err
}

async function request<T>(scope: 'parent' | 'admin', path: string, init: RequestInit = {}): Promise<T> {
  const res = await fetch(`${BUSINESS_API}${path}`, { ...init, headers: authHeaders(scope, init.headers as HeadersInit) })
  if (!res.ok) {
    const error = await parseError(res)
    if (scope === 'parent') handleParentApiFailure(res.status, error.code)
    throw error
  }
  return (await res.json()) as T
}

// ---------------------------------------------------------------------------
// Parent: emergency panel (M10)
// ---------------------------------------------------------------------------

/** Public: reviewed emergency copy + local hotlines only. */
export function fetchEmergencyResources(): Promise<EmergencyResources> {
  return request('parent', '/emergency/resources')
}

/** Parent trigger. The response badge is always false until ops claims it. */
export function triggerEmergency(sessionId?: string, triggerCategory = 'self_harm_or_abuse'): Promise<EmergencyTriggerResult> {
  return request('parent', '/emergency/trigger', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ session_id: sessionId ?? null, trigger_category: triggerCategory }),
  })
}

// ---------------------------------------------------------------------------
// Parent: billing proofs (M12)
// ---------------------------------------------------------------------------

/** Multipart upload of the transfer screenshot plus the claimed minutes. */
export async function uploadPaymentProof(input: {
  file: File
  requestedMinutes: number
  note?: string
  planCode?: string
}): Promise<PaymentProof> {
  const form = new FormData()
  form.set('file', input.file)
  form.set('requested_minutes', String(input.requestedMinutes))
  if (input.note) form.set('note', input.note)
  if (input.planCode) form.set('plan_code', input.planCode)
  const res = await fetch(`${BUSINESS_API}/billing/proofs`, {
    method: 'POST',
    headers: authHeaders('parent'), // no Content-Type: the browser sets the boundary
    body: form,
  })
  if (!res.ok) {
    const error = await parseError(res)
    handleParentApiFailure(res.status, error.code)
    throw error
  }
  return (await res.json()) as PaymentProof
}

/** JSON variant: register an already-uploaded storage key. */
export function registerPaymentProof(input: {
  storageKey: string
  requestedSeconds: number
  note?: string
}): Promise<PaymentProof> {
  return request('parent', '/billing/proofs', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      storage_key: input.storageKey,
      requested_seconds: input.requestedSeconds,
      note: input.note ?? '',
    }),
  })
}

export function fetchMyBilling(): Promise<MyBilling> {
  return request('parent', '/billing/me')
}

// ---------------------------------------------------------------------------
// Ops desk: alerts, proofs, school aggregates (M14 / M12 / M13)
// ---------------------------------------------------------------------------

export function fetchAlerts(): Promise<AlertList> {
  return request('admin', '/admin/alerts')
}

export function updateAlert(alertId: string, status: AlertStatusValue, handledNote = ''): Promise<{ alert: SafetyAlert }> {
  return request('admin', `/admin/alerts/${encodeURIComponent(alertId)}`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ status, handled_note: handledNote }),
  })
}

export function fetchAllProofs(): Promise<ProofList> {
  return request('admin', '/admin/billing/proofs')
}

export function verifyPaymentProof(proofId: string, approved: boolean, rejectReason = ''): Promise<VerifyResult> {
  return request('admin', `/admin/billing/proofs/${encodeURIComponent(proofId)}/verify`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ approved, reject_reason: rejectReason }),
  })
}

export function fetchSchoolsSummary(): Promise<SchoolsSummary> {
  return request('admin', '/admin/schools/summary')
}

/** WP6.1 (P11): PATCH the school threshold; `null` resets to the ops default. */
export function setSchoolAlertThreshold(schoolId: string, alertThreshold: number | null): Promise<{
  school_id: string
  alert_threshold: number | null
  effective_threshold: number
}> {
  return request('admin', `/admin/schools/${encodeURIComponent(schoolId)}/alert-threshold`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ alert_threshold: alertThreshold }),
  })
}

/**
 * WP6.1 (P11): download the school summary as CSV. The endpoint answers
 * `text/csv`, not JSON, so this bypasses the JSON `request` helper and hands
 * the raw text to the caller (the page turns it into a blob download).
 */
export async function fetchSchoolsSummaryCsv(): Promise<string> {
  const res = await fetch(`${BUSINESS_API}/admin/schools/summary/export`, {
    headers: authHeaders('admin'),
  })
  if (!res.ok) throw await parseError(res)
  return res.text()
}

// ---------------------------------------------------------------------------
// WP6.2b (P6/Q-5): per-school pilot configuration — window, member cap, pause
// ---------------------------------------------------------------------------

/** One school's pilot config + current parent headcount (ops desk only). */
export interface SchoolPilotConfig {
  school_id: string
  school_name: string
  /** ISO date `YYYY-MM-DD`, or null while the window is unconfigured. */
  pilot_started_at: string | null
  pilot_ends_at: string | null
  /** Parent-account cap; null = unlimited. */
  member_cap: number | null
  /** Ops pause switch — gates new admits and queue promotion, not live calls. */
  paused: boolean
  parent_count: number
}

export function fetchSchoolPilot(schoolId: string): Promise<SchoolPilotConfig> {
  return request('admin', `/admin/schools/${encodeURIComponent(schoolId)}/pilot`)
}

/** Whole-document PUT: dates must travel together (both set or both null). */
export function updateSchoolPilot(
  schoolId: string,
  payload: {
    pilot_started_at: string | null
    pilot_ends_at: string | null
    member_cap: number | null
    paused: boolean
  },
): Promise<SchoolPilotConfig> {
  return request('admin', `/admin/schools/${encodeURIComponent(schoolId)}/pilot`, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  })
}

// ---------------------------------------------------------------------------
// WP6.2c (P10/Q-12): per-school evaluation aggregates + de-identified export
// ---------------------------------------------------------------------------

/** One school's eval bucket: counters only, never conversation content. */
export interface SchoolEvalRow {
  school_id: string
  school_name: string
  parent_count: number
  session_count: number
  billable_seconds: number
  alert_count: number
  survey_participants: number
}

export function fetchEvalData(): Promise<{ schools: SchoolEvalRow[] }> {
  return request('admin', '/admin/eval-data')
}

/** De-identified CSV export (`text/csv`), same raw-text bypass as the summary. */
export async function fetchEvalDataCsv(): Promise<string> {
  const res = await fetch(`${BUSINESS_API}/admin/eval-data/export`, {
    headers: authHeaders('admin'),
  })
  if (!res.ok) throw await parseError(res)
  return res.text()
}
