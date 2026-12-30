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
// Phase 6 (FR-019/FR-027): the page hands the session-center conversation id
// to the LiveKit room and the voice-agent reports the ledger lifecycle
// (first-utterance / tick / finish). The browser no longer reports duration:
// closing the page mid-call still leaves a complete ledger row.
//
// Wave 13 UX reshape (this file):
//   entry  → pick a language, tap a preset chip to START the call with that
//            question (presets vanish the moment a call/report takes over),
//            or tap the big mic to start with a blank slate.
//   call   → immersive stage: PC = left rail (avatar / status / controls)
//            + right transcript column; mobile = single column with the
//            transcript in the middle. No preset chips during a call.
//   report → on hangup the in-memory transcript goes to the Brain via
//            POST /sessions/{id}/report and renders as a small card
//            (core concern + suggestions + one communication line) with
//            copy / retry / re-chat. Nothing is persisted server-side.
import { computed, onMounted, onUnmounted, ref } from 'vue'
import ParentHeader from '../../components/parent/ParentHeader.vue'
import AiIdentityBadge from '../../components/parent/AiIdentityBadge.vue'
import { useI18n } from 'vue-i18n'
import { useLiveKitVoice, type LiveKitTurn, type LiveKitVoiceFailure } from '../../composables/useLiveKitVoice'
import {
  admitSession,
  generateSessionReport,
  parseChatSSE,
  sendSessionMessage,
  type ParentApiError,
  type SessionMessageRole,
} from '../../services/sessions'
import { buildHistoryWindow, type ChatKnowledgeCitation } from '../../services/knowledge'
import {
  fetchRecommendedVideos,
  formatDuration,
  toMediaUrl,
  type RecommendedVideoItem,
} from '../../services/catalog'
import CitationPill from '../../components/parent/CitationPill.vue'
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

interface Turn {
  id: number
  role: SessionMessageRole
  content: string
  /** WP5 (O7): knowledge references behind this reply; nothing renders when absent. */
  citations?: ChatKnowledgeCitation[]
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
interface LogTurn {
  key: string
  role: SessionMessageRole
  content: string
  citations?: ChatKnowledgeCitation[]
}

const logTurns = computed<LogTurn[]>(() => {
  const typed = turns.value.map(turn => ({
    key: `typed-${turn.id}`,
    role: turn.role,
    content: turn.content,
    citations: turn.citations,
  }))
  const live: LogTurn[] = lk.turns.value
    .filter(turn => turn.text)
    .map((turn: LiveKitTurn) => ({
      key: `lk-${turn.id}`,
      role: turn.role === 'doctor' ? ('doctor' as const) : ('parent' as const),
      content: turn.text,
      citations: turn.citations,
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

// --- Wave 13 view state machine ---------------------------------------------------

/** A call is live (or being established / reconnected). */
const callActive = computed(
  () => lk.active.value || lk.phase.value === 'connecting' || lk.reconnecting.value,
)

/** Which top-level view the page renders: entry stage / live call / report. */
const viewState = computed<'entry' | 'call' | 'report'>(() => {
  if (reportVisible.value) return 'report'
  if (callActive.value) return 'call'
  return 'entry'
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
  if (ended.value || reportVisible.value || !sessionReady.value) return
  // Phase 6 (FR-019): the LiveKit room carries the session-center conversation
  // id so the voice-agent reports the ledger lifecycle against THIS session.
  await lk.start(language.value, sessionId.value)
}

/**
 * Preset chip in the entry stage: start the call AND open with that question
 * right away. The chips disappear the moment the call goes live (Wave 13).
 */
async function startCallWithQuestion(question: string) {
  if (ended.value || reportVisible.value || callActive.value || !sessionReady.value) return
  emptyNote.value = ''
  // Room first: a failed start (mic refused / dead room) must leave the
  // entry stage clean — the retry card explains, no stranded question bubble.
  const ok = await lk.start(language.value, sessionId.value)
  if (!ok) return
  turnId += 1
  turns.value.push({ id: turnId, role: 'parent', content: question })
  void persistTurn('parent', question)
  // The room + subtitle socket are up; the doctor greets, then answers the
  // preset question out loud through the same clone voice.
  lk.sendTextInput(question)
}

/** Primary in-call button: hang up and show the summary report card. */
async function hangupAndReport() {
  if (reportVisible.value) return
  lk.stop()
  // Phase 6 (FR-027): the browser no longer reports duration. The voice-agent
  // owns the ledger lifecycle (first-utterance / tick / finish with the real
  // end reason), so closing the page mid-call still settles the ledger row.
  // durationSeconds below is display-only for the summary card.
  const durationSeconds = voiceStartedAt
    ? Math.max(0, Math.floor((Date.now() - voiceStartedAt) / 1000))
    : 0
  ended.value = true
  await showReport(durationSeconds)
}

// --- Wave 13 report card -----------------------------------------------------------

const reportVisible = ref(false)
const reportLoading = ref(false)
const reportFailed = ref(false)
const reportText = ref('')
const copiedReport = ref(false)
let reportTranscript: { language: string; duration_seconds: number; transcript: SessionReportTurnPayload[] } | null = null

/**
 * The Brain returns three labeled sections (核心困扰 / 建议 / 沟通话术).
 * Brain 的口语风格门禁可能把换行压成一行、并把标签转成繁体（粵語会话），
 * 所以解析同时兼容：繁简标签、行首与行内、建议用分号分隔或 - bullet。
 * Any structural surprise falls back to the raw text escape hatch.
 */
const REPORT_LABEL_RE = {
  concern: /核心困[擾扰][：:]\s*([\s\S]*?)(?=(?:核心困[擾扰]|建[议議]|[溝沟]通[话話]術|沟通话术)[：:]|$)/,
  suggestions: /建[议議][：:]\s*([\s\S]*?)(?=(?:核心困[擾扰]|建[议議]|[溝沟]通[话話]術|沟通话术)[：:]|$)/,
  script: /(?:[溝沟]通[话話]術|沟通话术)[：:]\s*([\s\S]+)$/,
} as const

const reportConcern = computed(() =>
  reportText.value.match(REPORT_LABEL_RE.concern)?.[1]?.trim().replace(/^[。．.]+/, '') ?? '',
)

const reportSuggestions = computed(() => {
  const raw = reportText.value.match(REPORT_LABEL_RE.suggestions)?.[1]?.trim() ?? ''
  if (!raw) return []
  const bullets = raw
    .split('\n')
    .filter(line => /^\s*[-·•]\s+/.test(line))
    .map(line => line.replace(/^\s*[-·•]\s+/, '').trim())
  if (bullets.length) return bullets
  return raw
    .split(/[；;\n]+/)
    .map(part => part.trim())
    .filter(Boolean)
})

const reportScript = computed(() =>
  reportText.value.match(REPORT_LABEL_RE.script)?.[1]?.trim() ?? '',
)

type SessionReportTurnPayload = { role: 'parent' | 'doctor'; text: string }

function buildReportPayload(durationSeconds: number) {
  return {
    language: language.value,
    duration_seconds: durationSeconds,
    transcript: logTurns.value
      .filter(turn => turn.content.trim())
      .map(turn => ({
        role: turn.role === 'doctor' ? ('doctor' as const) : ('parent' as const),
        text: turn.content.trim().slice(0, 2000),
      })),
  }
}

async function showReport(durationSeconds: number) {
  const payload = buildReportPayload(durationSeconds)
  // Fewer than 2 real turns has nothing to summarise — end quietly instead
  // of showing a card that would say nothing.
  if (payload.transcript.length < 2) return
  reportTranscript = payload
  reportVisible.value = true
  reportLoading.value = true
  reportFailed.value = false
  // Recommendations load in parallel with the Brain summary, non-blocking.
  void loadRecommendations()
  try {
    const res = await generateSessionReport(sessionId.value, payload)
    reportText.value = res.report
  } catch {
    reportFailed.value = true
  } finally {
    reportLoading.value = false
  }
}

async function retryReport() {
  if (!reportTranscript) return
  reportLoading.value = true
  reportFailed.value = false
  try {
    const res = await generateSessionReport(sessionId.value, reportTranscript)
    reportText.value = res.report
  } catch {
    reportFailed.value = true
  } finally {
    reportLoading.value = false
  }
}

async function copyReport() {
  if (!reportText.value) return
  try {
    await navigator.clipboard.writeText(reportText.value)
    copiedReport.value = true
    setTimeout(() => {
      copiedReport.value = false
    }, 1600)
  } catch {
    // Clipboard denied (e.g. HTTP context): leave the button silent, the
    // text stays selectable in the card.
  }
}

// --- Post-chat video recommendations (mirror CallSummaryPage: non-blocking & fail-closed) ---
// The L2 voice session keeps its transcript in memory only (chat_messages is
// not written on this path), so the in-memory logTurns double as the recall
// query: DB turns win when present, the live transcript is the fallback.
const recLoading = ref(false)
const recItems = ref<RecommendedVideoItem[]>([])
const activeVideo = ref<RecommendedVideoItem | null>(null)

function recTitleOf(item: RecommendedVideoItem): string {
  if (locale.value === 'zh-TW') return item.title_tw || item.title_zh || item.title_en
  if (locale.value.startsWith('en')) return item.title_en || item.title_zh || item.title_tw
  return item.title_zh || item.title_tw || item.title_en
}

function recFallbackLabel(item: RecommendedVideoItem): string {
  const lang = (item.language || '').toLowerCase()
  if (lang === 'zh' || lang === 'zh-cn') return t('parent.summary.recFallbackMandarin')
  return t('parent.summary.recFallbackOther')
}

function openVideo(item: RecommendedVideoItem): void {
  if (!item.play_url) return
  activeVideo.value = item
}

function closeVideo(): void {
  activeVideo.value = null
}

/** Join the live transcript into one query string (parent + doctor turns, capped).
 *  Typed turns and the LiveKit engine's own transcript can carry the same
 *  utterance twice (preset-chip open, ASR echo), so de-dupe identical text. */
function transcriptAsQuery(): string {
  const seen = new Set<string>()
  const lines: string[] = []
  for (const turn of logTurns.value) {
    const text = turn.content.trim()
    if (!text || seen.has(text)) continue
    seen.add(text)
    lines.push(text)
  }
  return lines.join('\n').slice(0, 1500)
}

async function loadRecommendations(): Promise<void> {
  const query = transcriptAsQuery()
  if (!sessionId.value && !query) return
  recLoading.value = true
  try {
    const res = await fetchRecommendedVideos({
      session_id: sessionId.value || null,
      conversation_id: null,
      query: query || null,
      locale: locale.value,
      voice_language: language.value,
      limit: 3,
    })
    recItems.value = Array.isArray(res.items) ? res.items.slice(0, 3) : []
  } catch {
    // Fail-closed: hide recommendations cleanly on any error.
    recItems.value = []
  } finally {
    recLoading.value = false
  }
}

/** Report card action: wipe this session's transcript and start fresh. */
async function restartChat() {
  lk.clearTranscript()
  turns.value = []
  draft.value = ''
  emptyNote.value = ''
  errorMessage.value = ''
  persistWarning.value = ''
  ended.value = false
  reportVisible.value = false
  reportLoading.value = false
  reportFailed.value = false
  reportText.value = ''
  reportTranscript = null
  recItems.value = []
  activeVideo.value = null
  sessionReady.value = false
  await admit()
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
  if (!message || busy.value || ended.value || reportVisible.value || !sessionReady.value) return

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
  const parentId = turnId
  turns.value.push({ id: parentId, role: 'parent', content: message })
  void persistTurn('parent', message)

  turnId += 1
  const replyId = turnId
  turns.value.push({ id: replyId, role: 'doctor', content: '' })
  // Grab the REACTIVE proxy back from the array, never mutate the raw
  // literal: raw writes don't notify Vue, so the logTurns computed would keep
  // serving its cached empty copy and the reply bubble would never render.
  const stored = turns.value[turns.value.length - 1]
  if (!stored) return
  thinking.value = true
  // Wave 14 (Spec 18): prior turns ride along for context; the current
  // parent turn stays OUT — the brain appends the message itself.
  const history = buildHistoryWindow(turns.value.filter(turn => turn.id < parentId))

  try {
    // WP5 (O7): the brain's minna_meta frames ride the onMeta callback —
    // citations land on this reply's bubble, never on the spoken text.
    await parseChatSSE(message, delta => {
      thinking.value = false
      streaming.value = true
      stored.content += delta
    }, {
      language: language.value,
      history,
      onMeta: meta => {
        if (meta.stage === 'citations' && meta.citations?.length) {
          stored.citations = meta.citations
        }
      },
    })
  } catch (error) {
    errorMessage.value = friendlyError(error)
  } finally {
    thinking.value = false
    streaming.value = false
    const answer = stored.content.trim()
    if (!answer) {
      turns.value = turns.value.filter(turn => turn.id !== replyId)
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

onMounted(async () => {
  lk.setRemoteAudioElement(remoteAudioEl.value)
  await admit()
})

onUnmounted(() => {
  lk.stop()
})
</script>

<template>
  <!-- 满屏舞台页：无底部导航可让位（A2 删除），头部仍发布 --parent-header-h。 -->
  <ParentHeader />
  <main class="voice-page" :class="`voice-page--${viewState}`">
    <div class="voice-shell">
      <!-- The clone-voice sink lives at the page root so it stays mounted in
           every view state; autoplay + playsinline for Safari / mobile. -->
      <audio ref="remoteAudioEl" autoplay playsinline class="voice-remote-audio" data-testid="voice-audio" />

      <!-- ============================== REPORT ============================== -->
      <section v-if="viewState === 'report'" class="report-card" data-testid="voice-report-card" aria-live="polite">
        <header class="report-head">
          <span class="report-icon" aria-hidden="true">
            <svg viewBox="0 0 24 24">
              <path d="M6 3.5h9.5L19 7v13.5H6Z" fill="var(--color-mint-panel)" stroke="var(--color-checklist-title)" stroke-width="1.5" stroke-linejoin="round" />
              <path d="M9 11h7M9 14.5h7M9 18h4" stroke="var(--color-checklist-title)" stroke-width="1.5" stroke-linecap="round" />
            </svg>
          </span>
          <h2 class="report-title">{{ t('parent.voice.reportTitle') }}</h2>
        </header>

        <div v-if="reportLoading" class="report-loading">
          <span class="report-loading-dot" />
          <span class="report-loading-dot" />
          <span class="report-loading-dot" />
          <p>{{ t('parent.voice.reportLoading') }}</p>
        </div>

        <template v-else-if="!reportFailed && reportText">
          <template v-if="reportConcern || reportSuggestions.length || reportScript">
            <p v-if="reportConcern" class="report-section report-concern">
              <span class="report-label">{{ t('parent.voice.reportConcern') }}</span>{{ reportConcern }}
            </p>
            <ul v-if="reportSuggestions.length" class="report-list">
              <li v-for="(line, idx) in reportSuggestions" :key="idx">{{ line }}</li>
            </ul>
            <p v-if="reportScript" class="report-section report-script">
              <span class="report-label">{{ t('parent.voice.reportScript') }}</span>{{ reportScript }}
            </p>
          </template>
          <p v-else class="report-section">{{ reportText }}</p>
        </template>

        <p v-else-if="reportFailed" class="report-fail" data-testid="voice-report-failed">
          {{ t('parent.voice.reportFailed') }}
          <button type="button" class="report-btn report-btn--secondary" @click="retryReport">
            {{ t('parent.voice.reportRetry') }}
          </button>
        </p>

        <div v-if="!reportLoading && (reportText || reportFailed)" class="report-actions">
          <button
            v-if="reportText"
            type="button"
            class="report-btn report-btn--secondary"
            data-testid="voice-report-copy"
            @click="copyReport"
          >
            {{ copiedReport ? t('parent.voice.reportCopied') : t('parent.voice.reportCopy') }}
          </button>
          <button type="button" class="report-btn" data-testid="voice-report-restart" @click="restartChat">
            <svg class="report-btn-icon" viewBox="0 0 24 24" aria-hidden="true">
              <path d="M19 12a7 7 0 1 1-2.05-4.95" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" />
              <path d="M17.5 3.5v4h-4" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" />
            </svg>
            {{ t('parent.voice.reportRestart') }}
          </button>
        </div>
        <!-- Post-chat video recommendations (fail-closed: hidden when empty/error).
             Nested INSIDE the report card so it renders under the summary,
             mirroring the post-call recommendations on CallSummaryPage. -->
        <section
          v-if="recLoading || recItems.length > 0"
          class="rec-section"
          data-testid="voice-recommendations"
          :aria-busy="recLoading"
        >
          <h2 class="rec-heading">{{ t('parent.summary.recTitle') }}</h2>

          <p v-if="recLoading && recItems.length === 0" class="rec-loading">
            {{ t('parent.summary.recLoading') }}
          </p>

          <div v-if="activeVideo && activeVideo.play_url" class="rec-player-card" data-testid="rec-player">
            <div class="rec-player-head">
              <p class="rec-player-title">{{ recTitleOf(activeVideo) }}</p>
              <button
                type="button"
                class="rec-close-btn"
                data-testid="rec-player-close"
                @click="closeVideo"
              >
                {{ t('parent.summary.recClose') }}
              </button>
            </div>
            <video
              :key="activeVideo.id"
              class="rec-video"
              :src="toMediaUrl(activeVideo.play_url)"
              :poster="toMediaUrl(activeVideo.cover_url) || undefined"
              controls
              autoplay
              playsinline
            />
            <p v-if="activeVideo.reason" class="rec-player-reason">{{ activeVideo.reason }}</p>
          </div>

          <div v-if="recItems.length > 0" class="rec-grid">
            <button
              v-for="item in recItems"
              :key="item.id"
              type="button"
              class="rec-card"
              :class="{ 'is-active': activeVideo?.id === item.id }"
              :data-testid="`rec-card-${item.id}`"
              @click="openVideo(item)"
            >
              <div class="rec-thumb-wrap">
                <img
                  v-if="item.cover_url"
                  class="rec-thumb"
                  :src="toMediaUrl(item.cover_url)"
                  :alt="recTitleOf(item)"
                  loading="lazy"
                />
                <div v-else class="rec-thumb rec-thumb--placeholder" aria-hidden="true" />
                <span v-if="item.duration_seconds > 0" class="rec-duration">
                  {{ formatDuration(item.duration_seconds) }}
                </span>
              </div>
              <div class="rec-card-body">
                <div v-if="item.language_fallback" class="rec-meta-row">
                  <span class="rec-lang-badge">{{ recFallbackLabel(item) }}</span>
                </div>
                <p class="rec-card-title">{{ recTitleOf(item) }}</p>
                <p v-if="item.reason" class="rec-card-reason">{{ item.reason }}</p>
                <span class="rec-watch-cta">{{ t('parent.summary.recWatch') }}</span>
              </div>
            </button>
          </div>
        </section>
      </section>

      <!-- =============================== CALL =============================== -->
      <template v-else-if="viewState === 'call'">
        <div class="call-layout">
          <aside class="call-left">
            <div class="voice-avatar-wrap">
              <span class="voice-halo voice-halo--live" aria-hidden="true">
                <img class="voice-avatar" src="/images/dr-minna-chau.jpeg" alt="" role="img" :aria-label="t('parent.home.avatarAlt')">
              </span>
            </div>
            <div class="wave wave-live">
              <span
                v-for="bar in 5"
                :key="bar"
                class="wave-bar"
                :style="{ height: `${8 + micLevel * 46 * (bar % 2 ? 1 : 0.72)}px` }"
              />
            </div>
            <p class="voice-status" data-testid="voice-status">
              {{ statusLine }}
            </p>
            <span class="call-lang-pill" data-testid="voice-lang-locked">
              <svg class="call-lang-lock" viewBox="0 0 24 24" aria-hidden="true">
                <rect x="5" y="10.5" width="14" height="9.5" rx="2.5" fill="var(--color-chip-bg)" stroke="var(--color-checklist-title)" stroke-width="1.6" />
                <path d="M8 10.5V8a4 4 0 0 1 8 0v2.5" fill="none" stroke="var(--color-checklist-title)" stroke-width="1.8" stroke-linecap="round" />
                <circle cx="12" cy="15.2" r="1.5" fill="var(--color-checklist-title)" />
              </svg>
              {{ t('parent.voice.langLocked') }}
            </span>
            <!-- Same contract as the entry selector: identical test ids, the
                 pinned language stays visible and strictly unswitchable. -->
            <div class="call-lang-seg" role="radiogroup" :aria-label="t('parent.voice.langLabel')">
              <button
                v-for="opt in VOICE_LANGUAGES"
                :key="opt.code"
                type="button"
                role="radio"
                class="call-lang-btn"
                :class="{ 'call-lang-btn--active': language === opt.code }"
                :disabled="languageLocked"
                :aria-checked="language === opt.code"
                :data-testid="`voice-lang-option-${opt.code}`"
              >
                {{ opt.label }}
              </button>
            </div>
            <p v-if="lk.phase.value === 'speaking'" class="voice-barge-hint">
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

            <div class="call-controls">
              <button
                type="button"
                class="ghost"
                :disabled="lk.phase.value !== 'speaking'"
                @click="lk.bargeIn()"
              >
                {{ t('parent.voice.stopSpeaking') }}
              </button>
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

            <button type="button" class="mic mic-live" data-testid="voice-hangup" @click="hangupAndReport">
              <svg class="mic-icon" viewBox="0 0 24 24" aria-hidden="true">
                <path d="M6.5 5.5 17.5 18.5" stroke="var(--color-mint-panel)" stroke-width="1.9" stroke-linecap="round" />
                <path d="M4.5 13.5v-3h3" fill="none" stroke="var(--color-mint-panel)" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" transform="rotate(-45 6 12)" />
                <path d="M17.5 10.5v3h-3" fill="none" stroke="var(--color-mint-panel)" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" transform="rotate(-45 18 12)" />
              </svg>
              {{ t('parent.voice.hangupReport') }}
            </button>
          </aside>

          <div class="call-right">
            <div class="voice-log voice-log--live" data-testid="voice-log">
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
                  <p
                    v-if="asrTextOn && turn.content && turn.content.trim()"
                    class="bubble bubble-doctor"
                  >{{ turn.content }}</p>
                  <p v-else-if="asrTextOn && lk.phase.value === 'thinking'" class="bubble bubble-doctor bubble-thinking">
                    {{ t('parent.voice.thinkingBubble') }}
                  </p>
                  <!-- WP5 (O7): source pill only when the reply has citations. -->
                  <CitationPill v-if="turn.citations?.length" :citations="turn.citations" />
                </template>
              </template>
              <CitationPill v-if="lk.kbSearching.value" searching />
            </div>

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
              </div>
              <button type="submit" :disabled="!canSend" :class="{ 'opacity-40': !canSend }">
                {{ t('u.send') }}
              </button>
            </form>
          </div>
        </div>
      </template>

      <!-- ============================== ENTRY =============================== -->
      <template v-else>
        <header class="voice-header">
          <div class="voice-avatar-wrap">
            <span class="voice-halo" :class="{ 'voice-halo--live': lk.active.value }" aria-hidden="true">
              <img class="voice-avatar" src="/images/dr-minna-chau.jpeg" alt="" role="img" :aria-label="t('parent.home.avatarAlt')">
            </span>
          </div>
          <h1 class="voice-title">{{ t('parent.voice.title') }}</h1>
          <!-- FR-RT-08 (F22): persistent AI identity badge on the session page. -->
          <p class="voice-ai-badge-row"><AiIdentityBadge /></p>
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
                <rect x="5" y="10.5" width="14" height="9.5" rx="2.5" fill="var(--color-chip-bg)" stroke="var(--color-checklist-title)" stroke-width="1.6" />
                <path d="M8 10.5V8a4 4 0 0 1 8 0v2.5" fill="none" stroke="var(--color-checklist-title)" stroke-width="1.8" stroke-linecap="round" />
                <circle cx="12" cy="15.2" r="1.5" fill="var(--color-checklist-title)" />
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
          <p class="voice-status">
            {{ statusLine }}
          </p>
          <p v-if="asrTextOn && asrDraft" class="voice-interim voice-interim--draft">{{ asrDraft }}</p>

          <button
            type="button"
            class="mic"
            :disabled="!sessionReady || ended"
            data-testid="voice-mic"
            @click="startCall"
          >
            <svg class="mic-icon" viewBox="0 0 24 24" aria-hidden="true">
              <rect x="9" y="3" width="6" height="11" rx="3" fill="var(--color-mint-panel)" stroke="var(--color-call-on-green)" stroke-width="1.4" />
              <path d="M5.5 11.5a6.5 6.5 0 0 0 13 0" fill="none" stroke="var(--color-call-on-green)" stroke-width="1.8" stroke-linecap="round" />
              <path d="M12 18v3" stroke="var(--color-call-on-green)" stroke-width="1.8" stroke-linecap="round" />
            </svg>
            {{ t('parent.voice.startRealtime') }}
          </button>

          <!-- Wave 10 M-D2: the transcript toggle stays available pre-call so
               parents who prefer audio-only can mute the caption log early. -->
          <div class="entry-asr-row">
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
        </section>

        <!-- Wave 13: preset chips live ONLY in the entry stage — tapping one
             starts the call with that question; they vanish in-call/report. -->
        <section v-if="!reportVisible" class="preset-rail" :aria-label="t('parent.prompts.voiceBarTitle')">
          <p class="rail-title">{{ t('parent.prompts.voiceBarTitle') }}</p>
          <div class="rail-wrap">
            <button
              v-for="preset in PARENT_PROMPT_PRESETS"
              :key="preset.id"
              type="button"
              class="rail-chip"
              :disabled="!sessionReady || ended || busy || callActive"
              @click="startCallWithQuestion(presetQuestion(preset, locale))"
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
              <p
                v-if="asrTextOn && turn.content && turn.content.trim()"
                class="bubble bubble-doctor"
              >{{ turn.content }}</p>
              <div
                v-else-if="asrTextOn && busy && !turn.content.trim()"
                class="bubble bubble-doctor bubble-thinking"
              >
                {{ t('parent.voice.thinkingBubble') }}
              </div>
              <p v-else-if="!asrTextOn && turn.content && turn.content.trim()" class="bubble bubble-doctor bubble-hidden">
                {{ t('parent.voice.answeredHidden') }}
              </p>
              <!-- WP5 (O7): source pill only when the reply has citations. -->
              <CitationPill v-if="turn.citations?.length" :citations="turn.citations" />
            </template>
          </template>
          <CitationPill v-if="lk.kbSearching.value" searching />
        </section>

        <p v-if="persistWarning" class="voice-hint">{{ persistWarning }}</p>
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

        <!-- Stays mounted even before the first turn: hiding it would trap a
             parent who never starts talking (Wave 11 review). -->
        <footer class="voice-footer">
          <button type="button" class="ghost" :disabled="ended || !sessionReady || logTurns.length < 2" @click="hangupAndReport">
            {{ t('parent.voice.finishReport') }}
          </button>
        </footer>
      </template>

      <!-- Wave 12: the ONLY failure UX, visible in entry AND call states. -->
      <div v-if="retryCardVisible" class="retry-card" role="alert" data-testid="voice-retry-card">
        <span class="retry-icon" aria-hidden="true">
          <svg v-if="retryIconKind === 'mic'" viewBox="0 0 24 24">
            <rect x="9" y="3" width="6" height="11" rx="3" fill="var(--color-chip-bg)" stroke="var(--color-checklist-title)" stroke-width="1.5" />
            <path d="M5.5 11.5a6.5 6.5 0 0 0 13 0" fill="none" stroke="var(--color-checklist-title)" stroke-width="1.7" stroke-linecap="round" />
            <path d="M4 4l16 16" stroke="var(--color-urgent)" stroke-width="1.7" stroke-linecap="round" />
          </svg>
          <svg v-else-if="retryIconKind === 'network'" viewBox="0 0 24 24">
            <path d="M4 10.5a12 12 0 0 1 16 0" fill="none" stroke="var(--color-checklist-title)" stroke-width="1.7" stroke-linecap="round" />
            <path d="M7 14a8 8 0 0 1 10 0" fill="none" stroke="var(--color-checklist-title)" stroke-width="1.7" stroke-linecap="round" />
            <circle cx="12" cy="18" r="1.6" fill="var(--color-checklist-title)" />
            <path d="M4 4l16 16" stroke="var(--color-urgent)" stroke-width="1.7" stroke-linecap="round" />
          </svg>
          <svg v-else viewBox="0 0 24 24">
            <path d="M12 3.5 21 19.5H3Z" fill="var(--color-chip-bg)" stroke="var(--color-checklist-title)" stroke-width="1.5" stroke-linejoin="round" />
            <path d="M12 9v4.2" stroke="var(--color-checklist-title)" stroke-width="1.7" stroke-linecap="round" />
            <circle cx="12" cy="16.4" r="1.2" fill="var(--color-checklist-title)" />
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
    </div>
  </main>
</template>

<style scoped>
/* Soft green on cream white, 375px mobile-first (Spec 05 Step 2 prototype).
   ---- VoiceSession free-voice page (07_WEBSITE has no comp for this page — tokens from the page's own
   palette, family-matched) ---- every hex literal below now rides its closest existing tokens.css token;
   nothing invented, no new tokens added (see docs/plans/ui-align-20261224/evidence/task-deferred/notes.md). */
.voice-page {
  /* Wave 15 (Spec 19): dvh keeps the mobile address bar from inflating the
     stage; the sticky header rides above as its own flow element. */
  min-height: 100dvh;
  background: var(--color-page);
  color: var(--color-heading);
  font-family: 'Inter', system-ui, -apple-system, sans-serif;
}

.voice-shell {
  margin: 0 auto;
  display: flex;
  min-height: 100dvh;
  max-width: 480px;
  flex-direction: column;
  padding: 20px 16px calc(28px + env(safe-area-inset-bottom, 0px));
}

.voice-header {
  border-bottom: 1px solid var(--color-border);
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
  background: radial-gradient(circle, var(--color-mint-panel) 0%, var(--color-page) 72%);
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
  color: var(--color-checklist-title);
  margin: 6px 0 4px;
}

/* FR-RT-08 (F22): the persistent AI identity badge rides the entry header. */
.voice-ai-badge-row {
  margin: 0 0 6px;
  display: flex;
  justify-content: center;
}

.voice-sub {
  font-size: 12px;
  line-height: 1.5;
  color: var(--color-body);
  margin: 0;
}

/* Wave 9 free-call badge: the LiveKit stage never spends the 20-minute
   face-to-face balance. */
.voice-free-badge {
  display: inline-block;
  margin: 10px 0 0;
  border: 1px solid var(--color-chip-bg);
  border-radius: 999px;
  background: var(--color-mint-panel);
  color: var(--color-success);
  font-size: 11.5px;
  font-weight: 600;
  padding: 5px 12px;
}

.voice-balance {
  font-size: 11px;
  color: var(--color-video-caption);
  margin: 6px 0 0;
}

/* Wave 12 FE-2: three-language selector card. */
.lang-card {
  margin-top: 14px;
  border: 1px solid var(--color-border);
  border-radius: 16px;
  background: var(--color-panel);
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
  color: var(--color-call-timer-text);
}

.lang-lock {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  font-size: 10.5px;
  color: var(--color-body);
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
  border: 1px solid var(--color-chip-bg);
  border-radius: 12px;
  background: var(--color-panel);
  color: var(--color-call-timer-text);
  font-family: inherit;
  font-size: 13px;
  font-weight: 600;
  cursor: pointer;
  transition: background 0.15s ease, border-color 0.15s ease;
}

.lang-seg-btn:hover:not(:disabled) {
  border-color: var(--color-primary);
  background: var(--color-mint-panel);
}

.lang-seg-btn--active {
  border-color: var(--color-primary);
  background: var(--color-mint-panel);
  color: var(--color-checklist-title);
}

.lang-seg-btn:disabled {
  cursor: not-allowed;
  color: var(--color-video-caption);
  background: var(--color-tabtrack-mobile);
  border-color: var(--color-border);
}

.lang-seg-btn--active:disabled {
  color: var(--color-call-timer-text);
  background: var(--color-mint-panel);
  border-color: var(--color-chip-bg);
}

.lang-desc {
  margin: 8px 0 0;
  font-size: 11px;
  line-height: 1.5;
  color: var(--color-video-caption);
}

.voice-stage {
  margin-top: 14px;
  border: 1px solid var(--color-border);
  border-radius: 16px;
  background: var(--color-panel);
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
  background: var(--color-disabled);
  transition: height 90ms linear;
}

.wave-live .wave-bar {
  animation: wave-bounce 900ms ease-in-out infinite;
  background: var(--color-sage-tab);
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
  color: var(--color-call-timer-text);
}

.voice-barge-hint {
  margin: 6px 0 0;
  font-size: 11px;
  color: var(--color-success);
}

/* Wave 12: cream-green retry card — the only failure UX on the page. */
.retry-card {
  margin: 14px 0 0;
  border: 1px solid var(--color-chip-bg);
  border-radius: 14px;
  background: var(--color-mint-panel);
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
  color: var(--color-checklist-title);
}

.retry-copy {
  margin: 6px 0 0;
  font-size: 12.5px;
  line-height: 1.6;
  color: var(--color-call-caption);
}

.retry-hint {
  margin: 6px 0 0;
  font-size: 11.5px;
  line-height: 1.6;
  color: var(--color-body);
}

.retry-btn {
  margin-top: 10px;
  display: inline-flex;
  align-items: center;
  gap: 6px;
  border: none;
  border-radius: 999px;
  background: var(--color-primary);
  color: var(--color-call-on-green);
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
  color: var(--color-body);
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
  border: 1px solid var(--color-chip-bg);
  border-radius: 999px;
  background: var(--color-panel);
  color: var(--color-primary);
  font-size: 12px;
  padding: 7px 13px;
  cursor: pointer;
  white-space: nowrap;
}

.rail-chip:hover:not(:disabled) {
  background: var(--color-mint-panel);
}

.rail-chip:disabled {
  color: var(--color-about-strip);
  border-color: var(--color-border);
  cursor: not-allowed;
}

.voice-note {
  margin: 6px 0 0;
  font-size: 11.5px;
  color: var(--color-warn);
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
  color: var(--color-video-caption);
}

.voice-count--over {
  color: var(--color-urgent);
}

.voice-interim {
  margin: 8px 0 0;
  font-size: 13px;
  color: var(--color-checklist-title);
}

.voice-interim--draft {
  color: var(--color-audio-wave);
}

.voice-hint {
  margin: 8px 0 0;
  font-size: 11px;
  color: var(--color-video-caption);
}

.voice-hint--warn {
  border: 1px solid var(--color-warn-border);
  border-radius: 999px;
  background: var(--color-warn-bg);
  color: var(--color-warn);
  padding: 6px 12px;
}

.resume-link {
  border: none;
  background: transparent;
  padding: 0;
  font-family: inherit;
  font-size: 11px;
  font-weight: 600;
  color: var(--color-warn);
  text-decoration: underline;
  text-underline-offset: 3px;
  cursor: pointer;
}

/* Spec 16 M-D2: dual-state caption pill. */
.asr-pill {
  border: 1px solid var(--color-chip-bg);
  border-radius: 999px;
  background: var(--color-mint-panel);
  color: var(--color-success);
  font-family: inherit;
  font-size: 12px;
  font-weight: 600;
  padding: 8px 14px;
  cursor: pointer;
  white-space: nowrap;
}

.asr-pill[aria-pressed='false'] {
  background: var(--color-panel);
  border-color: var(--color-chip-bg);
  color: var(--color-call-timer-text);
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
  background: var(--color-primary);
  color: var(--color-call-on-green);
  font-size: 15px;
  font-weight: 600;
  cursor: pointer;
}

.mic:disabled {
  background: var(--color-chip-bg);
  cursor: not-allowed;
}

.mic-live {
  background: var(--color-checklist-title);
}

.mic-icon {
  width: 18px;
  height: 18px;
  flex: none;
}

.ghost {
  border: 1px solid var(--color-chip-bg);
  border-radius: 999px;
  background: transparent;
  color: var(--color-call-timer-text);
  font-size: 12px;
  padding: 8px 14px;
  cursor: pointer;
}

.ghost:disabled {
  color: var(--color-about-strip);
  border-color: var(--color-border);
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
  background: var(--color-tabtrack-mobile);
}

.voice-empty {
  margin: 12px 0;
  text-align: center;
  font-size: 12px;
  color: var(--color-video-caption);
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
  background: var(--color-plan-bubble);
  color: var(--color-checklist-title);
}

.bubble-draft {
  opacity: 0.72;
}

.bubble-doctor {
  align-self: flex-start;
  background: var(--color-panel);
  border: 1px solid var(--color-border);
  color: var(--color-heading);
}

.bubble-thinking {
  color: var(--color-sage-deep);
  border-style: dashed;
}

.bubble-thinking::after {
  content: '';
  display: inline-block;
  width: 4px;
  height: 4px;
  margin-left: 6px;
  border-radius: 50%;
  background: var(--color-audio-wave);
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
  color: var(--color-urgent);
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
  border: 1px solid var(--color-border);
  border-radius: 12px;
  background: var(--color-panel);
  padding: 10px 12px;
  font-size: 13px;
  color: var(--color-heading);
  outline: none;
}

.voice-form textarea:focus {
  border-color: var(--color-sage-tab);
}

.voice-form button {
  border: none;
  border-radius: 999px;
  background: var(--color-primary);
  color: var(--color-call-on-green);
  font-size: 13px;
  font-weight: 600;
  padding: 12px 18px;
  cursor: pointer;
}

.voice-form button:disabled {
  background: var(--color-chip-bg);
  cursor: not-allowed;
}

.voice-footer {
  margin-top: 16px;
  display: flex;
  flex-direction: column;
  gap: 8px;
  align-items: center;
}

.entry-asr-row {
  display: flex;
  justify-content: center;
  margin-top: 12px;
}

/* ==================== Wave 13: live-call layout ==================== */

/* Mobile-first: single immersive column — status rail on top, transcript
   fills the middle, controls + input stay at the bottom. */
.call-layout {
  margin-top: 10px;
  display: flex;
  flex-direction: column;
  gap: 10px;
  flex: 1;
  min-height: 0;
}

.call-left {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 8px;
  border: 1px solid var(--color-border);
  border-radius: 16px;
  background: var(--color-panel);
  padding: 14px 16px 12px;
  text-align: center;
}

.call-left .voice-avatar-wrap {
  margin-bottom: 0;
}

.call-left .voice-halo {
  width: 72px;
  height: 72px;
}

.call-left .voice-avatar {
  width: 58px;
  height: 58px;
}

.call-left .wave {
  height: 34px;
}

.call-left .voice-status {
  margin: 0;
  font-weight: 600;
}

.call-lang-pill {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  border: 1px solid var(--color-chip-bg);
  border-radius: 999px;
  background: var(--color-pill-bg);
  color: var(--color-checklist-title);
  font-size: 11px;
  font-weight: 600;
  padding: 4px 10px;
}

.call-lang-lock {
  width: 11px;
  height: 11px;
}

.call-lang-seg {
  display: flex;
  gap: 5px;
}

.call-lang-btn {
  min-height: 30px;
  border: 1px solid var(--color-chip-bg);
  border-radius: 10px;
  background: var(--color-panel);
  color: var(--color-call-timer-text);
  font-family: inherit;
  font-size: 11.5px;
  font-weight: 600;
  padding: 3px 10px;
  cursor: not-allowed;
}

.call-lang-btn--active {
  border-color: var(--color-primary);
  background: var(--color-mint-panel);
  color: var(--color-checklist-title);
}

.call-lang-btn:disabled {
  color: var(--color-audio-wave);
  background: var(--color-tabtrack-mobile);
  border-color: var(--color-border);
}

.call-lang-btn--active:disabled {
  color: var(--color-call-timer-text);
  background: var(--color-mint-panel);
  border-color: var(--color-chip-bg);
}

.call-controls {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 8px;
  margin-top: 4px;
}

.call-right {
  display: flex;
  flex-direction: column;
  flex: 1;
  min-height: 0;
}

.voice-log--live {
  flex: 1;
  min-height: 220px;
  max-height: 44vh;
  overflow-y: auto;
  border: 1px solid var(--color-border);
  border-radius: 16px;
  background: var(--color-call-timer);
  padding: 12px;
}

/* ==================== Wave 13: report card ==================== */

.report-card {
  margin-top: 14px;
  border: 1px solid var(--color-chip-bg);
  border-radius: 18px;
  background: var(--color-panel);
  padding: 18px 16px;
  box-shadow: 0 8px 22px rgba(27, 67, 50, 0.08);
}

.report-head {
  display: flex;
  align-items: center;
  gap: 10px;
  border-bottom: 1px dashed var(--color-chip-bg);
  padding-bottom: 10px;
}

.report-icon svg {
  width: 26px;
  height: 26px;
  display: block;
}

.report-title {
  margin: 0;
  font-size: 16px;
  font-weight: 700;
  color: var(--color-checklist-title);
}

.report-loading {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  padding: 26px 0 18px;
}

.report-loading p {
  margin: 0 0 0 10px;
  font-size: 13px;
  color: var(--color-body);
}

.report-loading-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: var(--color-video-progress);
  animation: report-dot 1.1s ease-in-out infinite;
}

.report-loading-dot:nth-child(2) {
  animation-delay: 0.18s;
}

.report-loading-dot:nth-child(3) {
  animation-delay: 0.36s;
}

@keyframes report-dot {
  0%,
  100% {
    opacity: 0.25;
    transform: translateY(0);
  }
  50% {
    opacity: 1;
    transform: translateY(-3px);
  }
}

.report-section {
  margin: 14px 0 0;
  font-size: 13.5px;
  line-height: 1.7;
  color: var(--color-heading);
  white-space: pre-wrap;
}

.report-label {
  display: inline-block;
  margin-right: 6px;
  border-radius: 8px;
  background: var(--color-mint-panel);
  color: var(--color-success);
  font-size: 11.5px;
  font-weight: 700;
  padding: 2px 8px;
  vertical-align: 1px;
}

.report-concern {
  margin-top: 14px;
}

.report-list {
  margin: 10px 0 0;
  padding: 0 0 0 4px;
  list-style: none;
  display: flex;
  flex-direction: column;
  gap: 7px;
}

.report-list li {
  position: relative;
  padding-left: 18px;
  font-size: 13.5px;
  line-height: 1.65;
  color: var(--color-heading);
}

.report-list li::before {
  content: '';
  position: absolute;
  left: 2px;
  top: 0.62em;
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: var(--color-video-progress);
}

.report-script {
  margin-bottom: 4px;
}

.report-fail {
  margin: 16px 0 0;
  font-size: 13px;
  line-height: 1.6;
  color: var(--color-urgent);
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 10px;
}

.report-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  border-top: 1px dashed var(--color-chip-bg);
  margin-top: 16px;
  padding-top: 14px;
}

.report-btn {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  border: none;
  border-radius: 999px;
  background: var(--color-primary);
  color: var(--color-call-on-green);
  font-family: inherit;
  font-size: 13px;
  font-weight: 600;
  padding: 9px 16px;
  cursor: pointer;
}

.report-btn--secondary {
  background: var(--color-mint-panel);
  border: 1px solid var(--color-chip-bg);
  color: var(--color-success);
}

/* ==================== Wave 13: desktop two-column call ====================
   AM8 sweep (B12): the page-owned 900px query moves to the shell's 1280
   breakpoint — 900–1279 (hamburger-header windows) now render the same
   mobile composition instead of pairing a hamburger header with a desktop
   two-column body. */

@media (min-width: 1280px) {
  .voice-shell {
    max-width: 1020px;
  }

  .call-layout {
    flex-direction: row;
    align-items: stretch;
    gap: 14px;
  }

  .call-left {
    width: 300px;
    flex: none;
    justify-content: center;
    gap: 10px;
    padding: 22px 18px;
  }

  .call-left .voice-halo {
    width: 104px;
    height: 104px;
  }

  .call-left .voice-avatar {
    width: 84px;
    height: 84px;
  }

  .call-left .wave {
    height: 44px;
  }

  .call-controls {
    flex-direction: column;
    gap: 10px;
  }

  .call-right {
    flex: 1;
  }

  .voice-log--live {
    max-height: none;
    min-height: 420px;
  }
}

/* ---- Post-chat video recommendations (mirrors CallSummaryPage; token-only CSS) ---- */
.rec-section {
  margin-top: 28px;
}

.rec-heading {
  margin: 0 0 12px;
  font-size: 17px;
  font-weight: 600;
  color: var(--color-heading);
}

.rec-loading {
  margin: 0;
  font-size: 13px;
  color: var(--color-secondary);
}

.rec-player-card {
  margin-bottom: 14px;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-card);
  background: var(--color-card);
  box-shadow: var(--shadow-card);
  padding: 12px;
}

.rec-player-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  margin-bottom: 10px;
}

.rec-player-title {
  margin: 0;
  font-size: 15px;
  font-weight: 600;
  color: var(--color-heading);
}

.rec-close-btn {
  flex: none;
  border: 1px solid var(--color-primary);
  border-radius: var(--radius-pill);
  background: transparent;
  color: var(--color-primary);
  font-family: inherit;
  font-size: 12px;
  font-weight: 500;
  padding: 5px 12px;
  cursor: pointer;
}

.rec-video {
  width: auto;
  max-width: 100%;
  max-height: 520px;
  margin: 0 auto;
  border-radius: 12px;
  background: var(--color-stage);
  object-fit: contain;
  display: block;
}

.rec-player-reason {
  margin: 10px 0 0;
  font-size: 13px;
  line-height: 1.6;
  color: var(--color-secondary);
}

.rec-grid {
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  gap: 12px;
}

.rec-card {
  display: flex;
  flex-direction: column;
  width: 100%;
  padding: 0;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-card);
  background: var(--color-card);
  box-shadow: var(--shadow-card);
  overflow: hidden;
  text-align: left;
  font-family: inherit;
  cursor: pointer;
  transition: transform 0.15s ease, border-color 0.15s ease;
}

.rec-card:hover {
  transform: translateY(-2px);
  border-color: var(--color-primary);
}

.rec-card.is-active {
  border-color: var(--color-primary);
  background: var(--color-mint-panel);
}

.rec-thumb-wrap {
  position: relative;
  width: 100%;
  aspect-ratio: 3 / 4;
  background: var(--color-mint-panel);
  overflow: hidden;
}

.rec-thumb {
  width: 100%;
  height: 100%;
  object-fit: cover;
  object-position: 50% 18%;
  display: block;
}

.rec-thumb--placeholder {
  background: var(--color-mint-panel);
}

.rec-duration {
  position: absolute;
  right: 8px;
  bottom: 8px;
  border-radius: var(--radius-pill);
  background: var(--color-stage);
  color: var(--color-card);
  font-family: var(--font-mono);
  font-size: 11px;
  line-height: 1.2;
  padding: 3px 8px;
}

.rec-card-body {
  display: flex;
  flex-direction: column;
  gap: 6px;
  padding: 12px 14px 14px;
}

.rec-meta-row {
  display: flex;
  align-items: center;
  gap: 6px;
}

.rec-lang-badge {
  display: inline-block;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-pill);
  background: var(--color-mint-panel);
  color: var(--color-primary);
  font-size: 11px;
  font-weight: 500;
  padding: 2px 8px;
}

.rec-card-title {
  margin: 0;
  font-size: 15px;
  line-height: 1.45;
  font-weight: 600;
  color: var(--color-heading);
}

.rec-card-reason {
  margin: 0;
  font-size: 13px;
  line-height: 1.55;
  color: var(--color-secondary);
}

.rec-watch-cta {
  margin-top: 2px;
  font-size: 13px;
  font-weight: 600;
  color: var(--color-primary);
}
/* 桌面端推荐卡三列并排（与 CallSummaryPage 同款），竖版封面不再一张占满一屏。
   必须排在基础 .rec-grid 之后——同优先级下后者覆盖前者。 */
@media (min-width: 1280px) {
  .rec-grid {
    grid-template-columns: repeat(3, minmax(0, 1fr));
    gap: 16px;
  }
}
</style>
