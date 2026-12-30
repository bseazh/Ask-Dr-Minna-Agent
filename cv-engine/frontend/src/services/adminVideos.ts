/**
 * Admin video content API client (Wave 6).
 *
 * Uploads real MP4 files to the streaming admin endpoint and lists the
 * published video shelf through the parent /catalog/home reader (admin roles
 * pass the consent gate, so no extra admin list endpoint is needed). Playback
 * uses the 15-minute signed play-url, streamed by /catalog/media.
 */

import { getAdminToken, request, type AdminApiError } from './adminKnowledge'

export interface CatalogVideoItem {
  id: string
  section: string
  category_code: string
  category_label_zh: string
  title_zh: string
  title_en: string
  duration_sec: number
  sort_order: number
  has_printable: boolean
}

export interface VideoUploadResult {
  uploaded: boolean
  bytes: number
  item: CatalogVideoItem
  play_url: string
  s3_key?: string | null
  storage_backend?: string
  poster_url?: string | null
  asr_status?: string
  markdown_summary?: string | null
  recommend_scenarios?: string[]
  embedding_indexed?: boolean
}

export interface PlayUrlResult {
  item_id: string
  play_url: string | null
  printable_url: string | null
  expires_in_sec: number
  storage_backend: string
}

export const VIDEO_CATEGORIES = [
  'emotion_behavior',
  'adhd_attention',
  'autism_spectrum',
  'learning_difficulty',
  'screens_games',
  'family_relation',
  'school_issues',
  'adolescence',
] as const

export const CATEGORY_LABELS_ZH: Record<string, string> = {
  emotion_behavior: '情绪与行为',
  adhd_attention: 'ADHD 注意力问题',
  autism_spectrum: '自闭谱系',
  learning_difficulty: '学习困难',
  screens_games: '电子产品与游戏',
  family_relation: '亲子关系',
  school_issues: '学校问题',
  adolescence: '青春期',
}

/** POST /admin/catalog/videos/upload — streamed multipart for 100MB+ files. */
export async function uploadVideo(input: {
  file: File
  categoryCode: string
  titleZh: string
  titleEn?: string
  durationSec?: number
}): Promise<VideoUploadResult> {
  const form = new FormData()
  form.set('file', input.file)
  form.set('category_code', input.categoryCode)
  form.set('title_zh', input.titleZh)
  form.set('title_en', input.titleEn || input.titleZh)
  form.set('duration_sec', String(input.durationSec ?? 180))
  const res = await fetch('/business-api/api/v1/admin/catalog/videos/upload', {
    method: 'POST',
    headers: { Authorization: `Bearer ${getAdminToken()}` }, // browser sets the multipart boundary
    body: form,
  })
  if (!res.ok) throw await parseVideoError(res)
  return (await res.json()) as VideoUploadResult
}

/** GET /catalog/home — reused as the admin-side published shelf reader. */
export async function listPublishedVideos(): Promise<CatalogVideoItem[]> {
  const home = await request<{ video_library: CatalogVideoItem[] }>('/catalog/home')
  return home.video_library ?? []
}

/** GET /catalog/items/{id}/play-url — signed streaming link for <video> tags. */
export function fetchVideoPlayUrl(itemId: string): Promise<PlayUrlResult> {
  return request(`/catalog/items/${encodeURIComponent(itemId)}/play-url`)
}

/** Prefix the business-api proxy for root-relative signed links. */
export function toVideoMediaUrl(url: string | null): string {
  if (!url) return ''
  if (url.startsWith('http://') || url.startsWith('https://')) return url
  if (url.startsWith('/business-api/') || url.startsWith('/api/')) return `/business-api${url}`
  return url
}

async function parseVideoError(res: Response): Promise<AdminApiError> {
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
