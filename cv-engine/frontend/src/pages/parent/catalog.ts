/**
 * Catalog domain client for the parent home screen (Spec 04 M3).
 * Fetches the three prototype sections and shared media helpers.
 */
import { mediaUrl, minnaFetch } from './session'

export interface CatalogItem {
  id: string
  section: 'video_library' | 'audio_calm' | 'toolbox'
  category_code: string
  category_label_zh: string
  title_zh: string
  title_en: string
  duration_sec: number
  cos_key: string
  printable_cos_key: string | null
  is_published: boolean
}

export interface VideoCategory {
  category_code: string
  category_label_zh: string
  category_label_en: string
  items: CatalogItem[]
}

export interface HomeCatalog {
  user_id: string
  school_id: string
  remaining_seconds: number
  billing_rule_copy_zh: string
  toolbox_paused_copy_zh: string
  video_library: CatalogItem[]
  video_categories: VideoCategory[]
  audio_calm: CatalogItem[]
  toolbox: CatalogItem[]
}

export interface PlayUrlResponse {
  item_id: string
  play_url: string
  printable_url: string | null
  expires_in_sec: number
  storage_backend: string
  degraded: boolean
}

export async function fetchHomeCatalog(): Promise<HomeCatalog> {
  return minnaFetch<HomeCatalog>('/catalog/home')
}

export async function fetchPlayUrl(itemId: string): Promise<PlayUrlResponse> {
  return minnaFetch<PlayUrlResponse>(`/catalog/items/${encodeURIComponent(itemId)}/play-url`)
}

/** `duration_sec` -> `m:ss` (prototype shows 3:20 next to every title). */
export function formatDuration(seconds: number): string {
  const total = Math.max(0, Math.round(seconds))
  const m = Math.floor(total / 60)
  const s = total % 60
  return `${m}:${String(s).padStart(2, '0')}`
}

export function toMediaUrl(path: string): string {
  return mediaUrl(path)
}
