// Engine HTTP client. Since the 2026-12 cleanup only the four calls the
// parent funnel needs survive: create/delete session, relayed text and the
// character list. Everything else (components, tasks, knowledge, settings,
// launch config, character CRUD) is retired along with the engine pipelines.

import type { Character, PipelineMode } from '../types'
import { getParentToken } from './parentAuth'

const API_BASE = import.meta.env.VITE_API_BASE || '/api/v1'

async function request<T>(path: string, opts?: RequestInit): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, {
    headers: { 'Content-Type': 'application/json' },
    credentials: 'same-origin',
    ...opts,
  })
  if (!res.ok) {
    let message = `API error ${res.status}: ${path}`
    try {
      const data = await res.clone().json() as { error?: string }
      if (data?.error) message = data.error
    } catch {
      try {
        const text = await res.text()
        if (text) message = text
      } catch {
        // keep default message
      }
    }
    throw new Error(message)
  }
  if (res.status === 204) return undefined as T
  return res.json()
}

export interface CreateSessionResponse {
  session_id: string
  mode: PipelineMode
  streaming_mode: string // "livekit"
  avatar_enabled?: boolean
  avatar_provider?: string
  idle_strategy?: 'cached_video' | 'silent_inference'
  audio_input?: {
    enabled: boolean
  }
  baidu_xiling?: {
    iframe_url: string
    origin: string
    figure_id: string
    camera_id?: string
    width: number
    height: number
    audio_sample_rate: number
    audio_max_pcm_bytes: number
  }
  livekit_url?: string
  livekit_token?: string
  warnings?: string[]
}

export async function createSession(
  characterId: string,
  mode: PipelineMode = 'standard',
  language?: string,
  speakingStyle?: string,
  speechRate?: string,
  parentIdentity?: { userId: string; schoolId: string },
  transport?: { audioOnly?: boolean; streamingMode?: string; conversationId?: string },
): Promise<CreateSessionResponse> {
  // FR-005: the parent bearer token rides the create-session call so the
  // engine can verify the identity server-side; the body identity fields are
  // informational only and the verified identity wins.
  const parentToken = getParentToken()
  return request('/sessions', {
    method: 'POST',
    headers: parentToken ? { Authorization: `Bearer ${parentToken}` } : {},
    body: JSON.stringify({
      character_id: characterId,
      mode,
      ...(language ? { language } : {}),
      ...(speakingStyle ? { speaking_style: speakingStyle } : {}),
      ...(speechRate ? { speech_rate: speechRate } : {}),
      ...(parentIdentity?.userId ? { parent_user_id: parentIdentity.userId } : {}),
      ...(parentIdentity?.schoolId ? { parent_school_id: parentIdentity.schoolId } : {}),
      ...(transport?.audioOnly ? { audio_only: true } : {}),
      ...(transport?.streamingMode ? { streaming_mode: transport.streamingMode } : {}),
      // Phase 6 (FR-019): the session-center conversation id rides the LiveKit
      // participant metadata so the voice-agent reports the ledger lifecycle
      // against the SAME conversation the page admitted. Pointer only — the
      // voice-agent verifies the owner server-side.
      ...(transport?.conversationId ? { conversation_id: transport.conversationId } : {}),
    }),
  })
}

export async function deleteSession(sessionId: string, keepalive = false): Promise<void> {
  const res = await fetch(`${API_BASE}/sessions/${sessionId}`, { method: 'DELETE', keepalive })
  if (!res.ok && res.status !== 404) throw new Error(`Failed to delete session: ${res.status}`)
}

export async function sendMessage(sessionId: string, text: string): Promise<void> {
  return request(`/sessions/${sessionId}/message`, {
    method: 'POST',
    body: JSON.stringify({ text }),
  })
}

export async function getCharacters(): Promise<Character[]> {
  return request('/characters')
}
