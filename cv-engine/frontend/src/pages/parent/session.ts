/**
 * Parent session helpers for the Ask Dr Minna minna-core business API.
 *
 * Keeps the bearer token in localStorage, resolves the minna-core API base
 * (`VITE_MINNA_API_BASE` or the `/minna-api` dev proxy), and turns 401/403
 * gate responses into redirects: expired/revoked -> login,
 * CONSENT_REQUIRED -> consent page (Spec 02 M2 red line).
 */
export const MINNA_API_BASE: string =
  import.meta.env.VITE_MINNA_API_BASE || '/minna-api/api/v1'

const SESSION_KEY = 'minna_parent_session'

export interface ParentSession {
  accessToken: string
  userId: string
  needsConsent: boolean
  balanceSeconds?: number
}

export function loadSession(): ParentSession | null {
  try {
    const raw = localStorage.getItem(SESSION_KEY)
    if (!raw) return null
    const parsed = JSON.parse(raw) as ParentSession
    return parsed.accessToken ? parsed : null
  } catch {
    return null
  }
}

export function saveSession(session: ParentSession): void {
  localStorage.setItem(SESSION_KEY, JSON.stringify(session))
}

export function clearSession(): void {
  localStorage.removeItem(SESSION_KEY)
}

export class MinnaApiError extends Error {
  status: number
  code?: string

  constructor(status: number, code: string | undefined, message: string) {
    super(message)
    this.status = status
    this.code = code
  }
}

export async function minnaFetch<T>(path: string, init?: RequestInit): Promise<T> {
  const session = loadSession()
  const headers = new Headers(init?.headers)
  headers.set('Content-Type', 'application/json')
  if (session?.accessToken) headers.set('Authorization', `Bearer ${session.accessToken}`)

  let res: Response
  try {
    res = await fetch(`${MINNA_API_BASE}${path}`, { ...init, headers })
  } catch {
    throw new MinnaApiError(0, 'NETWORK_UNREACHABLE', '网络不可用 / Network unreachable')
  }
  if (res.status === 401) {
    clearSession()
    redirectTo('/login')
    throw new MinnaApiError(401, 'AUTH_REQUIRED', '登录已失效 / Signed out')
  }
  if (res.status === 403) {
    const detail = await safeError(res)
    if (detail.code === 'CONSENT_REQUIRED') {
      redirectTo('/consent')
    }
    throw new MinnaApiError(403, detail.code, detail.message)
  }
  if (!res.ok) {
    const detail = await safeError(res)
    throw new MinnaApiError(res.status, detail.code, detail.message)
  }
  return (await res.json()) as T
}

async function safeError(res: Response): Promise<{ code: string; message: string }> {
  try {
    const body = (await res.clone().json()) as { detail?: { code?: string } | string }
    if (typeof body?.detail === 'string') return { code: 'HTTP_ERROR', message: body.detail }
    const code = body?.detail?.code
    if (code) return { code, message: `${code}` }
  } catch {
    // fall through to plain text
  }
  return { code: 'HTTP_ERROR', message: `API error ${res.status}` }
}

/**
 * Gate redirects bypass vue-router on purpose: this module is imported by the
 * router itself, so a top-level router import would be circular.
 */
export function redirectTo(path: string): void {
  if (window.location.pathname !== path) {
    window.location.assign(path)
  }
}

/**
 * Signed media URLs already carry their auth token and the full `/api/v1/...`
 * path, so only the server origin (proxy root) is prepended here.
 */
export function mediaUrl(path: string): string {
  if (path.startsWith('http')) return path
  const origin = MINNA_API_BASE.replace(/\/api\/v1$/, '')
  return `${origin}${path}`
}
