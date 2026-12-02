<script setup lang="ts">
// L2 web-voice page (Spec 05 Step 2 / Spec 12 track 2): a free stage that
// never touches the face-to-face minute ledger. Flow on entry:
// POST /sessions/admit {audio_only} -> recognised/typed parent turn persisted
// via /sessions/{id}/messages -> /chat/text SSE -> doctor reply persisted and
// spoken.
//
// Two voice engines, best first:
//  1. "recorder"  - MediaRecorder captures the mic, the blob goes to
//     POST /voice/session/turn (worker-be ASR -> brain -> MiniMax clone
//     voice) and the reply audio plays through <audio>. Works on iOS Safari,
//     Android Chrome and the WeChat in-app browser.
//  2. "webspeech" - the legacy in-browser Web Speech API + speechSynthesis,
//     used automatically when the real-voice endpoint is absent (404) or the
//     network fails.
// Browsers with neither degrade to the typing input; a refused microphone
// permission always surfaces the dedicated guidance block.
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import {
  admitSession,
  finishSession,
  parseChatSSE,
  sendSessionMessage,
  type ParentApiError,
  type SessionMessageRole,
} from '../../services/sessions'
import { voiceSessionTurn } from '../../services/voiceTurn'
import {
  PARENT_PROMPT_PRESETS,
  presetQuestion,
  presetTitle,
} from '../../constants/parentPromptPresets'

const { t, locale } = useI18n()
const router = useRouter()

interface Turn {
  id: number
  role: SessionMessageRole
  content: string
}

// --- Minimal Web Speech API typings (not in lib.dom) -----------------------
interface SpeechAlternative {
  transcript: string
}
interface SpeechResult {
  isFinal: boolean
  0: SpeechAlternative
  length: number
}
interface SpeechResultList {
  length: number
  [index: number]: SpeechResult
}
interface SpeechEvent {
  resultIndex: number
  results: SpeechResultList
}
interface SpeechRecognitionLike {
  lang: string
  continuous: boolean
  interimResults: boolean
  start(): void
  stop(): void
  abort(): void
  onresult: ((event: SpeechEvent) => void) | null
  onerror: ((event: { error?: string }) => void) | null
  onend: (() => void) | null
}
type SpeechRecognitionCtor = new () => SpeechRecognitionLike

const sessionId = ref('')
const sessionReady = ref(false)
const remainingSeconds = ref<number | null>(null)
const ended = ref(false)
const turns = ref<Turn[]>([])
const draft = ref('')
const interim = ref('')
const listening = ref(false)
const thinking = ref(false)
const streaming = ref(false)
const subtitlesOn = ref(false)
const speaking = ref(false)
const voiceSupported = ref(true)
const micDenied = ref(false)
const errorMessage = ref('')
const persistWarning = ref('')
// Wave 8-B input guards: gentle notes for empty submits / over-long drafts
// and for the accidental tap-and-release recording under 0.8 s.
const emptyNote = ref('')
const shortRecording = ref('')

const MAX_INPUT_CHARS = 500
const MIN_RECORD_MS = 800

let recognition: SpeechRecognitionLike | null = null
let finalTranscript = ''
let turnId = 0
// Wall-clock start of the voice stage, for the summary duration label.
let voiceStartedAt = 0
// Wall-clock start of the current MediaRecorder capture, for the too-short guard.
let recorderStartedAt = 0

// --- Real-voice (MediaRecorder) engine state --------------------------------
type VoiceEngine = 'recorder' | 'webspeech'
const voiceEngine = ref<VoiceEngine>('recorder')
let mediaRecorder: MediaRecorder | null = null
let recorderChunks: Blob[] = []
let recorderStream: MediaStream | null = null
let replyAudioEl: HTMLAudioElement | null = null
const lastReplyAudioUrl = ref('')

const busy = computed(() => thinking.value || streaming.value)
const overLimit = computed(() => draft.value.length > MAX_INPUT_CHARS)
const canSend = computed(
  () =>
    draft.value.trim().length > 0
    && draft.value.length <= MAX_INPUT_CHARS
    && !busy.value
    && sessionReady.value,
)
const showAnswer = computed(() => subtitlesOn.value)

const statusLine = computed(() => {
  if (!sessionReady.value) return errorMessage.value || t('parent.voice.preparing')
  if (micDenied.value) return t('parent.voice.denyTitle')
  if (listening.value) return t('parent.voice.listening')
  if (thinking.value) return t('parent.voice.thinking')
  if (streaming.value) return t('parent.voice.answering')
  if (speaking.value) return t('parent.voice.speaking')
  return t('parent.voice.idleHint')
})

function friendlyError(error: unknown): string {
  const apiError = error as ParentApiError
  if (apiError?.status === 0) return t('u.netOffline')
  if (apiError?.status === 404) return t('parent.voice.errEndpointMissing')
  if (apiError?.status === 503 || apiError?.code === 'BRAIN_NOT_CONFIGURED') {
    return t('parent.voice.errBrainWarming')
  }
  if (apiError?.code === 'CONSENT_REQUIRED') return t('parent.voice.errConsent')
  return t('parent.voice.sendFailed')
}

// --- Speech recognition ----------------------------------------------------

function resolveRecognition(): SpeechRecognitionLike | null {
  const scope = window as unknown as {
    SpeechRecognition?: SpeechRecognitionCtor
    webkitSpeechRecognition?: SpeechRecognitionCtor
  }
  const Ctor = scope.SpeechRecognition ?? scope.webkitSpeechRecognition
  if (!Ctor) return null
  const instance = new Ctor()
  instance.lang = 'zh-CN'
  instance.continuous = true
  instance.interimResults = true
  instance.onresult = (event: SpeechEvent) => {
    let pending = ''
    for (let i = event.resultIndex; i < event.results.length; i += 1) {
      const result = event.results[i]
      const text = result[0]?.transcript ?? ''
      if (result.isFinal) finalTranscript += text
      else pending += text
    }
    interim.value = (finalTranscript + pending).trim()
  }
  instance.onerror = (event: { error?: string }) => {
    // Microphone permission refused -> keep the typing input as the fallback
    // and surface a guidance block telling the parent where to unblock it.
    if (event?.error === 'not-allowed' || event?.error === 'service-not-allowed') {
      micDenied.value = true
    }
  }
  instance.onend = () => {
    listening.value = false
    const captured = interim.value.trim()
    finalTranscript = ''
    interim.value = ''
    if (captured) void submitUtterance(captured)
  }
  return instance
}

function toggleListening() {
  if (ended.value || !sessionReady.value) return
  if (voiceEngine.value === 'recorder') {
    if (listening.value) {
      mediaRecorder?.stop()
      return
    }
    if (speaking.value) stopSpeaking()
    void startRecording()
    return
  }
  // Legacy Web Speech engine.
  if (!recognition || !voiceSupported.value) return
  if (listening.value) {
    recognition.stop()
    return
  }
  if (speaking.value) stopSpeaking()
  errorMessage.value = ''
  micDenied.value = false
  finalTranscript = ''
  interim.value = ''
  try {
    recognition.start()
    listening.value = true
  } catch {
    // start() throws when the engine is already running; treat it as a no-op.
    listening.value = false
  }
}

// --- Real-voice engine: MediaRecorder -> /voice/session/turn ----------------

function stopRecorderTracks(): void {
  recorderStream?.getTracks().forEach(track => track.stop())
  recorderStream = null
}

async function startRecording(): Promise<void> {
  errorMessage.value = ''
  micDenied.value = false
  shortRecording.value = ''
  if (!navigator.mediaDevices?.getUserMedia || typeof MediaRecorder === 'undefined') {
    downgradeToWebSpeech(null)
    return
  }
  try {
    recorderStream = await navigator.mediaDevices.getUserMedia({ audio: true })
    const mimeType = MediaRecorder.isTypeSupported('audio/webm')
      ? 'audio/webm'
      : MediaRecorder.isTypeSupported('audio/mp4')
        ? 'audio/mp4'
        : ''
    const recorder = new MediaRecorder(recorderStream, mimeType ? { mimeType } : undefined)
    recorderChunks = []
    recorder.ondataavailable = (event: BlobEvent) => {
      if (event.data.size > 0) recorderChunks.push(event.data)
    }
    recorder.onstop = () => {
      listening.value = false
      stopRecorderTracks()
      const blob = new Blob(recorderChunks, { type: recorder.mimeType || mimeType || 'audio/webm' })
      recorderChunks = []
      // Accidental tap-and-release: keep the blob but nudge instead of
      // spending a round-trip on a sub-second clip.
      const elapsed = recorderStartedAt ? Date.now() - recorderStartedAt : 0
      if (elapsed < MIN_RECORD_MS) {
        shortRecording.value = t('parent.voice.recordingTooShort')
        return
      }
      if (blob.size > 0) void submitVoiceTurn(blob)
    }
    recorder.onerror = () => {
      listening.value = false
    }
    mediaRecorder = recorder
    recorder.start()
    recorderStartedAt = Date.now()
    listening.value = true
  } catch {
    // Permission refused or no microphone -> typing fallback with guidance.
    micDenied.value = true
  }
}

async function submitVoiceTurn(blob: Blob): Promise<void> {
  if (busy.value || ended.value || !sessionReady.value) return
  errorMessage.value = ''
  thinking.value = true

  turnId += 1
  const parentTurn: Turn = { id: turnId, role: 'parent', content: '' }
  turns.value.push(parentTurn)

  try {
    const result = await voiceSessionTurn(blob, sessionId.value || undefined)
    if (result.sessionId && !sessionId.value) sessionId.value = result.sessionId
    if (result.remainingSeconds !== null) remainingSeconds.value = result.remainingSeconds
    parentTurn.content = result.parentText || t('parent.voice.voiceSent')
    if (result.parentText) void persistTurn('parent', result.parentText)

    thinking.value = false
    turnId += 1
    const reply: Turn = { id: turnId, role: 'doctor', content: result.replyText }
    turns.value.push(reply)
    if (!result.replyAudioUrl && !result.replyAudioBlob && !result.replyText) {
      throw new Error('empty voice turn response')
    }
    if (result.replyAudioBlob) {
      rememberReplyAudioUrl(URL.createObjectURL(result.replyAudioBlob))
    } else if (result.replyAudioUrl) {
      rememberReplyAudioUrl(result.replyAudioUrl)
    }
    if (lastReplyAudioUrl.value) {
      void playReplyAudio(lastReplyAudioUrl.value)
    } else {
      speak(result.replyText)
    }
    if (result.replyText) {
      void persistTurn('doctor', result.replyText)
    }
  } catch (error) {
    thinking.value = false
    // The parent's voice turn produced nothing usable; drop the placeholder.
    turns.value = turns.value.filter(turn => turn.id !== parentTurn.id)
    downgradeToWebSpeech(error)
  } finally {
    thinking.value = false
    streaming.value = false
  }
}

function rememberReplyAudioUrl(url: string): void {
  if (lastReplyAudioUrl.value.startsWith('blob:')) URL.revokeObjectURL(lastReplyAudioUrl.value)
  lastReplyAudioUrl.value = url
}

/**
 * Endpoint or network failure: fall back to the in-browser Web Speech engine
 * so the parent can keep talking; text input always remains available.
 */
function downgradeToWebSpeech(error: unknown): void {
  const apiError = error as ParentApiError | null
  const endpointMissing = !error
    || apiError?.status === 0
    || apiError?.status === 404
    || apiError?.status === 501
    || apiError?.status === 502
    || apiError?.status === 503
  if (!endpointMissing) {
    errorMessage.value = t('parent.voice.sendFailed')
    return
  }
  voiceEngine.value = 'webspeech'
  mediaRecorder = null
  recognition = resolveRecognition()
  voiceSupported.value = recognition !== null
  errorMessage.value = t('parent.voice.voiceTurnFallback')
}

// --- Speech playback -------------------------------------------------------

function playReplyAudio(url: string): Promise<void> {
  stopSpeaking()
  const audio = new Audio(url)
  replyAudioEl = audio
  speaking.value = true
  audio.onended = () => {
    speaking.value = false
  }
  audio.onerror = () => {
    speaking.value = false
  }
  return audio.play().catch(() => {
    speaking.value = false
  })
}

function speak(text: string) {
  if (!text) return
  // The MiniMax clone audio from the real-voice engine always wins; the
  // browser voice is the offline fallback (typing + 听一听 flows).
  if (lastReplyAudioUrl.value) {
    void playReplyAudio(lastReplyAudioUrl.value)
    return
  }
  if (!('speechSynthesis' in window)) return
  window.speechSynthesis.cancel()
  const utterance = new SpeechSynthesisUtterance(text)
  utterance.lang = 'zh-CN'
  utterance.rate = 1
  utterance.onend = () => {
    speaking.value = false
  }
  utterance.onerror = () => {
    speaking.value = false
  }
  speaking.value = true
  window.speechSynthesis.speak(utterance)
}

function stopSpeaking() {
  if (replyAudioEl) {
    replyAudioEl.pause()
    replyAudioEl = null
  }
  if ('speechSynthesis' in window) window.speechSynthesis.cancel()
  speaking.value = false
}

// --- Session flow ----------------------------------------------------------

async function persistTurn(role: SessionMessageRole, content: string) {
  if (!sessionId.value) return
  try {
    await sendSessionMessage(sessionId.value, role, content)
    persistWarning.value = ''
  } catch {
    persistWarning.value = t('parent.voice.persistLost')
  }
}

async function submitUtterance(text: string) {
  const message = text.trim()
  if (!message || busy.value || ended.value || !sessionReady.value) return
  errorMessage.value = ''
  draft.value = ''

  turnId += 1
  turns.value.push({ id: turnId, role: 'parent', content: message })
  void persistTurn('parent', message)

  turnId += 1
  const reply: Turn = { id: turnId, role: 'doctor', content: '' }
  turns.value.push(reply)
  thinking.value = true

  try {
    await parseChatSSE(message, delta => {
      thinking.value = false
      streaming.value = true
      reply.content += delta
    })
  } catch (error) {
    errorMessage.value = friendlyError(error)
  } finally {
    thinking.value = false
    streaming.value = false
    const answer = reply.content.trim()
    if (!answer) {
      turns.value = turns.value.filter(turn => turn.id !== reply.id)
    } else {
      speak(answer)
      void persistTurn('doctor', answer)
    }
  }
}

function onSend() {
  const text = draft.value.trim()
  if (!text) {
    // Whitespace-only (or empty) submit: gentle nudge instead of a dead click.
    emptyNote.value = t('parent.inputGuard.empty')
    return
  }
  if (text.length > MAX_INPUT_CHARS) {
    emptyNote.value = t('parent.inputGuard.tooLong')
    return
  }
  void submitUtterance(text)
}

/** Preset chip: send the scenario question straight to the doctor. */
function onPreset(question: string) {
  shortRecording.value = ''
  emptyNote.value = ''
  void submitUtterance(question)
}

async function endSession() {
  if (!sessionId.value || ended.value) return
  stopSpeaking()
  if (listening.value && recognition) recognition.stop()
  // Talk seconds shown on the summary; the L2 stage itself stays free.
  const durationSeconds = voiceStartedAt
    ? Math.max(0, Math.floor((Date.now() - voiceStartedAt) / 1000))
    : 0
  try {
    const result = await finishSession(sessionId.value, 0)
    remainingSeconds.value = result.remaining_seconds
  } catch {
    // finish is best-effort; the summary page is the next stop either way.
  }
  ended.value = true
  // Spec 12: the parent chooses the plan opt-in on the call summary page
  // (default unticked) — nothing is saved without their explicit choice.
  void router.push({
    path: '/parent/call-summary',
    query: {
      session_id: sessionId.value,
      duration_seconds: String(durationSeconds),
    },
  })
}

onMounted(async () => {
  // Real-voice engine first (MediaRecorder + server ASR/clone TTS); browsers
  // without it start on the legacy Web Speech engine.
  const recorderCapable =
    typeof MediaRecorder !== 'undefined' && !!navigator.mediaDevices?.getUserMedia
  voiceEngine.value = recorderCapable ? 'recorder' : 'webspeech'
  recognition = resolveRecognition()
  voiceSupported.value = recognition !== null
  try {
    const admitted = await admitSession('audio_only')
    sessionId.value = admitted.session_id
    remainingSeconds.value = admitted.remaining_seconds
    voiceStartedAt = Date.now()
    sessionReady.value = true
  } catch (error) {
    errorMessage.value = friendlyError(error)
    sessionReady.value = false
  }
})

onUnmounted(() => {
  if (listening.value && mediaRecorder && mediaRecorder.state === 'recording') {
    mediaRecorder.onstop = null
    mediaRecorder.stop()
  }
  stopRecorderTracks()
  if (listening.value && recognition) recognition.abort()
  stopSpeaking()
  if (lastReplyAudioUrl.value.startsWith('blob:')) {
    URL.revokeObjectURL(lastReplyAudioUrl.value)
  }
})
</script>

<template>
  <main class="voice-page">
    <div class="voice-shell">
      <header class="voice-header">
        <p class="voice-kicker">Ask Dr Minna · L2</p>
        <h1 class="voice-title">{{ t('parent.voice.title') }}</h1>
        <p class="voice-sub">{{ t('parent.voice.freeSub') }}</p>
        <p v-if="remainingSeconds !== null" class="voice-balance">
          {{ t('parent.voice.balanceSec', { n: remainingSeconds }) }}
        </p>
      </header>

      <section class="voice-stage" aria-live="polite">
        <div class="wave" :class="{ 'wave-live': listening }">
          <span v-for="bar in 5" :key="bar" class="wave-bar" />
        </div>
        <p class="voice-status" :class="{ 'voice-status--breathing': thinking }">{{ statusLine }}</p>
        <p v-if="interim" class="voice-interim">{{ interim }}</p>

        <div v-if="micDenied" class="voice-deny" role="alert">
          <p class="deny-title">{{ t('parent.voice.denyTitle') }}</p>
          <p class="deny-copy">{{ t('parent.voice.denyCopy') }}</p>
          <p class="deny-hint">{{ t('parent.voice.denyHint') }}</p>
        </div>
        <p v-else-if="voiceEngine === 'webspeech' && !voiceSupported" class="voice-hint">
          {{ t('parent.voice.noWebSpeech') }}
        </p>

        <button
          type="button"
          class="mic"
          :class="{ 'mic-live': listening }"
          :disabled="(voiceEngine === 'webspeech' && !voiceSupported) || !sessionReady || ended"
          @click="toggleListening"
        >
          {{ listening ? t('parent.voice.finishSend') : t('parent.voice.startTalk') }}
        </button>
        <div class="mic-row">
          <button
            type="button"
            class="ghost"
            :disabled="!speaking"
            @click="stopSpeaking"
          >
            {{ t('parent.voice.stopSpeaking') }}
          </button>
          <label class="switch">
            <input v-model="subtitlesOn" type="checkbox" />
            <span>{{ t('parent.voice.subtitles') }}</span>
          </label>
        </div>
        <p v-if="!showAnswer" class="voice-hint">
          {{ t('parent.voice.subtitleHint') }}
        </p>
      </section>

      <section class="preset-rail" :aria-label="t('parent.prompts.voiceBarTitle')">
        <p class="rail-title">{{ t('parent.prompts.voiceBarTitle') }}</p>
        <div class="rail-scroll">
          <button
            v-for="preset in PARENT_PROMPT_PRESETS"
            :key="preset.id"
            type="button"
            class="rail-chip"
            :disabled="!sessionReady || ended || busy"
            @click="onPreset(presetQuestion(preset, locale))"
          >
            {{ presetTitle(preset, locale) }}
          </button>
        </div>
      </section>

      <section class="voice-log">
        <p v-if="turns.length === 0" class="voice-empty">
          {{ t('parent.voice.emptyHint') }}
        </p>
        <template v-for="turn in turns" :key="turn.id">
          <p v-if="turn.role === 'parent'" class="bubble bubble-parent">{{ turn.content }}</p>
          <p v-else-if="showAnswer" class="bubble bubble-doctor">{{ turn.content }}</p>
          <p v-else class="bubble bubble-doctor bubble-hidden">
            {{ thinking || streaming ? '…' : t('parent.voice.answeredHidden') }}
          </p>
        </template>
      </section>

      <p v-if="shortRecording" class="voice-note">{{ shortRecording }}</p>
      <p v-if="errorMessage" class="voice-error">{{ errorMessage }}</p>
      <p v-if="persistWarning" class="voice-hint">{{ persistWarning }}</p>

      <form class="voice-form" @submit.prevent="onSend">
        <div class="voice-input-col">
          <textarea
            v-model="draft"
            rows="2"
            :placeholder="t('parent.voice.placeholder')"
            @keydown.enter.exact.prevent="onSend"
          />
          <div class="voice-input-meta">
            <p v-if="emptyNote" class="voice-note">{{ emptyNote }}</p>
            <span v-else></span>
            <span class="voice-count" :class="{ 'voice-count--over': overLimit }">
              {{ draft.length }} / {{ MAX_INPUT_CHARS }}
            </span>
          </div>
          <p v-if="overLimit" class="voice-note">{{ t('parent.inputGuard.tooLong') }}</p>
        </div>
        <button
          type="submit"
          :disabled="busy || !sessionReady || ended"
          :class="{ 'opacity-40': !canSend }"
        >
          {{ t('u.send') }}
        </button>
      </form>

      <footer class="voice-footer">
        <button type="button" class="ghost" :disabled="ended || !sessionReady" @click="endSession">
          {{ ended ? t('parent.voice.ended') : t('parent.voice.endSession') }}
        </button>
      </footer>
    </div>
  </main>
</template>

<style scoped>
/* Soft green on cream white, 375px mobile-first (Spec 05 Step 2 prototype). */
.voice-page {
  min-height: 100vh;
  background: #f6f1e7;
  color: #33413a;
  font-family: 'Inter', system-ui, -apple-system, sans-serif;
}

.voice-shell {
  margin: 0 auto;
  display: flex;
  min-height: 100vh;
  max-width: 375px;
  flex-direction: column;
  padding: 20px 16px 28px;
}

.voice-header {
  border-bottom: 1px solid #e2dbc9;
  padding-bottom: 12px;
}

.voice-kicker {
  font-size: 11px;
  letter-spacing: 0.18em;
  text-transform: uppercase;
  color: #7d8a80;
  margin: 0;
}

.voice-title {
  font-size: 20px;
  font-weight: 700;
  color: #2f5243;
  margin: 6px 0 4px;
}

.voice-sub {
  font-size: 12px;
  line-height: 1.5;
  color: #6b7a70;
  margin: 0;
}

.voice-balance {
  font-size: 11px;
  color: #93a096;
  margin: 6px 0 0;
}

.voice-stage {
  margin-top: 16px;
  border: 1px solid #e2dbc9;
  border-radius: 16px;
  background: #fffdf7;
  padding: 18px 16px;
  text-align: center;
}

.wave {
  display: flex;
  align-items: flex-end;
  justify-content: center;
  gap: 5px;
  height: 34px;
}

.wave-bar {
  width: 5px;
  height: 8px;
  border-radius: 3px;
  background: #9db8a6;
}

.wave-live .wave-bar {
  animation: wave-bounce 900ms ease-in-out infinite;
  background: #4d8168;
}

.wave-live .wave-bar:nth-child(2) {
  animation-delay: 120ms;
}
.wave-live .wave-bar:nth-child(3) {
  animation-delay: 240ms;
}
.wave-live .wave-bar:nth-child(4) {
  animation-delay: 360ms;
}
.wave-live .wave-bar:nth-child(5) {
  animation-delay: 480ms;
}

@keyframes wave-bounce {
  0%,
  100% {
    height: 8px;
  }
  50% {
    height: 30px;
  }
}

.voice-status {
  margin: 12px 0 0;
  font-size: 13px;
  color: #4d5b52;
}

.voice-status--breathing {
  animation: voice-breathing 1.8s ease-in-out infinite;
}

@keyframes voice-breathing {
  0%,
  100% {
    opacity: 0.45;
  }
  50% {
    opacity: 1;
  }
}

.preset-rail {
  margin-top: 14px;
}

.rail-title {
  margin: 0 0 8px;
  font-size: 12px;
  color: #6b7a70;
}

.rail-scroll {
  display: flex;
  gap: 6px;
  overflow-x: auto;
  padding-bottom: 4px;
  scrollbar-width: thin;
}

.rail-chip {
  flex: none;
  border: 1px solid #d6ddcd;
  border-radius: 999px;
  background: #fffdf7;
  color: #3f7a5e;
  font-size: 12px;
  padding: 7px 13px;
  cursor: pointer;
  white-space: nowrap;
}

.rail-chip:hover:not(:disabled) {
  background: #eef4e6;
}

.rail-chip:disabled {
  color: #b0bab2;
  border-color: #e2dbc9;
  cursor: not-allowed;
}

.voice-note {
  margin: 6px 0 0;
  font-size: 11.5px;
  color: #8a6d3b;
}

.voice-input-col {
  flex: 1;
  min-width: 0;
}

.voice-input-meta {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.voice-count {
  font-size: 10px;
  font-family: 'Azeret Mono', ui-monospace, monospace;
  color: #93a096;
}

.voice-count--over {
  color: #a4543f;
}

.voice-interim {
  margin: 8px 0 0;
  font-size: 13px;
  color: #2f5243;
}

.voice-hint {
  margin: 8px 0 0;
  font-size: 11px;
  color: #93a096;
}

.voice-deny {
  margin: 12px 0 0;
  border: 1px solid #e0cbb8;
  border-radius: 12px;
  background: #f9efe4;
  padding: 10px 12px;
  text-align: left;
}

.deny-title {
  margin: 0;
  font-size: 13px;
  font-weight: 600;
  color: #a4543f;
}

.deny-copy {
  margin: 6px 0 0;
  font-size: 12px;
  line-height: 1.6;
  color: #6d5a4b;
}

.deny-hint {
  margin: 6px 0 0;
  font-size: 11px;
  line-height: 1.6;
  color: #93816f;
}

.mic {
  margin-top: 14px;
  width: 100%;
  min-height: 48px;
  border: none;
  border-radius: 999px;
  background: #3f7a5e;
  color: #fffdf7;
  font-size: 15px;
  font-weight: 600;
  cursor: pointer;
}

.mic:disabled {
  background: #c3cdc5;
  cursor: not-allowed;
}

.mic-live {
  background: #2f5243;
}

.mic-row {
  margin-top: 12px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}

.ghost {
  border: 1px solid #cfd8cf;
  border-radius: 999px;
  background: transparent;
  color: #4d5b52;
  font-size: 12px;
  padding: 8px 14px;
  cursor: pointer;
}

.ghost:disabled {
  color: #b0bab2;
  border-color: #e2dbc9;
  cursor: not-allowed;
}

.switch {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 12px;
  color: #4d5b52;
}

.voice-log {
  flex: 1;
  margin-top: 16px;
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.voice-empty {
  margin: 12px 0;
  text-align: center;
  font-size: 12px;
  color: #93a096;
}

.bubble {
  margin: 0;
  max-width: 88%;
  padding: 8px 12px;
  border-radius: 14px;
  font-size: 13px;
  line-height: 1.55;
  white-space: pre-wrap;
}

.bubble-parent {
  align-self: flex-end;
  background: #dcebdd;
  color: #2f5243;
}

.bubble-doctor {
  align-self: flex-start;
  background: #fffdf7;
  border: 1px solid #e2dbc9;
  color: #33413a;
}

.bubble-hidden {
  color: #7d8a80;
}

.voice-error {
  margin: 10px 0 0;
  font-size: 12px;
  color: #a4543f;
}

.voice-form {
  margin-top: 14px;
  display: flex;
  align-items: flex-end;
  gap: 8px;
}

.voice-form textarea {
  width: 100%;
  box-sizing: border-box;
  resize: none;
  border: 1px solid #e2dbc9;
  border-radius: 12px;
  background: #fffdf7;
  padding: 10px 12px;
  font-size: 13px;
  color: #33413a;
  outline: none;
}

.voice-form textarea:focus {
  border-color: #4d8168;
}

.voice-form button {
  border: none;
  border-radius: 999px;
  background: #3f7a5e;
  color: #fffdf7;
  font-size: 13px;
  font-weight: 600;
  padding: 12px 18px;
  cursor: pointer;
}

.voice-form button:disabled {
  background: #c3cdc5;
  cursor: not-allowed;
}

.voice-footer {
  margin-top: 16px;
  display: flex;
  flex-direction: column;
  gap: 8px;
  align-items: center;
}

.voice-summary {
  margin: 0;
  font-size: 12px;
  color: #2f5243;
  text-align: center;
}
</style>
