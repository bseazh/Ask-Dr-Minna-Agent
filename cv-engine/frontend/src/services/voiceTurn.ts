/**
 * L2 real-voice turn client (Spec 12 / Wave 7 track 2).
 *
 * One parent audio turn: POST /voice/session/turn with the MediaRecorder blob,
 * receives the doctor reply text plus a playable reply audio (URL in JSON, or
 * a raw audio/mpeg stream). The worker-be implementation is developed in
 * parallel, so the parser accepts both shapes and exposes enough state for
 * the page to fall back to the Web Speech flow when the endpoint is absent.
 */

import { getParentToken } from './parentAuth'
import type { ParentApiError } from './parentAuth'

const BUSINESS_API = '/business-api/api/v1'

export interface VoiceTurnResult {
  /** Doctor reply text (may be empty for stream-only responses). */
  replyText: string
  /** Signed play URL when the backend returned JSON with reply_audio_url. */
  replyAudioUrl: string
  /** Raw audio blob when the backend streamed audio/mpeg directly. */
  replyAudioBlob: Blob | null
  sessionId: string
  remainingSeconds: number | null
  /** Parent transcript echoed back by ASR when available. */
  parentText: string
}

function parseError(res: Response): Promise<ParentApiError> {
  return (async () => {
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
  })()
}

/**
 * Upload one recorded turn. Blob MIME follows the MediaRecorder pick in the
 * page (audio/webm on Chromium/Android, audio/mp4 on iOS Safari).
 */
export async function voiceSessionTurn(audio: Blob, sessionId?: string): Promise<VoiceTurnResult> {
  const form = new FormData()
  const ext = audio.type.includes('mp4') ? 'm4a' : 'webm'
  form.set('audio', audio, `turn.${ext}`)
  if (sessionId) form.set('session_id', sessionId)

  const headers: Record<string, string> = {}
  const token = getParentToken()
  if (token) headers.Authorization = `Bearer ${token}`

  const res = await fetch(`${BUSINESS_API}/voice/session/turn`, {
    method: 'POST',
    headers,
    body: form,
  })
  if (!res.ok) throw await parseError(res)

  const contentType = res.headers.get('content-type') ?? ''

  // Shape 2: the backend streams the MiniMax clone audio straight back.
  if (contentType.startsWith('audio/')) {
    return {
      replyText: '',
      replyAudioUrl: '',
      replyAudioBlob: await res.blob(),
      sessionId: '',
      remainingSeconds: null,
      parentText: '',
    }
  }

  // Shape 1: JSON contract {reply_text, reply_audio_url?, session_id?, ...}.
  // Extra fields (parent_text) are tolerated for forward compatibility.
  const body = (await res.json()) as Record<string, unknown>
  const num = (value: unknown): number | null =>
    typeof value === 'number' && Number.isFinite(value) ? value : null
  const str = (value: unknown): string => (typeof value === 'string' ? value : '')

  return {
    replyText: str(body.reply_text),
    replyAudioUrl: str(body.reply_audio_url),
    replyAudioBlob: null,
    sessionId: str(body.session_id),
    remainingSeconds: num(body.remaining_seconds),
    parentText: str(body.parent_text),
  }
}
