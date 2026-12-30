// Session launch state: the create-session response fields the call pages
// need, persisted per session id so a reload restores the same call.
// The visual-input, Anam and idle-video fields retired with the engine
// pipelines that produced them (2026-12 cleanup).

import type { CreateSessionResponse } from '../services/api'
import type { PipelineMode } from '../types'

export type SessionAudioInputConfig = NonNullable<CreateSessionResponse['audio_input']>
export type AvatarIdleStrategy = NonNullable<CreateSessionResponse['idle_strategy']>
export type BaiduXilingSessionConfig = NonNullable<CreateSessionResponse['baidu_xiling']>

export interface SessionLaunchState {
  session_id: string
  character_id: string
  mode: PipelineMode
  streaming_mode: string
  return_path?: string
  avatar_enabled?: boolean
  avatar_provider?: string
  /** Phase 6 (FR-019): the page-admitted session-center conversation id —
   * the ledger row AND the brain dialogue key the voice-agent reports against. */
  conversation_id?: string
  idle_strategy?: AvatarIdleStrategy
  audio_input?: SessionAudioInputConfig
  baidu_xiling?: BaiduXilingSessionConfig
  livekit_url?: string
  livekit_token?: string
}

const STORAGE_PREFIX = 'cyberverse.session.launch.'

function storageKey(sessionId: string): string {
  return `${STORAGE_PREFIX}${sessionId}`
}

function getSessionStorage(): Storage | null {
  try {
    return typeof window === 'undefined' ? null : window.sessionStorage
  } catch {
    return null
  }
}

function parseJSON<T>(raw: string): T | undefined {
  if (!raw) return undefined
  try {
    return JSON.parse(raw) as T
  } catch {
    return undefined
  }
}

function normalizeMode(mode: string, fallback: PipelineMode): PipelineMode {
  return mode === 'standard' ? mode : fallback
}

function normalizeReturnPath(path: string): string | undefined {
  const trimmed = path.trim()
  if (!trimmed || !trimmed.startsWith('/') || trimmed.startsWith('//')) {
    return undefined
  }
  return trimmed
}

function normalizeIdleStrategy(strategy: string): AvatarIdleStrategy {
  return strategy === 'silent_inference' ? 'silent_inference' : 'cached_video'
}

export function buildSessionLaunchState(
  response: CreateSessionResponse,
  characterId: string,
  fallbackMode: PipelineMode,
  returnPath?: string,
  conversationId?: string,
): SessionLaunchState {
  return {
    session_id: response.session_id,
    character_id: characterId,
    mode: normalizeMode(response.mode, fallbackMode),
    streaming_mode: response.streaming_mode || 'livekit',
    return_path: returnPath ? normalizeReturnPath(returnPath) : undefined,
    avatar_enabled: response.avatar_enabled,
    avatar_provider: response.avatar_provider,
    conversation_id: conversationId?.trim() || undefined,
    idle_strategy: normalizeIdleStrategy(response.idle_strategy || ''),
    audio_input: response.audio_input,
    baidu_xiling: response.baidu_xiling,
    livekit_url: response.livekit_url,
    livekit_token: response.livekit_token,
  }
}

export function saveSessionLaunchState(state: SessionLaunchState): void {
  const storage = getSessionStorage()
  if (!storage || !state.session_id) return
  storage.setItem(storageKey(state.session_id), JSON.stringify(state))
}

export function loadSessionLaunchState(sessionId: string): SessionLaunchState | null {
  const storage = getSessionStorage()
  if (!storage || !sessionId) return null
  const raw = storage.getItem(storageKey(sessionId))
  if (!raw) return null

  const parsed = parseJSON<Partial<SessionLaunchState>>(raw)
  if (!parsed || parsed.session_id !== sessionId) return null

  return {
    session_id: sessionId,
    character_id: parsed.character_id || '',
    mode: normalizeMode(parsed.mode || '', 'standard'),
    streaming_mode: parsed.streaming_mode || 'livekit',
    return_path: normalizeReturnPath(parsed.return_path || ''),
    // Phase 6 (FR-019): the page-admitted conversation id must survive the
    // storage round-trip — dropping it here left every LiveKit room without
    // the brain dialogue key, so voice turns never reached long-term memory.
    conversation_id: parsed.conversation_id,
    avatar_enabled: parsed.avatar_enabled,
    avatar_provider: parsed.avatar_provider,
    idle_strategy: normalizeIdleStrategy(parsed.idle_strategy || ''),
    audio_input: parsed.audio_input,
    baidu_xiling: parsed.baidu_xiling,
    livekit_url: parsed.livekit_url,
    livekit_token: parsed.livekit_token,
  }
}

export function clearSessionLaunchState(sessionId: string): void {
  const storage = getSessionStorage()
  if (!storage || !sessionId) return
  storage.removeItem(storageKey(sessionId))
}

const TRANSCRIPT_PREFIX = 'cyberverse.call.transcript.'
const MAX_TRANSCRIPT_CHARS = 1500

export function saveCallTranscriptSummary(sessionId: string, transcript: string): void {
  const storage = getSessionStorage()
  const trimmed = transcript.trim()
  if (!storage || !sessionId || !trimmed) return
  storage.setItem(`${TRANSCRIPT_PREFIX}${sessionId}`, trimmed.slice(0, MAX_TRANSCRIPT_CHARS))
}

export function loadCallTranscriptSummary(sessionId: string): string {
  const storage = getSessionStorage()
  if (!storage || !sessionId) return ''
  return (storage.getItem(`${TRANSCRIPT_PREFIX}${sessionId}`) || '').trim()
}

export function clearCallTranscriptSummary(sessionId: string): void {
  const storage = getSessionStorage()
  if (!storage || !sessionId) return
  storage.removeItem(`${TRANSCRIPT_PREFIX}${sessionId}`)
}
