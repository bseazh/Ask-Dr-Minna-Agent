/**
 * Unified admin upload center API client (Spec 13 / Wave 8 track 2).
 *
 * Every upload runs through XMLHttpRequest because `fetch` cannot report
 * upload progress — `xhr.upload.onprogress` is the only way to surface the
 * real byte stream (loaded / total MB) while a 200MB video is in flight.
 * Endpoints follow the Spec 13 backend contract:
 *  - POST /admin/knowledge/upload        (existing; OpenViking ingest queue)
 *  - POST /admin/catalog/videos/upload   (existing; streamed, 200MB cap)
 *  - POST /admin/catalog/audio/upload    (worker-be: file/title_zh/title_en/duration_sec)
 *  - POST /admin/catalog/toolbox/upload  (worker-be: printable_file/demo_file/...)
 *  - GET  /admin/catalog/items?section=  (worker-be: unified admin shelf)
 *  - DELETE /admin/catalog/items/{id}    (worker-be: unpublish, parent home hides it)
 */

import {
  getAdminToken,
  request,
  type AdminApiError,
  type KnowledgeUploadResult,
} from './adminKnowledge'

/**
 * Wave 9 knowledge build pipeline state (Spec 15 T1.1/T2.2): the backend
 * reports what the AV-to-OpenViking job is doing right now. When worker-be's
 * endpoint has not landed yet (404) the upload center degrades to the classic
 * preview polling, so the page stays usable either way.
 */
export type KnowledgePipelineStage =
  | 'uploaded'
  | 'transcribing'
  | 'structuring'
  | 'ingested_ov'
  | 'published'
  | 'failed'

export interface KnowledgePipelineState {
  version_id: string
  stage: KnowledgePipelineStage
  transcript_chars: number
  ov_resource_uri: string
  ov_mode: string
  publish_status: string
  preview_markdown: string
  catalog_item_id: string
}
import {
  fetchVideoPlayUrl,
  toVideoMediaUrl,
  type VideoUploadResult,
} from './adminVideos'

const BUSINESS_API = '/business-api/api/v1'

export type { VideoUploadResult }

export interface AdminProgress {
  loaded: number
  total: number
  percent: number
}

export type ProgressCallback = (progress: AdminProgress) => void

export interface AdminCatalogItem {
  id: string
  section: string
  category_code: string
  category_label_zh: string
  title_zh: string
  title_en: string
  duration_sec: number
  sort_order: number
  has_printable: boolean
  is_published?: boolean
  /** WP3a review gate: pending_review | approved | rejected (older rows: undefined). */
  review_status?: string
  uploader_id?: string | null
  reviewer_id?: string | null
  reviewed_at?: string | null
  review_comment?: string | null
  /** Ops super-admin reviewed their own upload — surfaced for backoffice filtering. */
  self_review?: boolean
  /** WP3b: 'media' | 'article' — articles carry body_zh. */
  content_type?: string
  body_zh?: string | null
  summary_zh?: string | null
  summary_en?: string | null
}

export type ReviewDecision = 'approved' | 'rejected'

export interface CatalogReviewResult {
  item_id: string
  review_status: string
  is_published: boolean
  self_review: boolean
  reviewer_id: string | null
}

export interface AdminArticleInput {
  titleZh: string
  titleEn?: string
  summaryZh?: string
  summaryEn?: string
  bodyZh: string
}

export interface AudioUploadResult {
  uploaded: boolean
  bytes: number
  item: AdminCatalogItem
  play_url: string
}

export interface ToolboxUploadResult {
  uploaded: boolean
  bytes: number
  item: AdminCatalogItem
  demo_play_url: string | null
  printable_url: string | null
}

export interface UnpublishResult {
  item_id: string
  is_published: boolean
}

export interface CatalogDownloadUrlResult {
  download_url: string
  filename: string
  expires_in_sec: number
}

export interface DeleteCatalogResult {
  deleted: boolean
  item_id: string
}

export type CatalogSectionFilter = 'all' | 'video_library' | 'audio_calm' | 'toolbox'

export interface AdminCatalogShelf {
  items: AdminCatalogItem[]
  /** True when the unified admin endpoint is unavailable and /catalog/home stood in. */
  degraded: boolean
}

/**
 * XHR multipart POST with the real `upload.onprogress` byte stream. The admin
 * token is attached manually; the browser fills in the multipart boundary, so
 * no Content-Type header is set here.
 */
function xhrUpload<T>(path: string, form: FormData, onProgress?: ProgressCallback): Promise<T> {
  return new Promise<T>((resolve, reject) => {
    const xhr = new XMLHttpRequest()
    xhr.open('POST', `${BUSINESS_API}${path}`)
    const token = getAdminToken()
    if (token) xhr.setRequestHeader('Authorization', `Bearer ${token}`)
    xhr.upload.onprogress = event => {
      if (!onProgress) return
      const total = event.lengthComputable ? event.total : 0
      onProgress({
        loaded: event.loaded,
        total,
        percent: total > 0 ? Math.min(100, Math.round((event.loaded / total) * 100)) : 0,
      })
    }
    xhr.onload = () => {
      if (xhr.status >= 200 && xhr.status < 300) {
        try {
          resolve(JSON.parse(xhr.responseText) as T)
        } catch {
          resolve(xhr.responseText as unknown as T)
        }
        return
      }
      // Same error shape as the fetch clients (adminKnowledge.parseError) so
      // pages can branch on detail codes like UNSUPPORTED_VIDEO_FORMAT.
      let code = ''
      try {
        const body = JSON.parse(xhr.responseText) as { detail?: { code?: string } | string }
        if (typeof body?.detail === 'object' && body.detail?.code) code = body.detail.code
      } catch {
        // Non-JSON error body: fall back to the bare status code.
      }
      const err = new Error(`API error ${xhr.status}${code ? ` (${code})` : ''}`) as AdminApiError
      err.status = xhr.status
      err.code = code
      reject(err)
    }
    xhr.onerror = () => {
      const err = new Error('Network request failed') as AdminApiError
      err.status = 0
      err.code = 'NETWORK_ERROR'
      reject(err)
    }
    xhr.send(form)
  })
}

/** POST /admin/knowledge/upload — PDF/DOCX/text/AV assets into the ingest queue. */
export function uploadKnowledgeAsset(input: {
  file: File
  title: string
  assetType: string
  licenseSource: string
  /** Wave 9: publish straight onto the brain whitelist once ingestion ends (ops-only switch). */
  autoPublish?: boolean
  /** Wave 9: also mirror the asset onto the parent-facing catalog shelf. */
  alsoPublishCatalog?: boolean
  /** Wave 9: which parent shelf the mirror lands on (video_library / audio_calm / toolbox). */
  catalogSection?: string
  /** Wave 9: explicit category code for the mirrored catalog row. */
  categoryCode?: string
  onProgress?: ProgressCallback
}): Promise<KnowledgeUploadResult> {
  const form = new FormData()
  form.set('file', input.file)
  form.set('title', input.title)
  form.set('asset_type', input.assetType)
  form.set('license_source', input.licenseSource)
  if (input.autoPublish) form.set('auto_publish', 'true')
  if (input.alsoPublishCatalog) form.set('also_publish_catalog', 'true')
  if (input.catalogSection) form.set('catalog_section', input.catalogSection)
  if (input.categoryCode) form.set('category_code', input.categoryCode)
  return xhrUpload('/admin/knowledge/upload', form, input.onProgress)
}

/**
 * GET /admin/knowledge/versions/{id}/pipeline — Wave 9 build-pipeline poll.
 * Returns null when the endpoint has not shipped yet so the caller can fall
 * back to the classic preview polling without surfacing an error.
 */
export async function fetchKnowledgePipeline(versionId: string): Promise<KnowledgePipelineState | null> {
  try {
    return await request<KnowledgePipelineState>(
      `/admin/knowledge/versions/${encodeURIComponent(versionId)}/pipeline`,
    )
  } catch {
    return null
  }
}

/** POST /admin/catalog/videos/upload — streamed MP4/MOV/WEBM, 200MB cap. */
export function uploadVideo(input: {
  file: File
  categoryCode: string
  titleZh: string
  titleEn?: string
  durationSec?: number
  onProgress?: ProgressCallback
}): Promise<VideoUploadResult> {
  const form = new FormData()
  form.set('file', input.file)
  form.set('category_code', input.categoryCode)
  form.set('title_zh', input.titleZh)
  form.set('title_en', input.titleEn || input.titleZh)
  form.set('duration_sec', String(input.durationSec ?? 180))
  return xhrUpload('/admin/catalog/videos/upload', form, input.onProgress)
}

/** POST /admin/catalog/audio/upload — calm audio for the "for tired you" shelf. */
export function uploadAudio(input: {
  file: File
  titleZh: string
  titleEn?: string
  durationSec?: number
  onProgress?: ProgressCallback
}): Promise<AudioUploadResult> {
  const form = new FormData()
  form.set('file', input.file)
  form.set('title_zh', input.titleZh)
  form.set('title_en', input.titleEn || input.titleZh)
  form.set('duration_sec', String(input.durationSec ?? 180))
  return xhrUpload('/admin/catalog/audio/upload', form, input.onProgress)
}

/** POST /admin/catalog/toolbox/upload — printable PDF (required) + demo video. */
export function uploadToolbox(input: {
  printableFile: File
  demoFile?: File | null
  titleZh: string
  titleEn?: string
  durationSec?: number
  onProgress?: ProgressCallback
}): Promise<ToolboxUploadResult> {
  const form = new FormData()
  form.set('printable_file', input.printableFile)
  if (input.demoFile) form.set('demo_file', input.demoFile)
  form.set('title_zh', input.titleZh)
  form.set('title_en', input.titleEn || input.titleZh)
  form.set('duration_sec', String(input.durationSec ?? 150))
  return xhrUpload('/admin/catalog/toolbox/upload', form, input.onProgress)
}

/**
 * GET /admin/catalog/items?section=...&status=... — the unified admin shelf
 * with signed preview links. While worker-be's endpoint is still rolling out
 * (404/405) the public /catalog/home reader stands in: admin tokens pass the
 * consent gate, so the upload center stays fully usable during the parallel
 * delivery.
 */
export async function fetchAdminCatalogItems(
  section: CatalogSectionFilter = 'all',
  status: string = 'published',
): Promise<AdminCatalogShelf> {
  try {
    const body = await request<{ items?: AdminCatalogItem[] } | AdminCatalogItem[]>(
      `/admin/catalog/items?section=${section}&status=${encodeURIComponent(status)}`,
    )
    const items = Array.isArray(body) ? body : (body.items ?? [])
    return { items, degraded: false }
  } catch {
    const home = await request<{
      video_library: AdminCatalogItem[]
      audio_calm: AdminCatalogItem[]
      toolbox: AdminCatalogItem[]
    }>('/catalog/home')
    if (section === 'all') {
      return {
        items: [...home.video_library, ...home.audio_calm, ...home.toolbox],
        degraded: true,
      }
    }
    return { items: home[section] ?? [], degraded: true }
  }
}

/**
 * WP3a: GET /admin/catalog/review-queue — every content kind that still waits
 * for a human decision (videos, calm audio, toolbox sets and articles), oldest
 * first. 403 for parent/uploader roles; the caller surfaces the error text.
 */
export function fetchReviewQueue(): Promise<{ items: AdminCatalogItem[]; count: number }> {
  return request('/admin/catalog/review-queue')
}

/**
 * WP3a: POST /admin/catalog/items/{id}/review — approve or reject. The backend
 * rejects reviewers who are the uploader (403 SELF_APPROVAL_FORBIDDEN) unless
 * they are the ops super admin, whose decision is stamped self_review=true.
 */
export function reviewCatalogItem(
  itemId: string,
  decision: ReviewDecision,
  comment = '',
): Promise<CatalogReviewResult> {
  return request(`/admin/catalog/items/${encodeURIComponent(itemId)}/review`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ decision, comment }),
  })
}

// ---- WP3b: article backoffice (Q-3 图文页: 后台编辑 + 家长阅读页) ----

export interface AdminArticleEntry extends AdminCatalogItem {
  body_zh?: string | null
}

/** GET /admin/catalog/articles — full inventory incl. pending/rejected, with bodies. */
export function fetchAdminArticles(): Promise<{ items: AdminArticleEntry[]; count: number }> {
  return request('/admin/catalog/articles')
}

/** POST /admin/catalog/articles — create; lands pending_review like uploads. */
export function createArticle(input: AdminArticleInput): Promise<{ item: AdminArticleEntry; review_status: string }> {
  return request('/admin/catalog/articles', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      title_zh: input.titleZh,
      title_en: input.titleEn ?? '',
      summary_zh: input.summaryZh ?? '',
      summary_en: input.summaryEn ?? '',
      body_zh: input.bodyZh,
    }),
  })
}

/**
 * PATCH /admin/catalog/articles/{id} — any edit re-enters pending review and
 * parents lose sight of the article until a reviewer approves again.
 */
export function updateArticle(
  itemId: string,
  input: Partial<AdminArticleInput>,
): Promise<{ item: AdminArticleEntry; review_status: string }> {
  const payload: Record<string, string> = {}
  if (input.titleZh !== undefined) payload.title_zh = input.titleZh
  if (input.titleEn !== undefined) payload.title_en = input.titleEn
  if (input.summaryZh !== undefined) payload.summary_zh = input.summaryZh
  if (input.summaryEn !== undefined) payload.summary_en = input.summaryEn
  if (input.bodyZh !== undefined) payload.body_zh = input.bodyZh
  return request(`/admin/catalog/articles/${encodeURIComponent(itemId)}`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  })
}

/** DELETE /admin/catalog/items/{id} — flips is_published; parent home hides it. */
export function unpublishCatalogItem(itemId: string): Promise<UnpublishResult> {
  return request(`/admin/catalog/items/${encodeURIComponent(itemId)}`, { method: 'DELETE' })
}

/** GET /admin/catalog/items/{id}/download-url — 15-min attachment download URL. */
export function fetchCatalogDownloadUrl(itemId: string): Promise<CatalogDownloadUrlResult> {
  return request(`/admin/catalog/items/${encodeURIComponent(itemId)}/download-url`)
}

/** DELETE /admin/catalog/items/{id} — hard-delete DB row, vector index & S3 upload. */
export function deleteCatalogItem(itemId: string): Promise<DeleteCatalogResult> {
  return request(`/admin/catalog/items/${encodeURIComponent(itemId)}`, { method: 'DELETE' })
}

/** Signed streaming link for any catalog row (video/audio/toolbox preview). */
export function fetchCatalogPlayUrl(itemId: string) {
  return fetchVideoPlayUrl(itemId)
}

/** Prefix the business-api proxy so <video>/<audio>/<a href> can use it. */
export function toCatalogMediaUrl(url: string | null): string {
  return toVideoMediaUrl(url)
}
