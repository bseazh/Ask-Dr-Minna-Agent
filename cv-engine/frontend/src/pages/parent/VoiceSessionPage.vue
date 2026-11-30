<script setup lang="ts">
// L2 web-voice page (Spec 05 Step 2): a free stage that never touches the
// face-to-face minute ledger. Flow on entry: POST /sessions/admit {audio_only}
// -> recognised/typed parent turn persisted via /sessions/{id}/messages
// -> /chat/text SSE -> doctor reply persisted and spoken with speechSynthesis.
//
// Speech-to-text uses the in-browser Web Speech API (zh-CN) instead of
// MediaRecorder: it returns text directly, so no server-side ASR hop is needed.
// Browsers without it degrade to the typing input automatically.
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

const { locale } = useI18n()
const zh = computed(() => locale.value.startsWith('zh'))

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
const errorMessage = ref('')
const persistWarning = ref('')

let recognition: SpeechRecognitionLike | null = null
let finalTranscript = ''
let turnId = 0

const busy = computed(() => thinking.value || streaming.value)
const canSend = computed(() => draft.value.trim().length > 0 && !busy.value && sessionReady.value)
const showAnswer = computed(() => subtitlesOn.value)

const statusLine = computed(() => {
  if (!sessionReady.value) return errorMessage.value || (zh.value ? '正在准备会话…' : 'Preparing your session…')
  if (listening.value) return zh.value ? '正在听你说，再说一次结束并发送。' : 'Listening. Tap again to finish and send.'
  if (thinking.value) return zh.value ? 'Minna 正在想…' : 'Minna is thinking…'
  if (streaming.value) return zh.value ? 'Minna 正在回答…' : 'Minna is answering…'
  if (speaking.value) return zh.value ? '正在播报，可以随时停止。' : 'Speaking. You can stop it anytime.'
  return zh.value ? '按一下开始说话，也可以直接打字。' : 'Tap to talk, or just type.'
})

function friendlyError(error: unknown): string {
  const apiError = error as ParentApiError
  if (apiError?.status === 404) {
    return zh.value
      ? '文本问答端点尚未上线，服务端就绪后即可对话。'
      : 'The text Q&A endpoint is not live yet; chat unlocks once the server ships it.'
  }
  if (apiError?.status === 503 || apiError?.code === 'BRAIN_NOT_CONFIGURED') {
    return zh.value ? 'AI 助手正在准备中，请稍后再试。' : 'The AI assistant is warming up. Please try again shortly.'
  }
  if (apiError?.code === 'CONSENT_REQUIRED') {
    return zh.value ? '请先同意最新免责声明。' : 'Please accept the latest disclaimer first.'
  }
  return zh.value ? '发送失败，请稍后再试。' : 'Sending failed. Please try again later.'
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
  instance.onerror = () => {
    // surfaced through onend: nothing captured -> fall back to typing.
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
    persistWarning.value = zh.value
      ? '这条记录没有保存下来，对话仍在继续。'
      : 'This turn was not saved; the conversation continues.'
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
    endSummary.value = zh.value
      ? `这次网页语音是免费的，没有扣减面对面分钟，剩余 ${result.remaining_seconds} 秒。`
      : `This web-voice session was free: no face-to-face minutes used, ${result.remaining_seconds}s left.`
  } catch {
    endSummary.value = zh.value
      ? '通话已结束。本次网页语音免费，不扣减面对面分钟。'
      : 'Session closed. This web-voice call was free, no face-to-face minutes used.'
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
        <h1 class="voice-title">{{ zh ? '网页语音 · 免费' : 'Web voice · Free' }}</h1>
        <p class="voice-sub">
          {{
            zh
              ? '免费的网页语音，不扣减面对面分钟。'
              : 'Free web voice: it never uses your face-to-face minutes.'
          }}
        </p>
        <p class="voice-balance">
          {{
            remainingSeconds === null
              ? ''
              : zh
                ? `面对面分钟剩余 ${remainingSeconds} 秒`
                : `${remainingSeconds}s of face-to-face minutes left`
          }}
        </p>
      </header>

      <section class="voice-stage" aria-live="polite">
        <div class="wave" :class="{ 'wave-live': listening }">
          <span v-for="bar in 5" :key="bar" class="wave-bar" />
        </div>
        <p class="voice-status">{{ statusLine }}</p>
        <p v-if="interim" class="voice-interim">{{ interim }}</p>
        <p v-if="!voiceSupported" class="voice-hint">
          {{ zh ? '当前浏览器不支持网页语音，可以直接打字。' : 'This browser has no web speech; please type instead.' }}
        </p>

        <button
          type="button"
          class="mic"
          :class="{ 'mic-live': listening }"
          :disabled="!voiceSupported || !sessionReady || ended"
          @click="toggleListening"
        >
          {{ listening ? (zh ? '结束并发送' : 'Finish & send') : zh ? '开始说话' : 'Start talking' }}
        </button>
        <div class="mic-row">
          <button
            type="button"
            class="ghost"
            :disabled="!speaking"
            @click="stopSpeaking"
          >
            {{ zh ? '停止播报' : 'Stop' }}
          </button>
          <label class="switch">
            <input v-model="subtitlesOn" type="checkbox" />
            <span>{{ zh ? '字幕' : 'Subtitles' }}</span>
          </label>
        </div>
        <p v-if="!showAnswer" class="voice-hint">
          {{ zh ? '回答默认只听不说，打开字幕可看文字。' : 'Answers are spoken only; turn on subtitles to read them.' }}
        </p>
      </section>

      <section class="voice-log">
        <p v-if="turns.length === 0" class="voice-empty">
          {{
            zh
              ? '说一句试试，比如：孩子早上不肯起床怎么办？'
              : 'Try asking: how do I handle morning wake-up battles?'
          }}
        </p>
        <template v-for="turn in turns" :key="turn.id">
          <p v-if="turn.role === 'parent'" class="bubble bubble-parent">{{ turn.content }}</p>
          <p v-else-if="showAnswer" class="bubble bubble-doctor">{{ turn.content }}</p>
          <p v-else class="bubble bubble-doctor bubble-hidden">
            {{ thinking || streaming ? '…' : zh ? '已回答，可以听一听。' : 'Answered. Tap listen.' }}
          </p>
        </template>
      </section>

      <p v-if="errorMessage" class="voice-error">{{ errorMessage }}</p>
      <p v-if="persistWarning" class="voice-hint">{{ persistWarning }}</p>

      <form class="voice-form" @submit.prevent="onSend">
        <textarea
          v-model="draft"
          rows="2"
          :placeholder="zh ? '也可以直接打字…' : 'Or type your question…'"
          @keydown.enter.exact.prevent="onSend"
        />
        <button type="submit" :disabled="!canSend">{{ zh ? '发送' : 'Send' }}</button>
      </form>

      <footer class="voice-footer">
        <button type="button" class="ghost" :disabled="ended || !sessionReady" @click="endSession">
          {{ ended ? (zh ? '已结束' : 'Closed') : zh ? '结束通话' : 'End session' }}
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
