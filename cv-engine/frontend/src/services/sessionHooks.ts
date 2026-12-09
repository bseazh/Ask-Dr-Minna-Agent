/**
 * L3 digital-human call flow client (Spec 05 Step 3, Wave 3).
 *
 * The three call pages (CallPrepPage / QueuePage / SessionPage) talk to the
 * minna-core business surface through the same `/business-api` proxy, the same
 * `minna_parent_token` JWT and the same auth funnel as parentAuth.ts. This
 * module owns the L3-only endpoints: admit(avatar_video), first-utterance,
 * pause/resume, tick, finish and ledger/me.
 *
 * Money note: the ledger deduction for an L3 call is written by the ENGINE via
 * its internal hooks (X-Internal-Token), keyed `session_deduct:<session_id>`.
 * The parent-facing finish here is a state backstop only — it must stay at
 * billable_seconds 0 so it can never race the engine into writing the money.
 */

import { getParentToken, handleParentApiFailure } from './parentAuth'
import type { ParentApiError } from './parentAuth'
import { createSession, deleteSession, getCharacters } from './api'
import { buildSessionLaunchState, saveSessionLaunchState } from '../utils/sessionLaunchState'
import { storedVoiceLanguage } from '../constants/voiceLanguages'

const BUSINESS_API = '/business-api/api/v1'

export type { ParentApiError }

export type L3CallMode = 'avatar_video'

export type L3CallStatus = 'queued' | 'ready' | 'active' | 'paused' | 'degraded_audio' | 'ended'

export interface L3AdmitResponse {
  session_id: string
  mode?: string
  status: L3CallStatus
  remaining_seconds: number
  timer_started?: boolean
  queue_position?: number | null
  suggested_action?: string
  copy_zh?: string
  free_notice_zh?: string
  free_notice_en?: string
}

export interface L3TimerResponse {
  session_id: string
  status: L3CallStatus
  timer_running: boolean
  first_utterance_at?: string | null
}

export interface L3TickResponse {
  session_id: string
  projected_remaining_seconds: number
  two_minute_reminder: string | null
  degrade_to_audio: boolean
  audio_continue_copy: string | null
  status?: L3CallStatus
}

export interface L3FinishResponse {
  session_id: string
  status: L3CallStatus
  deducted_seconds: number
  remaining_seconds: number
  ledger_entry_id: string | null
}

export interface L3LedgerResponse {
  remaining_seconds: number
  entries: Array<Record<string, unknown>>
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

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const res = await fetch(`${BUSINESS_API}${path}`, { ...init, headers: authHeaders() })
  if (!res.ok) {
    const error = await parseError(res)
    handleParentApiFailure(res.status, error.code)
    throw error
  }
  return (await res.json()) as T
}

function post<T>(path: string, body?: unknown): Promise<T> {
  return request<T>(path, { method: 'POST', body: JSON.stringify(body ?? {}) })
}

/**
 * POST /sessions/admit {mode:"avatar_video"} — the L3 gate. Returns
 * ready / queued(queue_position) / degraded_audio, or 409
 * DUPLICATE_ACTIVE_SESSION when a call is already running.
 */
export function admitL3Call(): Promise<L3AdmitResponse> {
  return post<L3AdmitResponse>('/sessions/admit', { mode: 'avatar_video' })
}

export interface L3QueueStatusResponse {
  /** 'none' means no queued row and no live session (re-enqueue via admit). */
  status: L3CallStatus | 'none'
  session_id: string | null
  queue_position?: number | null
}

/**
 * GET /sessions/queue/me — the queue page's poll endpoint. ``admit`` cannot
 * tell a promoted parent what happens next (their row is READY by then and a
 * re-admit would trip the M9 duplicate check), so the page polls this instead
 * and hands off with the promoted session id.
 */
export function getMyQueueStatus(): Promise<L3QueueStatusResponse> {
  return request<L3QueueStatusResponse>('/sessions/queue/me')
}

/** POST /sessions/queue/cancel — leave the L3 queue explicitly. */
export function cancelMyQueueEntry(): Promise<{ cancelled: boolean; session_id: string | null }> {
  return post<{ cancelled: boolean; session_id: string | null }>('/sessions/queue/cancel')
}

/** POST /sessions/{id}/first-utterance — billing clock starts (idempotent). */
export function markFirstUtterance(sessionId: string): Promise<L3TimerResponse> {
  return post<L3TimerResponse>(`/sessions/${sessionId}/first-utterance`)
}

/** POST /sessions/{id}/pause — toolbox demo / PDF suspends the timer. */
export function pauseL3Timer(sessionId: string): Promise<L3TimerResponse> {
  return post<L3TimerResponse>(`/sessions/${sessionId}/pause`)
}

/** POST /sessions/{id}/resume — back from the toolbox; never auto-opens the mic. */
export function resumeL3Timer(sessionId: string): Promise<L3TimerResponse> {
  return post<L3TimerResponse>(`/sessions/${sessionId}/resume`)
}

/** POST /sessions/{id}/tick — 2-minute spoken reminder + zero-balance signal. */
export function tickL3Session(sessionId: string, elapsedSeconds: number): Promise<L3TickResponse> {
  return post<L3TickResponse>(`/sessions/${sessionId}/tick?elapsed_seconds=${elapsedSeconds}`)
}

/**
 * POST /sessions/{id}/finish — hangup backstop. billable_seconds stays 0:
 * the engine's internal hook owns the real deduction.
 */
export function finishL3Call(
  sessionId: string,
  billableSeconds = 0,
  endReason = 'user_hangup',
): Promise<L3FinishResponse> {
  return post<L3FinishResponse>(`/sessions/${sessionId}/finish`, {
    billable_seconds: billableSeconds,
    end_reason: endReason,
  })
}

/** GET /ledger/me — remaining face-to-face seconds for the prep page. */
export function getMyLedger(): Promise<L3LedgerResponse> {
  return request<L3LedgerResponse>('/ledger/me')
}

export interface EngineL3Call {
  engine_session_id: string
}

/**
 * Mint the engine-side room for an admitted L3 call: pick the Baidu Xiling
 * avatar character, create the engine session and stash the launch state for
 * /session/:id. The engine's own hooks then admit/first-utterance/finish the
 * ledger row keyed by this engine session id.
 *
 * The prep admit row is finished at 0 seconds BEFORE this runs, so the M9
 * one-active-call-per-parent check cannot reject the engine's own admit.
 */
/**
 * Decode the parent JWT payload (sub = user id, school = school id) so the
 * engine session can be bound to the minna-core ledger identity. Malformed or
 * missing tokens yield null — the engine hooks then stay silent (no billing).
 */
export function readParentIdentity(): { userId: string; schoolId: string } | null {
  const token = getParentToken()
  if (!token) return null
  try {
    const payload = JSON.parse(atob(token.split('.')[1].replace(/-/g, '+').replace(/_/g, '/')))
    const userId = typeof payload.sub === 'string' ? payload.sub : ''
    if (!userId) return null
    return { userId, schoolId: typeof payload.school === 'string' ? payload.school : '' }
  } catch {
    return null
  }
}

export async function startEngineL3Call(
  returnPath: string,
  conversationId?: string,
): Promise<EngineL3Call> {
  const characters = await getCharacters()
  const avatar = characters.find(c => c.avatar_backend === 'baidu_xiling')
  if (!avatar) throw new Error('Baidu Xiling avatar character missing')
  // Wave 12 (Spec 17 FE-2): the stored three-language choice pins the session
  // language BEFORE the call starts, so brain prompts and TTS voice routing
  // follow the same普通话/粵語/English selection as the voice page.
  // Phase 6 (FR-026/FR-027): the avatar call rides the LiveKit room — the
  // voice-agent owns ASR/brain/TTS and the ledger lifecycle, so the room rides
  // the page-admitted session-center conversation id (pointer, not identity).
  const session = await createSession(
    avatar.id,
    'standard',
    storedVoiceLanguage(),
    undefined,
    undefined,
    readParentIdentity() ?? undefined,
    { streamingMode: 'livekit', conversationId: conversationId?.trim() || undefined },
  )
  if (!session.baidu_xiling) {
    await deleteSession(session.session_id).catch(() => {})
    throw new Error('Avatar room unavailable')
  }
  saveSessionLaunchState(buildSessionLaunchState(session, avatar.id, 'standard', returnPath, conversationId))
  return { engine_session_id: session.session_id }
}
