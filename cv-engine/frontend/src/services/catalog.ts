/**
 * Parent home catalog API client (Spec 04 / Wave 2).
 *
 * Reads the free content area (video library, calm audio, toolbox) plus the
 * remaining face-to-face seconds, and asks minna-core for 15-minute signed
 * media links. Error handling mirrors parentAuth: 401 -> /login,
 * 403 CONSENT_REQUIRED -> /consent (via handleParentApiFailure).
 *
 * Signed links come back root-relative (e.g. /api/v1/catalog/media?...);
 * `toMediaUrl` prefixes the Vite business-api proxy so <video>/<audio>/<a
 * download> tags can use them directly.
 */

import { getParentToken, handleParentApiFailure, type ParentApiError } from './parentAuth'

const BUSINESS_API = '/business-api/api/v1'

export type CatalogSection = 'video_library' | 'audio_calm' | 'toolbox'

export interface CatalogItem {
  id: string
  section: CatalogSection | string
  category_code: string
  category_label_zh: string
  title_zh: string
  title_en: string
  duration_sec: number
  sort_order: number
  has_printable: boolean
  /**
   * Spec 16 M-C1/M-C2: rich-media fields added by the backend in parallel.
   * Optional here so the page degrades gracefully (gradient poster + generic
   * summary) while the seed pipeline catches up.
   */
  cover_url?: string | null
  summary_zh?: string | null
  summary_en?: string | null
}

export interface HomeCatalog {
  user_id: string
  school_id: string
  remaining_seconds: number
  billing_rule_copy_zh: string
  billing_rule_note_zh: string
  video_category_order: string[]
  video_library: CatalogItem[]
  audio_calm: CatalogItem[]
  toolbox: CatalogItem[]
}

export interface PlayUrlResponse {
  item_id: string
  section: CatalogSection | string
  play_url: string | null
  printable_url: string | null
  expires_in_sec: number
  expires_at: string
  storage_backend: string
}

function authHeaders(): Record<string, string> {
  const headers: Record<string, string> = { 'Content-Type': 'application/json' }
  const token = getParentToken()
  if (token) headers.Authorization = `Bearer ${token}`
  return headers
}

function toApiError(error: unknown): ParentApiError {
  // fetch() only rejects on network failure; surface it as status 0 so pages
  // can offer an offline retry state.
  const err = new Error('Network request failed') as ParentApiError
  err.status = 0
  err.code = 'NETWORK_ERROR'
  if (error instanceof Error) err.message = error.message
  return err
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

async function request<T>(path: string): Promise<T> {
  let res: Response
  try {
    res = await fetch(`${BUSINESS_API}${path}`, { headers: authHeaders() })
  } catch (error) {
    throw toApiError(error)
  }
  if (!res.ok) {
    const error = await parseError(res)
    handleParentApiFailure(res.status, error.code)
    throw error
  }
  return (await res.json()) as T
}

/** GET /catalog/home — three blocks plus the remaining face-to-face seconds. */
export async function fetchHomeCatalog(): Promise<HomeCatalog> {
  return request<HomeCatalog>('/catalog/home')
}

/** GET /catalog/items/{id}/play-url — 15-minute signed links (900s). */
export async function fetchPlayUrl(itemId: string): Promise<PlayUrlResponse> {
  return request<PlayUrlResponse>(`/catalog/items/${encodeURIComponent(itemId)}/play-url`)
}

/** Prefix the business-api proxy for root-relative signed links. */
export function toMediaUrl(url: string | null): string {
  if (!url) return ''
  if (url.startsWith('http://') || url.startsWith('https://')) return url
  if (url.startsWith('/business-api/') || url.startsWith('/api/')) return `/business-api${url}`
  return url
}

/** 200 -> "3:20", as shown next to every video and audio title. */
export function formatDuration(seconds: number): string {
  const total = Math.max(0, Math.round(seconds))
  const minutes = Math.floor(total / 60)
  const rest = total % 60
  return `${minutes}:${String(rest).padStart(2, '0')}`
}

/** Remaining whole minutes shown above the talk button. */
export function remainingMinutes(seconds: number): number {
  return Math.max(0, Math.ceil(seconds / 60))
}

// ---- WP3b: parent article reader (Q-3 图文页) ----

export interface ParentArticle {
  id: string
  section: string
  title_zh: string
  title_en: string
  summary_zh?: string | null
  summary_en?: string | null
  cover_url?: string | null
  /** Only present on the detail endpoint; the list omits bodies. */
  body_zh?: string | null
}

/** GET /catalog/articles — approved+published articles, newest first, no bodies. */
export function fetchParentArticles(): Promise<{ articles: ParentArticle[]; count: number }> {
  return request('/catalog/articles')
}

/** GET /catalog/articles/{id} — one article with its body; unapproved -> 404. */
export function fetchParentArticle(itemId: string): Promise<{ article: ParentArticle }> {
  return request(`/catalog/articles/${encodeURIComponent(itemId)}`)
}

// ---- Plan 1: Post-call video recommendations (POST /catalog/recommend) ----

export interface RecommendedVideoItem {
  id: string
  title_zh: string
  title_tw: string
  title_en: string
  category_code: string
  duration_seconds: number
  language: string
  language_fallback: boolean
  reason: string
  cover_url: string | null
  play_url: string | null
}

export interface RecommendVideosRequest {
  session_id?: string | null
  conversation_id?: string | null
  query?: string | null
  locale: string
  voice_language?: string | null
  limit?: number
}

export interface RecommendVideosResponse {
  items: RecommendedVideoItem[]
  query_summary: string
}

/** POST /catalog/recommend — 3-layer hybrid post-call video recommendations. */
export async function fetchRecommendedVideos(
  payload: RecommendVideosRequest,
): Promise<RecommendVideosResponse> {
  let res: Response
  try {
    res = await fetch(`${BUSINESS_API}/catalog/recommend`, {
      method: 'POST',
      headers: authHeaders(),
      body: JSON.stringify(payload),
    })
  } catch (error) {
    throw toApiError(error)
  }
  if (!res.ok) {
    const error = await parseError(res)
    handleParentApiFailure(res.status, error.code)
    throw error
  }
  return (await res.json()) as RecommendVideosResponse
}
