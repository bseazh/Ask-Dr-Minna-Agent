<script setup lang="ts">
// L2 web-voice page (Spec 05 Step 2 / Spec 17 Wave 12 FE-1): a free stage that
// never touches the face-to-face minute ledger.
//
// Wave 12 reshapes the whole voice stack: the ONLY engine is the LiveKit room.
// The page admits the free business session, then rides useLiveKitVoice —
// a cv-engine pure-audio session minted with `streaming_mode: 'livekit'`,
// the parent mic published into the room, and the Dr Minna MiniMax clone
// voice played back from the subscribed remote track. Subtitles and the
// conversation state stream over /ws/chat/{sessionId}.
//
// Everything else is gone on purpose: no browser Web Speech API, no bare
// WebRTC, no REST recording fallback. When the channel fails (refused mic,
// dead room, dropped network) a gentle cream-green retry card explains what
// happened and how to recover — the call NEVER degrades to a robotic
// browser voice.
//
// Wave 12 FE-2 adds the three-language selector (普通话 / 粵語 / English):
// free to switch before and after a call, strictly locked while a call is
// live. The chosen language rides every backend call (session creation,
// typed questions) and is stored so the text chat and avatar prep pages
// stay on the same voice.
import { computed, onMounted, onUnmounted, ref } from 'vue'
import ParentHeader from '../../components/parent/ParentHeader.vue'
import { useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import { useLiveKitVoice, type LiveKitVoiceFailure } from '../../composables/useLiveKitVoice'
import {
  admitSession,
  finishSession,
  parseChatSSE,
  sendSessionMessage,
  type ParentApiError,
  type SessionMessageRole,
} from '../../services/sessions'
import {
  VOICE_LANGUAGES,
  saveVoiceLanguage,
  storedVoiceLanguage,
  type VoiceLanguage,
} from '../../constants/voiceLanguages'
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

const sessionId = ref('')
const sessionReady = ref(false)
const admitFailed = ref(false)
const remainingSeconds = ref<number | null>(null)
const ended = ref(false)
const turns = ref<Turn[]>([])
const draft = ref('')
const thinking = ref(false)
const streaming = ref(false)
/** Wave 9: live ASR text is shown BY DEFAULT; the toggle hides it. */
const asrTextOn = ref(true)
const errorMessage = ref('')
const persistWarning = ref('')
// Wave 8-B input guard: gentle note for empty submits / over-long drafts.
const emptyNote = ref('')

const MAX_INPUT_CHARS = 500

let turnId = 0
// Wall-clock start of the voice stage, for the summary duration label.
let voiceStartedAt = 0

// --- Wave 12 LiveKit engine ---------------------------------------------------
const lk = useLiveKitVoice({
  onParentUtterance: text => {
    if (!text) return
    void persistTurn('parent', text)
  },
  onDoctorReply: text => {
    if (text) void persistTurn('doctor', text)
  },
})

const remoteAudioEl = ref<HTMLAudioElement | null>(null)

// --- Wave 12 three-language selector --------------------------------------------
const language = ref<VoiceLanguage>(storedVoiceLanguage())

/** Locked while a call is live (connecting / listening / thinking / speaking). */
const languageLocked = computed(() => lk.active.value)

const languageDescKey = computed(() => {
  if (language.value === 'yue') return 'parent.voice.langDescYue'
  if (language.value === 'en') return 'parent.voice.langDescEn'
  return 'parent.voice.langDescZhCN'
})

function onPickLanguage(code: VoiceLanguage) {
  // A live call pins the language server-side; the locked selector must not
  // react at all, so the switch only ever happens from the unlocked state.
  if (languageLocked.value || code === language.value) return
  language.value = code
  saveVoiceLanguage(code)
}

// --- transcript bubbles ---------------------------------------------------------

/** Text bubbles: typed/SSE turns plus the LiveKit engine's transcript. */
const logTurns = computed(() => {
  const typed = turns.value.map(turn => ({
    key: `typed-${turn.id}`,
    role: turn.role,
    content: turn.content,
  }))
  const live = lk.turns.value
    .filter(turn => turn.text)
    .map(turn => ({
      key: `lk-${turn.id}`,
      role: turn.role === 'doctor' ? ('doctor' as const) : ('parent' as const),
      content: turn.text,
    }))
  return [...typed, ...live]
})

const asrDraft = computed(() => lk.draft.value)
const micLevel = computed(() => lk.micLevel.value)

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
  if (!sessionReady.value && !admitFailed.value) return t('parent.voice.preparing')
  if (lk.reconnecting.value) return t('parent.voice.reconnecting')
  if (lk.phase.value === 'connecting') return t('parent.voice.rtConnecting')
  if (lk.phase.value === 'thinking') return t('parent.voice.rtThinking')
  if (lk.phase.value === 'speaking') return t('parent.voice.rtSpeaking')
  if (lk.active.value) return t('parent.voice.rtListening')
  if (thinking.value) return t('parent.voice.thinking')
  if (streaming.value) return t('parent.voice.answering')
  return t('parent.voice.idleHint')
})

// --- retry card (the ONLY failure UX; never a silent downgrade) ------------------

const retryFailure = computed<LiveKitVoiceFailure | ''>(() =>
  lk.phase.value === 'error' ? lk.failure.value : '',
)

const retryCardVisible = computed(() => retryFailure.value !== '' || admitFailed.value)

const retryIconKind = computed(() => {
  if (admitFailed.value) return 'channel'
  if (retryFailure.value === 'mic_denied') return 'mic'
  if (retryFailure.value === 'network_lost') return 'network'
  return 'channel'
})

const retryTitle = computed(() => {
  if (admitFailed.value) return t('parent.voice.errChannelTitle')
  switch (retryFailure.value) {
    case 'mic_denied':
      return t('parent.voice.errMicTitle')
    case 'network_lost':
      return t('parent.voice.errNetworkTitle')
    case 'room_connect_failed':
    case 'session_unavailable':
    case 'internal':
    default:
      return t('parent.voice.errChannelTitle')
  }
})

const retryCopy = computed(() => {
  if (admitFailed.value) return errorMessage.value || t('parent.voice.errChannelCopy')
  switch (retryFailure.value) {
    case 'mic_denied':
      return t('parent.voice.errMicCopy')
    case 'network_lost':
      return t('parent.voice.errNetworkCopy')
    case 'room_connect_failed':
      return t('parent.voice.errRoomCopy')
    case 'session_unavailable':
    case 'internal':
    default:
      return t('parent.voice.errChannelCopy')
  }
})

const retryHint = computed(() => (retryFailure.value === 'mic_denied' ? t('parent.voice.errMicHint') : ''))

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

async function admit() {
  try {
    const admitted = await admitSession('audio_only')
    sessionId.value = admitted.session_id
    remainingSeconds.value = admitted.remaining_seconds
    voiceStartedAt = Date.now()
    sessionReady.value = true
    admitFailed.value = false
    errorMessage.value = ''
  } catch (error) {
    errorMessage.value = friendlyError(error)
    sessionReady.value = false
    admitFailed.value = true
  }
}

// --- call controls ---------------------------------------------------------------

async function startCall() {
  if (ended.value || !sessionReady.value) return
  await lk.start(language.value)
}

/** Primary button during a live call: drop the room, keep the session page. */
function stopCall() {
  lk.stop()
}

/** Retry card button: re-admit the session or rejoin the room. */
function onRetry() {
  if (admitFailed.value) {
    void admit()
    return
  }
  void startCall()
}

// --- typed input (pre-call: business text chat; in-call: engine text_input) ------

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

  // Inside a live call the typed line rides the engine WebSocket so the
  // doctor answers out loud through the same MiniMax voice.
  if (lk.active.value) {
    turnId += 1
    turns.value.push({ id: turnId, role: 'parent', content: message })
    void persistTurn('parent', message)
    lk.sendTextInput(message)
    return
  }

  // Outside a call this is plain text chat against the same brain — text
  // only, never a synthesised voice (Spec 17: no browser speech, ever).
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
    }, language.value)
  } catch (error) {
    errorMessage.value = friendlyError(error)
  } finally {
    thinking.value = false
    streaming.value = false
    const answer = reply.content.trim()
    if (!answer) {
      turns.value = turns.value.filter(turn => turn.id !== reply.id)
    } else {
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

/** Preset chip: ask the scenario question straight away. */
function onPreset(question: string) {
  emptyNote.value = ''
  void submitUtterance(question)
}

async function endSession() {
  if (!sessionId.value || ended.value) return
  // Full hangup: drop the LiveKit room (+ its engine session via the
  // composable), close the business session at 0 billed seconds — the L2
  // stage is genuinely free.
  lk.stop()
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
  lk.setRemoteAudioElement(remoteAudioEl.value)
  await admit()
})

onUnmounted(() => {
  lk.stop()
})
</script>

<template>
  <ParentHeader />
  <main class="voice-page">
    <div class="voice-shell">
      <header class="voice-header">
        <div class="voice-avatar-wrap">
          <span class="voice-halo" :class="{ 'voice-halo--live': lk.active.value }" aria-hidden="true">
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

      <!-- Wave 12 FE-2: three-language selector. Free before/after a call,
           strictly locked (disabled + lock icon) while a call is live. -->
      <section class="lang-card" data-testid="voice-lang-switcher">
        <div class="lang-head">
          <span class="lang-title">{{ t('parent.voice.langLabel') }}</span>
          <span v-if="languageLocked" class="lang-lock" data-testid="voice-lang-locked">
            <svg class="lang-lock-icon" viewBox="0 0 24 24" aria-hidden="true">
              <rect x="5" y="10.5" width="14" height="9.5" rx="2.5" fill="#bfd8c6" stroke="#2f5243" stroke-width="1.6" />
              <path d="M8 10.5V8a4 4 0 0 1 8 0v2.5" fill="none" stroke="#2f5243" stroke-width="1.8" stroke-linecap="round" />
              <circle cx="12" cy="15.2" r="1.5" fill="#2f5243" />
            </svg>
            {{ t('parent.voice.langLocked') }}
          </span>
        </div>
        <div class="lang-seg" role="radiogroup" :aria-label="t('parent.voice.langLabel')">
          <button
            v-for="opt in VOICE_LANGUAGES"
            :key="opt.code"
            type="button"
            role="radio"
            class="lang-seg-btn"
            :class="{ 'lang-seg-btn--active': language === opt.code }"
            :disabled="languageLocked"
            :aria-checked="language === opt.code"
            :data-testid="`voice-lang-option-${opt.code}`"
            @click="onPickLanguage(opt.code)"
          >
            {{ opt.label }}
          </button>
        </div>
        <p class="lang-desc" data-testid="voice-lang-desc">
          {{ languageLocked ? t('parent.voice.langLocked') : t(languageDescKey) }}
        </p>
      </section>

      <section class="voice-stage" aria-live="polite">
        <div class="wave" :class="{ 'wave-live': lk.active.value }">
          <span
            v-for="bar in 5"
            :key="bar"
            class="wave-bar"
            :style="lk.active.value ? { height: `${8 + micLevel * 46 * (bar % 2 ? 1 : 0.72)}px` } : undefined"
          />
        </div>
        <p class="voice-status" :class="{ 'voice-status--breathing': thinking || lk.phase.value === 'thinking' }">
          {{ statusLine }}
        </p>
        <p v-if="lk.active.value && lk.phase.value === 'speaking'" class="voice-barge-hint">
          {{ t('parent.voice.rtBargeHint') }}
        </p>
        <p v-if="lk.reconnecting.value" class="voice-hint voice-hint--warn" data-testid="voice-reconnecting">
          {{ t('parent.voice.reconnecting') }}
        </p>
        <p v-if="lk.playbackBlocked.value" class="voice-hint voice-hint--warn" data-testid="voice-playback-blocked">
          <button type="button" class="resume-link" @click="lk.resumePlayback()">
            {{ t('parent.voice.resumeAudio') }}
          </button>
        </p>
        <p v-if="asrTextOn && asrDraft" class="voice-interim voice-interim--draft">{{ asrDraft }}</p>

        <!-- Dr Minna's clone voice plays through this element; visually hidden
             but real (autoplay + playsinline for Safari / mobile). -->
        <audio ref="remoteAudioEl" autoplay playsinline class="voice-remote-audio" data-testid="voice-audio" />

        <button
          v-if="!lk.active.value"
          type="button"
          class="mic"
          :disabled="!sessionReady || ended"
          data-testid="voice-mic"
          @click="startCall"
        >
          <svg class="mic-icon" viewBox="0 0 24 24" aria-hidden="true">
            <rect x="9" y="3" width="6" height="11" rx="3" fill="#e7f2e4" stroke="#fffdf7" stroke-width="1.4" />
            <path d="M5.5 11.5a6.5 6.5 0 0 0 13 0" fill="none" stroke="#fffdf7" stroke-width="1.8" stroke-linecap="round" />
            <path d="M12 18v3" stroke="#fffdf7" stroke-width="1.8" stroke-linecap="round" />
          </svg>
          {{ t('parent.voice.startRealtime') }}
        </button>
        <button
          v-else
          type="button"
          class="mic mic-live"
          data-testid="voice-mic"
          @click="stopCall"
        >
          <svg class="mic-icon" viewBox="0 0 24 24" aria-hidden="true">
            <path d="M4 9.5c4.8-3.4 11.2-3.4 16 0" fill="none" stroke="#e7f2e4" stroke-width="1.8" stroke-linecap="round" />
            <rect x="7.5" y="13" width="9" height="6" rx="2" fill="#e7f2e4" />
          </svg>
          {{ t('parent.voice.stopRealtime') }}
        </button>

        <!-- Wave 12: the ONLY failure UX. A gentle cream-green retry card with
             real guidance — never a silent downgrade to a robotic voice. -->
        <div v-if="retryCardVisible" class="retry-card" role="alert" data-testid="voice-retry-card">
          <span class="retry-icon" aria-hidden="true">
            <svg v-if="retryIconKind === 'mic'" viewBox="0 0 24 24">
              <rect x="9" y="3" width="6" height="11" rx="3" fill="#bfd8c6" stroke="#2f5243" stroke-width="1.5" />
              <path d="M5.5 11.5a6.5 6.5 0 0 0 13 0" fill="none" stroke="#2f5243" stroke-width="1.7" stroke-linecap="round" />
              <path d="M4 4l16 16" stroke="#a4543f" stroke-width="1.7" stroke-linecap="round" />
            </svg>
            <svg v-else-if="retryIconKind === 'network'" viewBox="0 0 24 24">
              <path d="M4 10.5a12 12 0 0 1 16 0" fill="none" stroke="#2f5243" stroke-width="1.7" stroke-linecap="round" />
              <path d="M7 14a8 8 0 0 1 10 0" fill="none" stroke="#2f5243" stroke-width="1.7" stroke-linecap="round" />
              <circle cx="12" cy="18" r="1.6" fill="#2f5243" />
              <path d="M4 4l16 16" stroke="#a4543f" stroke-width="1.7" stroke-linecap="round" />
            </svg>
            <svg v-else viewBox="0 0 24 24">
              <path d="M12 3.5 21 19.5H3Z" fill="#bfd8c6" stroke="#2f5243" stroke-width="1.5" stroke-linejoin="round" />
              <path d="M12 9v4.2" stroke="#2f5243" stroke-width="1.7" stroke-linecap="round" />
              <circle cx="12" cy="16.4" r="1.2" fill="#2f5243" />
            </svg>
          </span>
          <p class="retry-title">{{ retryTitle }}</p>
          <p class="retry-copy">{{ retryCopy }}</p>
          <p v-if="retryHint" class="retry-hint">{{ retryHint }}</p>
          <button type="button" class="retry-btn" data-testid="voice-retry-btn" @click="onRetry">
            <svg class="retry-btn-icon" viewBox="0 0 24 24" aria-hidden="true">
              <path d="M19 12a7 7 0 1 1-2.05-4.95" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" />
              <path d="M17.5 3.5v4h-4" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" />
            </svg>
            {{ t('parent.voice.retry') }}
          </button>
        </div>

        <div class="mic-row">
          <button
            type="button"
            class="ghost"
            :disabled="!lk.active.value || lk.phase.value !== 'speaking'"
            @click="lk.bargeIn()"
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

      <p v-if="persistWarning" class="voice-hint">{{ persistWarning }}</p>
      <!-- Typed-question failures (no active call): text-level hint only, the
           cream-green retry card is reserved for the voice channel itself. -->
      <p v-if="errorMessage && !retryCardVisible" class="voice-error">{{ errorMessage }}</p>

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

/* Wave 9 free-call badge: the LiveKit stage never spends the 20-minute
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

.voice-balance {
  font-size: 11px;
  color: #93a096;
  margin: 6px 0 0;
}

/* Wave 12 FE-2: three-language selector card. */
.lang-card {
  margin-top: 14px;
  border: 1px solid #e2dbc9;
  border-radius: 16px;
  background: #fffdf7;
  padding: 12px 14px;
}

.lang-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.lang-title {
  font-size: 12px;
  font-weight: 600;
  color: #4d5b52;
}

.lang-lock {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  font-size: 10.5px;
  color: #6b7a70;
}

.lang-lock-icon {
  width: 13px;
  height: 13px;
  flex: none;
}

.lang-seg {
  margin-top: 9px;
  display: flex;
  gap: 6px;
}

.lang-seg-btn {
  flex: 1;
  min-height: 38px;
  border: 1px solid #d6ddcd;
  border-radius: 12px;
  background: #fffdf7;
  color: #4d5b52;
  font-family: inherit;
  font-size: 13px;
  font-weight: 600;
  cursor: pointer;
  transition: background 0.15s ease, border-color 0.15s ease;
}

.lang-seg-btn:hover:not(:disabled) {
  border-color: #3f7a5e;
  background: #eef4e6;
}

.lang-seg-btn--active {
  border-color: #3f7a5e;
  background: #e7f2e4;
  color: #2f5243;
}

.lang-seg-btn:disabled {
  cursor: not-allowed;
  color: #93a096;
  background: #f4f2e8;
  border-color: #e2dbc9;
}

.lang-seg-btn--active:disabled {
  color: #4d5b52;
  background: #eef2e4;
  border-color: #d6ddcd;
}

.lang-desc {
  margin: 8px 0 0;
  font-size: 11px;
  line-height: 1.5;
  color: #93a096;
}

.voice-stage {
  margin-top: 14px;
  border: 1px solid #e2dbc9;
  border-radius: 16px;
  background: #fffdf7;
  padding: 18px 16px;
  text-align: center;
}

/* The clone-voice sink: rendered but never shown; autoplay + playsinline
   keep Safari and mobile browsers playing within the tap gesture. */
.voice-remote-audio {
  position: absolute;
  width: 1px;
  height: 1px;
  opacity: 0;
  pointer-events: none;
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

/* Wave 12: cream-green retry card — the only failure UX on the page. */
.retry-card {
  margin: 14px 0 0;
  border: 1px solid #bfd8c6;
  border-radius: 14px;
  background: #e7f2e4;
  padding: 14px;
  text-align: center;
}

.retry-icon svg {
  width: 30px;
  height: 30px;
  display: block;
  margin: 0 auto;
}

.retry-title {
  margin: 8px 0 0;
  font-size: 14px;
  font-weight: 700;
  color: #2f5243;
}

.retry-copy {
  margin: 6px 0 0;
  font-size: 12.5px;
  line-height: 1.6;
  color: #44614f;
}

.retry-hint {
  margin: 6px 0 0;
  font-size: 11.5px;
  line-height: 1.6;
  color: #6b7a70;
}

.retry-btn {
  margin-top: 10px;
  display: inline-flex;
  align-items: center;
  gap: 6px;
  border: none;
  border-radius: 999px;
  background: #3f7a5e;
  color: #fffdf7;
  font-family: inherit;
  font-size: 13px;
  font-weight: 600;
  padding: 9px 18px;
  cursor: pointer;
}

.retry-btn-icon {
  width: 14px;
  height: 14px;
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

.voice-hint--warn {
  border: 1px solid #e6cf9d;
  border-radius: 999px;
  background: #f9f1dd;
  color: #7a5c22;
  padding: 6px 12px;
}

.resume-link {
  border: none;
  background: transparent;
  padding: 0;
  font-family: inherit;
  font-size: 11px;
  font-weight: 600;
  color: #7a5c22;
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

.mic {
  margin-top: 14px;
  width: 100%;
  min-height: 48px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 8px;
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

.mic-icon {
  width: 18px;
  height: 18px;
  flex: none;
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
</style>
