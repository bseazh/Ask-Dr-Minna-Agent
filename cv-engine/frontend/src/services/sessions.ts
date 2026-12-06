/**
 * Sessions, messages & minute-ledger client for the L2 web-voice page (Spec 05 Step 2).
 *
 * Mirrors parentAuth.ts: same `/business-api` proxy, same bearer token header and
 * the same auth funnel (401 -> /login, 403 CONSENT_REQUIRED -> /consent). The
 * chat SSE reader is reused from parentAuth instead of a second parser.
 */

import { getParentToken, handleParentApiFailure, streamChatText } from './parentAuth'
import type { ParentApiError } from './parentAuth'

const BUSINESS_API = '/business-api/api/v1'

export type { ParentApiError }

/** Wave 14 (Spec 18): knowledge-citation contract shared with parentAuth. */
export type { ChatHistoryTurn, ChatKnowledgeCitation, ChatKnowledgeMeta } from './knowledge'

export type SessionMode = 'text' | 'audio_only' | 'avatar_video'

export type SessionStatusValue = 'queued' | 'ready' | 'active' | 'paused' | 'degraded_audio' | 'ended'

export interface SessionAdmitResponse {
  session_id: string
  mode: SessionMode
  status: SessionStatusValue
  remaining_seconds: number
  timer_started?: boolean
  queue_position?: number
  suggested_action?: string
  copy_zh?: string
  free_notice_zh?: string
  free_notice_en?: string
}

export type SessionMessageRole = 'parent' | 'doctor'

export interface SessionMessageResponse {
  message_id: string
  session_id: string
  role: SessionMessageRole
  content: string
  created_at: string
  persisted: boolean
}

export interface SessionFinishResponse {
  session_id: string
  status: SessionStatusValue
  deducted_seconds: number
  remaining_seconds: number
  ledger_entry_id: string | null
}

export interface SessionTickResponse {
  session_id: string
  projected_remaining_seconds: number
  two_minute_reminder: string | null
  degrade_to_audio: boolean
  audio_continue_copy: string | null
}

function authHeaders(): Record<string, string> {
  const headers: Record<string, string> = { 'Content-Type': 'application/json' }
  const token = getParentToken()
  if (token) headers.Authorization = `Bearer ${token}`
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

async function request<T>(path: string, body?: unknown): Promise<T> {
  const res = await fetch(`${BUSINESS_API}${path}`, {
    method: 'POST',
    headers: authHeaders(),
    body: JSON.stringify(body ?? {}),
  })
  if (!res.ok) {
    const error = await parseError(res)
    handleParentApiFailure(res.status, error.code)
    throw error
  }
  return (await res.json()) as T
}

/** POST /sessions/admit — returns ready / queued(position) / degraded_audio. */
export function admitSession(mode: SessionMode): Promise<SessionAdmitResponse> {
  return request<SessionAdmitResponse>('/sessions/admit', { mode })
}

/**
 * POST /sessions/{id}/messages — persist one conversation turn so the consent
 * withdrawal cascade can purge it and Wave 3 can replay the history.
 */
export function sendSessionMessage(
  sessionId: string,
  role: SessionMessageRole,
  content: string,
): Promise<SessionMessageResponse> {
  return request<SessionMessageResponse>(`/sessions/${sessionId}/messages`, { role, content })
}

/** POST /sessions/{id}/tick — 2-minute spoken reminder + zero-balance signal. */
export function tickSession(sessionId: string, elapsedSeconds: number): Promise<SessionTickResponse> {
  return request<SessionTickResponse>(`/sessions/${sessionId}/tick?elapsed_seconds=${elapsedSeconds}`)
}

/** In-memory transcript turn sent with the report request (no server-side storage). */
export interface SessionReportTurn {
  role: 'parent' | 'doctor'
  text: string
}

export interface SessionReportResponse {
  report: string
}

/**
 * POST /sessions/{id}/report — the page posts the transcript it accumulated
 * in memory and the Brain returns the short Dr-Zhou summary card
 * (core concern + 2-3 suggestions + one communication line).
 */
export function generateSessionReport(
  sessionId: string,
  payload: {
    language?: string
    duration_seconds?: number
    transcript: SessionReportTurn[]
  },
): Promise<SessionReportResponse> {
  return request<SessionReportResponse>(`/sessions/${sessionId}/report`, payload)
}

/** POST /sessions/{id}/finish — hangup; L1/L2 stay free, L3 deducts once. */
export function finishSession(
  sessionId: string,
  billableSeconds = 0,
  endReason = 'user_hangup',
): Promise<SessionFinishResponse> {
  return request<SessionFinishResponse>(`/sessions/${sessionId}/finish`, {
    billable_seconds: billableSeconds,
    end_reason: endReason,
  })
}

/**
 * POST /chat/text streamed as SSE (tolerant parser reused from parentAuth):
 * the L2 page sends the recognised parent utterance and renders the deltas.
 */
export const parseChatSSE = streamChatText
