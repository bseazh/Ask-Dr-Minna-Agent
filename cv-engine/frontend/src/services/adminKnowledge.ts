/**
 * Knowledge backoffice API client (Spec 03 / Wave 1).
 *
 * Talks to the minna-core business API through the Vite proxy
 * (`/business-api` -> 127.0.0.1:18110) and keeps the admin token in
 * localStorage under `minna_admin_token` (separate from the parent token so
 * both roles can be signed in side by side during pilot QA).
 */

const BUSINESS_API = '/business-api/api/v1'

export const ADMIN_TOKEN_KEY = 'minna_admin_token'
/** Wave 9: the signed-in admin role gates the auto-publish whitelist switch. */
export const ADMIN_ROLE_KEY = 'minna_admin_role'

export type AdminRole = 'uploader' | 'reviewer' | 'ops'

export interface AdminApiError extends Error {
  status: number
  code: string
}

export interface AdminLoginResponse {
  access_token: string
  user_id: string
  role: string
  school_id: string
  needs_consent: boolean
}

export interface KnowledgeVersionRow {
  version_id: string
  asset_id: string
  title: string
  asset_type: string
  version_no: number | null
  parse_status: string
  publish_status: string
  license_source: string
  ov_resource_uri: string
  checksum_sha256: string
  uploader_id: string
  created_at: string
}

export interface KnowledgeVersionList {
  versions: KnowledgeVersionRow[]
  count: number
  scope: string
}

export interface KnowledgeReviewEntry {
  id: string
  version_id: string
  reviewer_id: string
  decision: string
  comment: string
  created_at: string
}

export interface KnowledgePreview {
  version_id: string
  asset_id: string
  title: string
  asset_type: string
  license_source: string
  parse_status: string
  publish_status: string
  ov_resource_uri: string
  extracted_preview: string
  uploader_id: string
  checksum_sha256: string
  storage_key: string
  created_at: string
  reviews: KnowledgeReviewEntry[]
}

export interface KnowledgeUploadResult {
  asset_id: string
  version_id: string
  publish_status: string
  parse_status: string
  in_brain_whitelist: boolean
  queued: boolean
  job_id?: string
  storage?: { key: string; checksum_sha256: string; backend: string }
}

export interface KnowledgeReviewResult {
  version_id: string
  publish_status: string
  review_id: string
  in_brain_whitelist: boolean
  ov_delete_queued: boolean
}

export interface InternalSearchHit {
  version_id: string
  title: string
  uri: string
  snippet: string
  score: number
}

export function getAdminToken(): string {
  if (typeof window === 'undefined') return ''
  return window.localStorage.getItem(ADMIN_TOKEN_KEY) ?? ''
}

export function setAdminToken(token: string): void {
  window.localStorage.setItem(ADMIN_TOKEN_KEY, token)
}

export function clearAdminToken(): void {
  if (typeof window === 'undefined') return
  window.localStorage.removeItem(ADMIN_TOKEN_KEY)
}

/** The admin role (uploader/reviewer/ops) saved alongside the token at login. */
export function getAdminRole(): string {
  if (typeof window === 'undefined') return ''
  return window.localStorage.getItem(ADMIN_ROLE_KEY) ?? ''
}

export function setAdminRole(role: string): void {
  if (typeof window === 'undefined') return
  window.localStorage.setItem(ADMIN_ROLE_KEY, role)
}

function authHeaders(extra?: HeadersInit): Record<string, string> {
  const token = getAdminToken()
  const headers: Record<string, string> = {}
  if (token) headers.Authorization = `Bearer ${token}`
  if (extra) Object.assign(headers, extra)
  return headers
}

async function parseError(res: Response): Promise<AdminApiError> {
  let code = ''
  try {
    const body = (await res.clone().json()) as { detail?: { code?: string } | string }
    if (typeof body?.detail === 'object' && body.detail?.code) code = body.detail.code
  } catch {
    // Non-JSON error body: fall back to the bare status code.
  }
  const err = new Error(`API error ${res.status}${code ? ` (${code})` : ''}`) as AdminApiError
  err.status = res.status
  err.code = code
  return err
}

export async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const res = await fetch(`${BUSINESS_API}${path}`, { ...init, headers: authHeaders(init.headers) })
  if (!res.ok) throw await parseError(res)
  return (await res.json()) as T
}

/** Quick backoffice sign-in: dev OTP flow, no consent gate for admin roles. */
export async function adminLogin(phone: string, otp: string, role: AdminRole): Promise<AdminLoginResponse> {
  const res = await fetch(`${BUSINESS_API}/auth/sms/verify`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ phone_e164: phone, otp_code: otp, school_id: 'sz_pilot', role }),
  })
  if (!res.ok) throw await parseError(res)
  const body = (await res.json()) as AdminLoginResponse
  setAdminToken(body.access_token)
  setAdminRole(body.role)
  return body
}

/** Wave 6 admin workbench sign-in: account (username/phone) + password. */
export async function adminPasswordLogin(account: string, password: string): Promise<AdminLoginResponse> {
  const res = await fetch(`${BUSINESS_API}/auth/password/login`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ account, password }),
  })
  if (!res.ok) throw await parseError(res)
  const body = (await res.json()) as AdminLoginResponse
  setAdminToken(body.access_token)
  setAdminRole(body.role)
  return body
}

export function listVersions(scope: 'mine' | 'all' = 'mine', publishStatus?: string): Promise<KnowledgeVersionList> {
  const params = new URLSearchParams({ scope })
  if (publishStatus) params.set('publish_status', publishStatus)
  return request(`/admin/knowledge/versions?${params.toString()}`)
}

export function fetchPreview(versionId: string): Promise<KnowledgePreview> {
  return request(`/admin/knowledge/versions/${versionId}/preview`)
}

/** Inline worker tick so the upload -> parse -> review loop moves without a scheduler. */
export function tickJobs(): Promise<{ job: { job_id: string; status: string } | null; pending: number }> {
  return request('/admin/knowledge/jobs/tick', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' })
}

export function reviewVersion(versionId: string, decision: 'approved' | 'rejected' | 'unpublished', comment = ''): Promise<KnowledgeReviewResult> {
  return request(`/admin/knowledge/versions/${versionId}/review`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ decision, comment }),
  })
}

/** Multipart upload; `text` is used instead of `file` when pasting markdown. */
export async function uploadKnowledge(input: {
  title: string
  assetType: string
  licenseSource: string
  file?: File | null
  text?: string
}): Promise<KnowledgeUploadResult> {
  const form = new FormData()
  form.set('title', input.title)
  form.set('asset_type', input.assetType)
  form.set('license_source', input.licenseSource)
  if (input.file) form.set('file', input.file)
  else if (input.text) {
    form.set('file', new File([input.text], 'pasted.md', { type: 'text/markdown' }))
  }
  const res = await fetch(`${BUSINESS_API}/admin/knowledge/upload`, {
    method: 'POST',
    headers: authHeaders(), // no Content-Type: the browser sets the multipart boundary
    body: form,
  })
  if (!res.ok) throw await parseError(res)
  return (await res.json()) as KnowledgeUploadResult
}

/** Whitelist probe used by ops to see exactly what the brain may retrieve. */
export function fetchWhitelist(): Promise<{ published_uris: string[]; count: number }> {
  return request('/internal/knowledge/whitelist')
}

export function searchKnowledge(query: string, limit = 3): Promise<{ hits: InternalSearchHit[]; count: number }> {
  return request('/internal/knowledge/search', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ query, limit }),
  })
}

// ---- Wave 6 admin workbench: live retrieval test + OpenViking book shelf ----

export interface TestSearchHit {
  title: string
  uri: string
  snippet: string
  score: number | null
  in_whitelist: boolean
}

export interface TestSearchResult {
  hits: TestSearchHit[]
  count: number
  latency_ms: number
  backend: string
}

/** POST /admin/knowledge/test-search — the workbench retrieval tester. */
export function testSearch(query: string, limit = 5): Promise<TestSearchResult> {
  return request('/admin/knowledge/test-search', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ query, limit }),
  })
}

export interface OvResourceEntry {
  uri: string
  size: number
  isDir: boolean
  modTime: string
  abstract: string
}

export interface OvBook {
  uri: string
  slug: string
  title: string
  abstract: string
  updatedAt: string
}

const OV_API = '/openviking-api/api/v1'

function titleFromSlug(slug: string): string {
  const words = slug.replace(/_+/g, ' ').replace(/-([a-z0-9]{8,})$/, '').split(/[\s-]+/)
  const cnLike = /[一-鿿]/.test(slug)
  if (cnLike) return slug
  return words
    .filter(Boolean)
    .map(word => (word.length > 2 ? word[0].toUpperCase() + word.slice(1) : word.toUpperCase()))
    .join(' ')
}

/** GET /fs/ls on the self-hosted OpenViking: the real ingested book shelf. */
export async function listOvBooks(dir = 'viking://resources/parenting-books/'): Promise<OvBook[]> {
  const res = await fetch(`${OV_API}/fs/ls?uri=${encodeURIComponent(dir)}`)
  if (!res.ok) throw await parseError(res)
  const body = (await res.json()) as { status: string; result?: OvResourceEntry[] | null }
  const entries = body.result ?? []
  return entries
    .filter(entry => entry.isDir)
    .map(entry => {
      const slug = entry.uri.replace(/\/+$/, '').split('/').pop() ?? entry.uri
      return {
        uri: entry.uri,
        slug,
        title: titleFromSlug(slug),
        abstract: entry.abstract ?? '',
        updatedAt: entry.modTime ?? '',
      }
    })
}
