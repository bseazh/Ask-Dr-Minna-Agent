/**
 * L2 real-voice turn client (Spec 12 / Wave 7 track 2).
 *
 * One parent audio turn: POST /voice/session/turn with the MediaRecorder blob.
 * The current contract returns {audio_b64, tts_backend, reply_text, ...}:
 * audio_b64 is the inline base64 MP3 to play, and tts_backend
 * 'client_tts_fallback' means the server could not synthesise (no audio) and
 * the client must read reply_text aloud itself. Legacy shapes (a JSON
 * reply_audio_url, or a raw audio/mpeg stream) stay tolerated while the
 * backend rolls the contract out, and the composable degrades every
 * no-audio/failed-play outcome to on-device speech instead of silence.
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
  /** Base64 MP3 from the current {audio_b64} contract; '' when degraded. */
  replyAudioB64: string
  /** Backend TTS tag, e.g. 'minimax' or 'client_tts_fallback' (no audio). */
  ttsBackend: string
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
      replyAudioB64: '',
      ttsBackend: 'stream',
      sessionId: '',
      remainingSeconds: null,
      parentText: '',
    }
  }

  // Shape 3 (current): JSON contract {audio_b64, tts_backend, reply_text, ...}.
  // The reply audio arrives inline as base64 MP3; tts_backend names the
  // synthesiser and 'client_tts_fallback' means audio_b64 is empty and the
  // client must read the reply aloud itself. Legacy reply_audio_url stays
  // tolerated while the backend rolls the contract out.
  const body = (await res.json()) as Record<string, unknown>
  const num = (value: unknown): number | null =>
    typeof value === 'number' && Number.isFinite(value) ? value : null
  const str = (value: unknown): string => (typeof value === 'string' ? value : '')

  return {
    replyText: str(body.reply_text),
    replyAudioUrl: str(body.reply_audio_url),
    replyAudioBlob: null,
    replyAudioB64: str(body.audio_b64),
    ttsBackend: str(body.tts_backend),
    sessionId: str(body.session_id),
    remainingSeconds: num(body.remaining_seconds),
    parentText: str(body.parent_text),
  }
}
