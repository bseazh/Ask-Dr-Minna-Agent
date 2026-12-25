/**
 * Parent auth & consent API client (Spec 02 / Wave 1).
 *
 * Keeps the minna-core JWT in localStorage under `minna_parent_token` and maps
 * backend failures onto the auth funnel: 401 -> /login, 403 CONSENT_REQUIRED ->
 * /consent (with ?redirect=<current parent page> so a deep-link bounce survives
 * acceptance). `installWave1Guards` registers the router push through
 * `registerParentRedirect`, so this module stays router-free.
 *
 * All endpoints live on the minna-core business API, proxied by Vite through
 * `/business-api` -> 127.0.0.1:18110.
 */

import { parseSseKnowledgeMeta } from './knowledge'
import type { ChatHistoryTurn, ChatKnowledgeMeta } from './knowledge'

const BUSINESS_API = '/business-api/api/v1'

export const PARENT_TOKEN_KEY = 'minna_parent_token'

export type { ChatHistoryTurn, ChatKnowledgeCitation, ChatKnowledgeMeta } from './knowledge'

export interface ParentApiError extends Error {
  status: number
  code: string
}

export interface SmsVerifyResponse {
  access_token: string
  user_id: string
  role: string
  school_id: string
  needs_consent: boolean
  balance_seconds: number
}

/** One explainer card on the consent page (WP4.1, G-23 grouping). */
export interface ConsentGroup {
  key: string
  title_zh: string
  title_en: string
  items_zh: string[]
  items_en: string[]
}

export interface ConsentLatest {
  policy_version: string
  title_zh: string
  title_en: string
  summary_zh: string
  summary_en: string
  body_zh?: string[]
  body_en?: string[]
  /** Grouped explainer cards; empty when the backend could not group safely. */
  groups?: ConsentGroup[]
  /**
   * B3 (UI 对齐 2026-12-24): filled only when the caller carries a bearer —
   * `accepted` says the current version is already signed (the consent page
   * must then render the 「你已同意」 card, never the form again), and
   * `nickname` hands back 「你希望 AI 分身怎么称呼你？」.
   */
  accepted?: boolean
  nickname?: string | null
}

export interface ConsentAcceptResponse {
  accepted: boolean
  policy_version: string
  record_id: string
}

export interface ConsentWithdrawResponse {
  withdrawn: boolean
  deletion_request_id: string
}

type RedirectFn = (path: string) => void

let redirectTo: RedirectFn | null = null

/** Called by installWave1Guards so API failures can drive vue-router navigation. */
export function registerParentRedirect(fn: RedirectFn | null): void {
  redirectTo = fn
}

function navigate(path: string): void {
  if (redirectTo) redirectTo(path)
  else if (typeof window !== 'undefined') window.location.assign(path)
}

/**
 * Deferred pool (C1 residual, 2026-12-24): a logged-in un-consented parent who
 * deep-links a protected page (e.g. /parent/plan) hits the 403 CONSENT_REQUIRED
 * funnel FROM that page — the gate must carry it as ?redirect so acceptance
 * returns them to the page they aimed at instead of dropping them on /parent.
 * Only /parent routes carry a restorable target; everywhere else (including
 * the happy-dom unit-test environment and the gate itself) keeps the bare
 * /consent of the historical behaviour. Stays router-free via window.location,
 * which mirrors the vue-router history-mode URL.
 */
function currentParentPath(): string {
  if (typeof window === 'undefined') return ''
  const current = `${window.location.pathname}${window.location.search}`
  return current.startsWith('/parent') ? current : ''
}

/** Map an API failure onto the auth funnel. Returns true when it was handled. */
export function handleParentApiFailure(status: number, code = ''): boolean {
  if (status === 401) {
    clearParentToken()
    navigate('/login')
    return true
  }
  if (status === 403 && code === 'CONSENT_REQUIRED') {
    // Page mounts fire several business calls in parallel; once the first 403
    // has landed us on /consent, a sibling 403 must NOT re-navigate with a
    // bare path (that would strip the ?redirect the first failure attached).
    if (typeof window !== 'undefined' && window.location.pathname === '/consent') return true
    const from = currentParentPath()
    navigate(from ? `/consent?redirect=${encodeURIComponent(from)}` : '/consent')
    return true
  }
  return false
}

export function getParentToken(): string | null {
  if (typeof window === 'undefined') return null
  return window.localStorage.getItem(PARENT_TOKEN_KEY)
}

export function setParentToken(token: string): void {
  window.localStorage.setItem(PARENT_TOKEN_KEY, token)
}

export function clearParentToken(): void {
  if (typeof window === 'undefined') return
  window.localStorage.removeItem(PARENT_TOKEN_KEY)
}

function authHeaders(extra?: HeadersInit): Record<string, string> {
  const token = getParentToken()
  const headers: Record<string, string> = { 'Content-Type': 'application/json' }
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

/**
 * Wave 6: phone + password login, sharing the admin `/auth/password/login`
 * endpoint with the parent's E.164 phone as `account`. Runs on a bare fetch
 * (not `request`) on purpose: a wrong password must stay on this page with an
 * inline message instead of tripping the 401 -> /login funnel redirect.
 */
export async function parentPasswordLogin(phone: string, password: string): Promise<SmsVerifyResponse> {
  const res = await fetch(`${BUSINESS_API}/auth/password/login`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ account: phone, password }),
  })
  if (!res.ok) throw await parseError(res)
  return (await res.json()) as SmsVerifyResponse
}

export interface RegisterParentPayload {
  /** Local subscriber number without the country code (11-digit mainland / 8-digit HK-MO). */
  phone: string
  country_code: string
  password: string
  /** School invite code (WP2): proof-of-school, the school comes from it. */
  invite_code: string
}

/**
 * WP2 step 9: phone + password + invite-code registration (three fields).
 * Bare fetch like `parentPasswordLogin` on purpose: a failed registration
 * (400 INVALID_PHONE_FORMAT / PASSWORD_TOO_WEAK / INVALID_INVITE_CODE /
 * INVITE_EXPIRED / INVITE_EXHAUSTED, 409 PHONE_ALREADY_REGISTERED) must stay
 * on this page with an inline message instead of tripping the 401 -> /login
 * funnel redirect.
 */
export async function registerParentAccount(payload: RegisterParentPayload): Promise<SmsVerifyResponse> {
  const res = await fetch(`${BUSINESS_API}/auth/register`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  })
  if (!res.ok) throw await parseError(res)
  return (await res.json()) as SmsVerifyResponse
}

/** 访客入口响应：登录响应同形 + `guest` 标记（2026-12-25，客户演示）。 */
export interface GuestEntryResponse extends SmsVerifyResponse {
  guest: boolean
}

/**
 * 访客入口（2026-12-25）：一次调用换一个**独立的**访客家长账号 + JWT——不需要
 * 手机号/邮箱/密码/邀请码。服务端开关默认关闭：未开放 404 GUEST_ENTRY_DISABLED、
 * 当日名额用完 429 GUEST_DAILY_LIMIT_REACHED。
 * Bare fetch（不走 `request`）是有意的：这两种失败要留在 /guest 页内联说明，
 * 不能触发 401 → /login 漏斗（那会把访客送去要手机号的登录页）。也不携带浏览器
 * 里残留的旧令牌——访客身份只由服务端新建。
 */
export async function enterAsGuest(): Promise<GuestEntryResponse> {
  const res = await fetch(`${BUSINESS_API}/auth/guest`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
  })
  if (!res.ok) throw await parseError(res)
  return (await res.json()) as GuestEntryResponse
}

/** `GET /auth/me` 里与「访客会话能否复用」有关的字段。 */
export interface ParentSessionProbe {
  guest?: boolean
  balance_seconds?: number
}

/**
 * 访客页专用：只读探测浏览器里已有的会话，任何失败都安静地当作「没有可复用的
 * 会话」——包括 401（残留的过期令牌就地清掉，但**不**触发 401 → /login 漏斗：
 * 客户今天再点访客链接时，昨天的令牌早已过期，不能因此被送去登录页）。
 */
export async function probeParentSession(): Promise<ParentSessionProbe | null> {
  const token = getParentToken()
  if (!token) return null
  let res: Response
  try {
    res = await fetch(`${BUSINESS_API}/auth/me`, {
      headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
    })
  } catch {
    return null
  }
  if (!res.ok) {
    if (res.status === 401) clearParentToken()
    return null
  }
  try {
    return (await res.json()) as ParentSessionProbe
  } catch {
    return null
  }
}

export async function getLatestConsent(): Promise<ConsentLatest> {
  return request('/consent/latest')
}

/**
 * B3 (ruling R8): the consent page's optional 「你希望 AI 分身怎么称呼你？」
 * answer (trimmed here, ≤12 chars enforced by the input + backend) rides the
 * accept body. A stricter/older backend that refuses the unknown field with
 * 422 falls back to the legacy `{}` body, so acceptance itself never blocks
 * (today's backend ignores unknown fields — this retry is a pure safety net).
 */
export async function acceptConsent(nickname?: string): Promise<ConsentAcceptResponse> {
  const clean = (nickname ?? '').trim()
  const body: Record<string, unknown> = clean ? { nickname: clean } : {}
  try {
    return await request('/consent/accept', { method: 'POST', body: JSON.stringify(body) })
  } catch (error) {
    const apiError = error as ParentApiError
    if (apiError?.status === 422 && clean) {
      return request('/consent/accept', { method: 'POST', body: JSON.stringify({}) })
    }
    throw error
  }
}

export async function withdrawConsent(): Promise<ConsentWithdrawResponse> {
  return request('/consent/withdraw', { method: 'POST', body: JSON.stringify({}) })
}

export interface StreamChatTextOptions {
  /** Wave 12 (Spec 17): "zh-CN" | "yue" | "en" persona pin. */
  language?: string
  /** Wave 14 (Spec 18): recent turns (max 4) for multi-round retrieval rewrite. */
  history?: ChatHistoryTurn[]
  /** Wave 14 (Spec 18): knowledge `minna_meta` frames, never mixed into text. */
  onMeta?: (meta: ChatKnowledgeMeta) => void
  /**
   * Wave 15 (Spec 19): stable per-conversation id sent as the body field
   * `session_id`; the business API relays it to brain as the
   * `X-Minna-Session-ID` header keying the 4-stage dialogue state machine.
   */
  sessionId?: string
}

/**
 * POST /chat/text and stream the SSE reply into `onDelta`.
 * The endpoint is owned by the platform track; a 404 surfaces as a thrown
 * ParentApiError so the page can render a friendly hint.
 * Wave 12 (Spec 17): `language` ("zh-CN" | "yue" | "en") travels with the
 * message so text chat follows the same three-language persona as voice.
 * Wave 14 (Spec 18): optional `history` (recent turns for retrieval rewrite)
 * and an `onMeta` callback for the brain's `minna_meta` frames — knowledge
 * metadata rides the callback and is never appended to the spoken text.
 * Wave 15 (Spec 19): optional `sessionId` rides as body `session_id` so the
 * voice / avatar / text channels share one backend state machine.
 */
export async function streamChatText(
  message: string,
  onDelta: (delta: string) => void,
  options: StreamChatTextOptions = {},
): Promise<void> {
  const body: Record<string, unknown> = { message }
  if (options.language) body.language = options.language
  if (options.history?.length) body.history = options.history
  if (options.sessionId) body.session_id = options.sessionId
  const res = await fetch(`${BUSINESS_API}/chat/text`, {
    method: 'POST',
    headers: authHeaders(),
    body: JSON.stringify(body),
  })
  if (!res.ok || !res.body) {
    const error = await parseError(res)
    handleParentApiFailure(res.status, error.code)
    throw error
  }
  const reader = res.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  const flushLine = (line: string) => {
    const delta = parseSseLine(line, options.onMeta)
    if (delta) onDelta(delta)
  }
  for (;;) {
    const { done, value } = await reader.read()
    if (done) break
    buffer += decoder.decode(value, { stream: true })
    const lines = buffer.split('\n')
    buffer = lines.pop() ?? ''
    for (const line of lines) flushLine(line)
  }
  if (buffer) flushLine(buffer)
}

/**
 * Tolerant SSE reader: OpenAI-style chunks, flat JSON payloads and plain-text
 * lines. `minna_meta` knowledge frames (Wave 14) route to `onMeta` and never
 * come back as reply text.
 */
function parseSseLine(line: string, onMeta?: (meta: ChatKnowledgeMeta) => void): string {
  const trimmed = line.trim()
  if (!trimmed || trimmed.startsWith(':') || trimmed.startsWith('event:') || trimmed.startsWith('id:')) return ''
  if (trimmed === 'data: [DONE]') return ''
  const payload = trimmed.startsWith('data:') ? trimmed.slice(5).trim() : trimmed
  if (!payload) return ''
  try {
    const parsed = JSON.parse(payload) as unknown
    if (typeof parsed === 'string') return parsed
    if (parsed && typeof parsed === 'object') {
      const meta = parseSseKnowledgeMeta(parsed)
      if (meta) {
        onMeta?.(meta)
        return ''
      }
      const chunk = parsed as Record<string, unknown>
      // Brain relays OpenAI chat-completions SSE: choices[0].delta.content
      // (streaming) or choices[0].message.content (single-shot fallback).
      const choices = chunk.choices
      const choice = Array.isArray(choices) ? (choices[0] as Record<string, unknown> | undefined) : undefined
      if (choice) {
        const delta = choice.delta as Record<string, unknown> | undefined
        const message = choice.message as Record<string, unknown> | undefined
        for (const nested of [delta?.content, delta?.reasoning_content, message?.content]) {
          if (typeof nested === 'string') return nested
        }
      }
      for (const key of ['delta', 'content', 'text', 'token', 'answer', 'message']) {
        const value = chunk[key]
        if (typeof value === 'string') return value
      }
    }
    return ''
  } catch {
    return payload
  }
}
