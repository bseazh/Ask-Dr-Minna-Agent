<script setup lang="ts">
// L2 web-voice page (Spec 05 Step 2 / Spec 12 track 2 / Spec 15 track 2): a
// free stage that never touches the face-to-face minute ledger. Flow on
// entry: POST /sessions/admit {audio_only} -> recognised/typed parent turn
// persisted via /sessions/{id}/messages -> /chat/text SSE -> doctor reply
// persisted and spoken.
//
// Wave 9 engines, best first:
//  1. "realtime" - full-duplex WebRTC + /ws/chat against the cv-engine pure
//     audio session (local_image character, avatar_enabled false, never a
//     Baidu room). Live ASR text streams in as draft -> final bubbles, the
//     MiniMax clone voice plays through the remote track, and speaking while
//     the doctor talks barges in. Created WITHOUT the parent identity so the
//     minute-ledger hooks stay silent: the call is genuinely free.
//  2. "vad"      - WeChat / weak-network fallback inside useRealtimeVoice:
//     Web Audio volume threshold, 1.3 s silence auto-stops, the blob goes to
//     /voice/session/turn (Bailian ASR -> brain -> MiniMax clone audio).
//  3. "webspeech" - the legacy in-browser Web Speech API + speechSynthesis,
//     used when neither engine endpoint is reachable.
// Browsers with neither degrade to the typing input; a refused microphone
// permission always surfaces the dedicated guidance block.
import { computed, onMounted, onUnmounted, ref } from 'vue'
import ParentHeader from '../../components/parent/ParentHeader.vue'
import { useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import { useRealtimeVoice } from '../../composables/useRealtimeVoice'
import {
  admitSession,
  finishSession,
  parseChatSSE,
  sendSessionMessage,
  type ParentApiError,
  type SessionMessageRole,
} from '../../services/sessions'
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
const listening = ref(false)
const thinking = ref(false)
const streaming = ref(false)
/** Wave 9: live ASR text is shown BY DEFAULT; the toggle hides it. */
const asrTextOn = ref(true)
const speaking = ref(false)
const voiceSupported = ref(true)
const micDenied = ref(false)
// Spec 16 M-D2: the amber mic note may only appear after the parent actually
// taps the mic button; never on page load, and dismissible.
const micAttempted = ref(false)
const micNoteDismissed = ref(false)
const errorMessage = ref('')
const persistWarning = ref('')
// Wave 8-B input guards: gentle notes for empty submits / over-long drafts
// and for the accidental tap-and-release recording under 0.8 s.
const emptyNote = ref('')
const shortRecording = ref('')

const MAX_INPUT_CHARS = 500

let recognition: SpeechRecognitionLike | null = null
let finalTranscript = ''
let turnId = 0
// Wall-clock start of the voice stage, for the summary duration label.
let voiceStartedAt = 0

// --- Wave 9 realtime engine --------------------------------------------------
const rt = useRealtimeVoice({
  get initialSessionId() {
    return sessionId.value
  },
  onParentUtterance: text => {
    if (!text) return
    void persistTurn('parent', text)
  },
  onDoctorReply: text => {
    if (text) void persistTurn('doctor', text)
  },
})

const realtimeActive = computed(() => rt.phase.value !== 'idle')
const asrDraft = computed(() => rt.draft.value)
const micLevel = computed(() => rt.micLevel.value)
// One gate covers every engine: the legacy Web Speech path and the realtime
// engine's getUserMedia both land here, but only after a deliberate tap.
const micNoteVisible = computed(
  () => micAttempted.value && !micNoteDismissed.value && (micDenied.value || rt.micDenied.value),
)

/** Text bubbles: typed/SSE turns plus the realtime engine's transcript. */
const logTurns = computed(() => {
  const typed = turns.value.map(turn => ({
    key: `typed-${turn.id}`,
    role: turn.role,
    content: turn.content,
  }))
  const live = rt.turns.value
    .filter(turn => turn.final && turn.text)
    .map(turn => ({
      key: `rt-${turn.id}`,
      role: turn.role === 'doctor' ? ('doctor' as const) : ('parent' as const),
      content: turn.text,
    }))
  return [...typed, ...live]
})

const busy = computed(() => thinking.value || streaming.value)
const overLimit = computed(() => draft.value.length > MAX_INPUT_CHARS)
// Balance reads as whole minutes ("约 N 分钟"), not raw seconds. An exhausted
// account must still read 0 — no Math.max floor hiding the drained state.
const remainingMinutesLabel = computed(() =>
  remainingSeconds.value === null
    ? null
    : remainingSeconds.value <= 0
      ? 0
      : Math.ceil(remainingSeconds.value / 60),
)
const canSend = computed(
  () =>
    draft.value.trim().length > 0
    && draft.value.length <= MAX_INPUT_CHARS
    && !busy.value
    && sessionReady.value,
)

const statusLine = computed(() => {
  if (!sessionReady.value) return errorMessage.value || t('parent.voice.preparing')
  if (micNoteVisible.value) return t('parent.voice.denyTitle')
  if (rt.phase.value === 'connecting') return t('parent.voice.rtConnecting')
  if (rt.phase.value === 'thinking') return t('parent.voice.rtThinking')
  if (rt.phase.value === 'speaking') return t('parent.voice.rtSpeaking')
  if (realtimeActive.value) return t('parent.voice.rtListening')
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

// --- Web Speech fallback (legacy engine) ------------------------------------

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

// `interim` feeds the legacy Web Speech engine only; the realtime engine owns
// the shared asrDraft.
const interim = ref('')

function toggleListening() {
  if (ended.value || !sessionReady.value) return
  // Spec 16 M-D2: only a deliberate tap may arm the amber mic note.
  micAttempted.value = true
  micNoteDismissed.value = false
  if (realtimeActive.value) {
    rt.stop()
    rt.rearm()
    return
  }
  // Wave 9: the primary button starts the realtime full-duplex call; a
  // refused mic or a dead handshake flips micDenied / degraded inside rt.
  void rt.start()
}

// --- Speech playback (legacy Web Speech + VAD reply audio) -------------------

function speak(text: string) {
  if (!text) return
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
  rt.bargeIn()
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
  if (realtimeActive.value) {
    rt.stop()
    rt.rearm()
  }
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
  if (realtimeActive.value) rt.stop()
  if (listening.value && recognition) recognition.abort()
  stopSpeaking()
})
</script>

<template>
  <ParentHeader />
  <main class="voice-page">
    <div class="voice-shell">
      <header class="voice-header">
        <div class="voice-avatar-wrap">
          <span class="voice-halo" :class="{ 'voice-halo--live': realtimeActive || listening }" aria-hidden="true">
            <img class="voice-avatar" src="/images/dr-minna-chau.jpeg" alt="" role="img" :aria-label="t('parent.home.avatarAlt')">
          </span>
        </div>
        <h1 class="voice-title">{{ t('parent.voice.title') }}</h1>
        <p class="voice-sub">{{ t('parent.voice.freeSub') }}</p>
        <p class="voice-free-badge" data-testid="voice-free-badge">
          {{ t('parent.voice.rtFreeBadge') }}
        </p>
        <p v-if="remainingMinutesLabel !== null" class="voice-balance">
          {{ t('parent.voice.balanceMin', { n: remainingMinutesLabel }) }}
        </p>
      </header>

      <section class="voice-stage" aria-live="polite">
        <div class="wave" :class="{ 'wave-live': realtimeActive || listening }">
          <span
            v-for="bar in 5"
            :key="bar"
            class="wave-bar"
            :style="realtimeActive ? { height: `${8 + micLevel * 46 * (bar % 2 ? 1 : 0.72)}px` } : undefined"
          />
        </div>
        <p class="voice-status" :class="{ 'voice-status--breathing': thinking || rt.phase.value === 'thinking' }">
          {{ statusLine }}
        </p>
        <p v-if="realtimeActive && rt.phase.value === 'speaking'" class="voice-barge-hint">
          {{ t('parent.voice.rtBargeHint') }}
        </p>
        <p v-if="asrTextOn && asrDraft" class="voice-interim voice-interim--draft">{{ asrDraft }}</p>

        <button
          type="button"
          class="mic"
          :class="{ 'mic-live': realtimeActive || listening }"
          :disabled="!sessionReady || ended"
          data-testid="voice-mic"
          @click="toggleListening"
        >
          {{
            realtimeActive
              ? t('parent.voice.stopRealtime')
              : t('parent.voice.startRealtime')
          }}
        </button>

        <!-- Spec 16 M-D2: soft amber collapsible note UNDER the mic button,
             only after a deliberate tap, typing/presets stay usable. -->
        <div v-if="micNoteVisible" class="mic-note" role="note" data-testid="voice-mic-note">
          <p class="mic-note-copy">{{ t('parent.voice.denyCopy') }}</p>
          <p class="mic-note-hint">{{ t('parent.voice.denyHint') }}</p>
          <button type="button" class="mic-note-dismiss" @click="micNoteDismissed = true">
            {{ t('parent.voice.denyDismiss') }}
          </button>
        </div>
        <!-- TTS fallback notice: the reply is read by the device (soft amber,
             auto-clears). Never silent: failed playback surfaces here too. -->
        <p
          v-else-if="rt.ttsNotice.value"
          class="voice-hint voice-hint--tts"
          role="status"
          data-testid="voice-tts-notice"
        >
          {{ t('parent.voice.ttsFallbackNote') }}
        </p>
        <p v-else-if="rt.degradedNotice.value && realtimeActive" class="voice-hint">
          {{ rt.degradedNotice.value === 'playback_blocked' ? t('parent.voice.rtPlaybackBlocked') : t('parent.voice.rtDegraded') }}
        </p>

        <div class="mic-row">
          <button
            type="button"
            class="ghost"
            :disabled="!realtimeActive || rt.phase.value !== 'speaking'"
            @click="stopSpeaking"
          >
            {{ t('parent.voice.stopSpeaking') }}
          </button>
          <!-- Spec 16 M-D2: dual-state pill replaces the confusing checkbox. -->
          <button
            type="button"
            class="asr-pill"
            data-testid="voice-asr-toggle"
            :aria-pressed="asrTextOn"
            @click="asrTextOn = !asrTextOn"
          >
            {{ asrTextOn ? t('parent.voice.asrHide') : t('parent.voice.asrShow') }}
          </button>
        </div>
        <p v-if="!asrTextOn" class="voice-hint">
          {{ t('parent.voice.asrHiddenHint') }}
        </p>
      </section>

      <section class="preset-rail" :aria-label="t('parent.prompts.voiceBarTitle')">
        <p class="rail-title">{{ t('parent.prompts.voiceBarTitle') }}</p>
        <div class="rail-wrap">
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

      <section class="voice-log" :class="{ 'voice-log--dimmed': !asrTextOn }">
        <p v-if="logTurns.length === 0 && !asrDraft" class="voice-empty">
          {{ t('parent.voice.emptyHint') }}
        </p>
        <p v-if="asrTextOn && asrDraft" class="bubble bubble-parent bubble-draft">{{ asrDraft }}</p>
        <template v-for="turn in logTurns" :key="turn.key">
          <p
            v-if="turn.role === 'parent' && turn.content && turn.content.trim()"
            class="bubble bubble-parent"
          >{{ turn.content }}</p>
          <template v-else-if="turn.role === 'doctor'">
            <!-- Spec 16 M-D2: no empty oval placeholders; a clear thinking
                 bubble while the answer streams in. -->
            <p
              v-if="asrTextOn && turn.content && turn.content.trim()"
              class="bubble bubble-doctor"
            >{{ turn.content }}</p>
            <p v-else-if="asrTextOn && busy && !turn.content.trim()" class="bubble bubble-doctor bubble-thinking">
              {{ t('parent.voice.thinkingBubble') }}
            </p>
            <p v-else-if="!asrTextOn && (turn.content && turn.content.trim())" class="bubble bubble-doctor bubble-hidden">
              {{ t('parent.voice.answeredHidden') }}
            </p>
          </template>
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

      <!-- The end button stays mounted even before the first turn: hiding it
           would trap a parent who never starts talking (Wave 11 review). -->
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
  text-align: center;
}

/* Spec 16 M-D2 stage: Dr Minna's real portrait in a breathing halo ring. */
.voice-avatar-wrap {
  display: flex;
  justify-content: center;
  margin-bottom: 10px;
}

.voice-halo {
  position: relative;
  display: grid;
  place-items: center;
  width: 96px;
  height: 96px;
  border-radius: 50%;
  background: radial-gradient(circle, #e7f2e4 0%, #f6f1e7 72%);
}

.voice-halo::before,
.voice-halo::after {
  content: '';
  position: absolute;
  inset: 0;
  border-radius: 50%;
  border: 1.5px solid rgba(63, 122, 94, 0.35);
  animation: halo-breathe 2.8s ease-in-out infinite;
  pointer-events: none;
}

.voice-halo::after {
  animation-delay: 1.4s;
}

.voice-halo--live::before,
.voice-halo--live::after {
  border-color: rgba(47, 106, 79, 0.55);
  animation-duration: 1.6s;
}

.voice-halo--live::after {
  animation-delay: 0.8s;
}

@keyframes halo-breathe {
  0%,
  100% {
    transform: scale(1);
    opacity: 0.7;
  }
  50% {
    transform: scale(1.18);
    opacity: 0.15;
  }
}

.voice-avatar {
  width: 78px;
  height: 78px;
  border-radius: 50%;
  object-fit: cover;
  box-shadow: 0 6px 18px rgba(27, 67, 50, 0.22);
  display: block;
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

/* Wave 9 free-call badge: the realtime stage never spends the 20-minute
   face-to-face balance. */
.voice-free-badge {
  display: inline-block;
  margin: 10px 0 0;
  border: 1px solid #bfd8c6;
  border-radius: 999px;
  background: #e7f2e4;
  color: #2f6b4c;
  font-size: 11.5px;
  font-weight: 600;
  padding: 5px 12px;
}

/* Spec 16 M-D2: soft amber collapsible mic note (no red alert block). */
.mic-note {
  margin: 12px 0 0;
  border: 1px solid #e6cf9d;
  border-radius: 12px;
  background: #f9f1dd;
  padding: 10px 12px;
  text-align: left;
}

.mic-note-copy {
  margin: 0;
  font-size: 12.5px;
  line-height: 1.6;
  color: #7a5c22;
}

.mic-note-hint {
  margin: 6px 0 0;
  font-size: 11.5px;
  line-height: 1.6;
  color: #96793f;
}

.mic-note-dismiss {
  margin-top: 8px;
  border: none;
  background: transparent;
  padding: 0;
  font-family: inherit;
  font-size: 11.5px;
  color: #8a6d3b;
  text-decoration: underline;
  text-underline-offset: 3px;
  cursor: pointer;
}

/* Spec 16 M-D2: dual-state caption pill. */
.asr-pill {
  border: 1px solid #bfd8c6;
  border-radius: 999px;
  background: #e7f2e4;
  color: #2f6b4c;
  font-family: inherit;
  font-size: 12px;
  font-weight: 600;
  padding: 8px 14px;
  cursor: pointer;
  white-space: nowrap;
}

.asr-pill[aria-pressed='false'] {
  background: #fffdf7;
  border-color: #d6ddcd;
  color: #4d5b52;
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
  height: 56px;
}

.wave-bar {
  width: 5px;
  height: 8px;
  border-radius: 3px;
  background: #9db8a6;
  transition: height 90ms linear;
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

.voice-barge-hint {
  margin: 6px 0 0;
  font-size: 11px;
  color: #2f6b4c;
}

.preset-rail {
  margin-top: 14px;
}

.rail-title {
  margin: 0 0 8px;
  font-size: 12px;
  color: #6b7a70;
}

/* Spec 16 M-D2: presets wrap onto multiple rows; nothing gets clipped. */
.rail-wrap {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  padding-bottom: 4px;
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

.voice-interim--draft {
  color: #7d8a80;
}

.voice-hint {
  margin: 8px 0 0;
  font-size: 11px;
  color: #93a096;
}

.voice-hint--tts {
  border: 1px solid #e6cf9d;
  border-radius: 999px;
  background: #f9f1dd;
  color: #7a5c22;
  padding: 6px 12px;
  align-self: flex-start;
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

.voice-log--dimmed .bubble-doctor {
  background: #f4f2e8;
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

.bubble-draft {
  opacity: 0.72;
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

.bubble-thinking {
  color: #56695d;
  border-style: dashed;
}

.bubble-thinking::after {
  content: '';
  display: inline-block;
  width: 4px;
  height: 4px;
  margin-left: 6px;
  border-radius: 50%;
  background: #7d8a80;
  animation: thinking-dot 1.2s ease-in-out infinite;
}

@keyframes thinking-dot {
  0%,
  100% {
    opacity: 0.25;
  }
  50% {
    opacity: 1;
  }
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
