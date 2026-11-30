<script setup lang="ts">
// L2 web-voice page (Spec 05 Step 2): a free stage that never touches the
// face-to-face minute ledger. Flow on entry: POST /sessions/admit {audio_only}
// -> recognised/typed parent turn persisted via /sessions/{id}/messages
// -> /chat/text SSE -> doctor reply persisted and spoken with speechSynthesis.
//
// Speech-to-text uses the in-browser Web Speech API (zh-CN) instead of
// MediaRecorder: it returns text directly, so no server-side ASR hop is needed.
// Browsers without it degrade to the typing input automatically. When the
// microphone permission is refused, a dedicated guidance block points the
// parent to the browser/site settings so they can unblock it.
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import {
  admitSession,
  finishSession,
  parseChatSSE,
  sendSessionMessage,
  type ParentApiError,
  type SessionMessageRole,
} from '../../services/sessions'

const { t } = useI18n()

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
const endSummary = ref('')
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

let recognition: SpeechRecognitionLike | null = null
let finalTranscript = ''
let turnId = 0

const busy = computed(() => thinking.value || streaming.value)
const canSend = computed(() => draft.value.trim().length > 0 && !busy.value && sessionReady.value)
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
  if (!recognition || ended.value) return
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

// --- Speech playback -------------------------------------------------------

function speak(text: string) {
  if (!('speechSynthesis' in window) || !text) return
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
  if (!('speechSynthesis' in window)) return
  window.speechSynthesis.cancel()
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
  void submitUtterance(draft.value)
}

async function endSession() {
  if (!sessionId.value || ended.value) return
  stopSpeaking()
  if (listening.value && recognition) recognition.stop()
  try {
    const result = await finishSession(sessionId.value, 0)
    remainingSeconds.value = result.remaining_seconds
    endSummary.value = t('parent.voice.endSummaryFree', { n: result.remaining_seconds })
  } catch {
    endSummary.value = t('parent.voice.endSummaryFreeFallback')
  } finally {
    ended.value = true
  }
}

onMounted(async () => {
  recognition = resolveRecognition()
  voiceSupported.value = recognition !== null
  try {
    const admitted = await admitSession('audio_only')
    sessionId.value = admitted.session_id
    remainingSeconds.value = admitted.remaining_seconds
    sessionReady.value = true
  } catch (error) {
    errorMessage.value = friendlyError(error)
    sessionReady.value = false
  }
})

onUnmounted(() => {
  if (listening.value && recognition) recognition.abort()
  if ('speechSynthesis' in window) window.speechSynthesis.cancel()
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
        <p class="voice-status">{{ statusLine }}</p>
        <p v-if="interim" class="voice-interim">{{ interim }}</p>

        <div v-if="micDenied" class="voice-deny" role="alert">
          <p class="deny-title">{{ t('parent.voice.denyTitle') }}</p>
          <p class="deny-copy">{{ t('parent.voice.denyCopy') }}</p>
          <p class="deny-hint">{{ t('parent.voice.denyHint') }}</p>
        </div>
        <p v-else-if="!voiceSupported" class="voice-hint">
          {{ t('parent.voice.noWebSpeech') }}
        </p>

        <button
          type="button"
          class="mic"
          :class="{ 'mic-live': listening }"
          :disabled="!voiceSupported || !sessionReady || ended"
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

      <p v-if="errorMessage" class="voice-error">{{ errorMessage }}</p>
      <p v-if="persistWarning" class="voice-hint">{{ persistWarning }}</p>

      <form class="voice-form" @submit.prevent="onSend">
        <textarea
          v-model="draft"
          rows="2"
          :placeholder="t('parent.voice.placeholder')"
          @keydown.enter.exact.prevent="onSend"
        />
        <button type="submit" :disabled="!canSend">{{ t('u.send') }}</button>
      </form>

      <footer class="voice-footer">
        <button type="button" class="ghost" :disabled="ended || !sessionReady" @click="endSession">
          {{ ended ? t('parent.voice.ended') : t('parent.voice.endSession') }}
        </button>
        <p v-if="endSummary" class="voice-summary">{{ endSummary }}</p>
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
  flex: 1;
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
