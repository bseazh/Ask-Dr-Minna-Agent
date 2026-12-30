<script setup lang="ts">
// Parent face-to-face avatar call page (Spec 16 M-E2), restyled B4 to the
// client-approved immersive layout (07_WEBSITE d09 desktop / m06 mobile): no
// site header during the call — just the in-page minutes pill 「本月面对面聊天
// 还剩 mm:ss」, one big rounded portrait stage, the caption bubble, and the
// three reference controls (显示字幕 outline pill | big green mic | 返回首页
// outline pill). The extra Wave-13 features survive as capsule chips above the
// caption bubble (status / language / AI badge / conversation log / interrupt /
// toolbox / output mute); the hangup → summary flow and the toolbox drawer are
// untouched. The call rides the LiveKit room (Phase 6 / FR-026): the parent
// mic publishes into the room, the voice-agent does ASR / brain / TTS, and its
// lossless 16kHz mono PCM16 stream is relayed over /ws/chat as
// baidu_xiling_audio events to feed the Baidu player — picture + lip-sync
// render locally while the ledger lifecycle (first utterance / pause / tick /
// finish) is reported by the voice-agent against the session-center
// conversation (FR-027). The browser never reports duration; the two-minute
// reminder is spoken by the agent from the server-side copy (FR-028).
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import ParentHeader from '../../components/parent/ParentHeader.vue'
import AiIdentityBadge from '../../components/parent/AiIdentityBadge.vue'
import { useRoute, useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import BaiduXilingPlayer from '../../components/BaiduXilingPlayer.vue'
import { useChat, type BaiduXilingAudioEvent } from '../../composables/useChat'
import { useLiveKitVoice } from '../../composables/useLiveKitVoice'
import CitationPill from '../../components/parent/CitationPill.vue'
import { deleteSession } from '../../services/api'
import { getParentToken } from '../../services/parentAuth'
import type { ChatKnowledgeCitation } from '../../services/knowledge'
import { VOICE_LANGUAGES, storedVoiceLanguage } from '../../constants/voiceLanguages'
import { getMyLedger, getMyQueueStatus } from '../../services/sessionHooks'
import {
  clearSessionLaunchState,
  loadSessionLaunchState,
  saveCallTranscriptSummary,
  type BaiduXilingSessionConfig,
  type SessionLaunchState,
} from '../../utils/sessionLaunchState'
import { fetchHomeCatalog, fetchPlayUrl, toMediaUrl } from '../../services/catalog'

const router = useRouter()
const route = useRoute()
const { locale, t } = useI18n()

const sessionId = computed(() => route.params.id as string)

// Wave 12 (Spec 17 FE-2): read-only proof of the language pinned before the
// call (the prep page stored it; the session itself was minted with it).
const languageLabel = computed(() => {
  const code = storedVoiceLanguage()
  return VOICE_LANGUAGES.find(opt => opt.code === code)?.label ?? code
})
const launchState = ref<SessionLaunchState | null>(null)
const launchMissing = ref(false)

const baiduPlayerRef = ref<InstanceType<typeof BaiduXilingPlayer> | null>(null)
const anamVideoRef = ref<HTMLVideoElement | null>(null)
const pendingBaiduAudioEvents: BaiduXilingAudioEvent[] = []

const baiduConfig = computed<BaiduXilingSessionConfig | null>(() => launchState.value?.baidu_xiling ?? null)
const isAnamSfu = computed(
  () =>
    launchState.value?.avatar_provider === 'anam_sfu'
    || launchState.value?.baidu_xiling?.figure_id === 'anam-sfu',
)

// --- engine wiring ----------------------------------------------------------
// Phase 6 (FR-026): the parent mic publishes into the LiveKit room and the
// voice-agent answers over the same room's audio track; the engine keeps only
// the WS relay (transcripts, avatar status, interrupt, ledger pause/resume).
const lk = useLiveKitVoice()
const isMuted = lk.micMuted

const {
  messages,
  currentTranscript,
  currentLLMResponse,
  kbSearching,
  avatarStatus,
  sendText,
  connect: chatConnect,
  disconnect: chatDisconnect,
  registerBaiduXilingAudioHandler,
  sendWSMessage,
  interrupt: interruptDoctor,
} = useChat(() => sessionId.value)

type BaiduXilingConnectionState = { rtcReady: boolean; wsReady: boolean; wsReadyState?: number }
const baiduConnectionState = ref<BaiduXilingConnectionState>({ rtcReady: false, wsReady: false })
const baiduAvatarError = ref('')
const baiduOutputMuted = ref(false)

// Xiling H5 cold start can take well over 15s; 45s avoids spurious errors.
const BAIDU_AVATAR_READY_TIMEOUT_MS = 45000
let baiduAvatarReadyTimer: ReturnType<typeof window.setTimeout> | null = null
const BAIDU_FALLBACK_AUDIO_SAMPLE_RATE = 16000
const baiduVoiceFallbackEvents: BaiduXilingAudioEvent[] = []
let baiduVoiceAudioContext: AudioContext | null = null
let baiduVoiceGainNode: GainNode | null = null
let baiduVoiceNextPlayAt = 0
let baiduVoiceSources: AudioBufferSourceNode[] = []

const baiduAvatarReady = computed(() =>
  !!baiduConfig.value
  && baiduConnectionState.value.rtcReady
  && baiduConnectionState.value.wsReady
  && !baiduAvatarError.value,
)
const baiduVoiceFallbackActive = computed(() => !!baiduConfig.value && !!baiduAvatarError.value)

const callStartedAt = ref(0)

// --- ledger mirror (Phase 6 / FR-027: read-only) ----------------------------
// The voice-agent owns the ledger lifecycle against the session-center
// conversation (admit → first utterance → pause/resume → tick → finish). The
// browser only READS: the minutes badge from ledger/me and the degrade signal
// from queue/me. It never reports duration (FR-027) and never speaks the
// reminder — the agent 口播 the server-side copy once (FR-028).
const ledgerRemainingSeconds = ref<number | null>(null)
const ledgerDegrade = ref(false)
const ledgerPaused = ref(false)
let ledgerPollTimer: ReturnType<typeof setInterval> | null = null

const LEDGER_POLL_MS = 10_000

async function pollLedgerState() {
  try {
    const [ledger, queue] = await Promise.all([
      getMyLedger(),
      getMyQueueStatus().catch(() => null),
    ])
    if (typeof ledger.remaining_seconds === 'number') {
      ledgerRemainingSeconds.value = ledger.remaining_seconds
    }
    if (queue && queue.status === 'degraded_audio') {
      ledgerDegrade.value = true
    }
  } catch {
    // Display-only: the call keeps working when the read fails.
  }
}

function startLedgerPolling() {
  if (ledgerPollTimer) return
  void pollLedgerState()
  ledgerPollTimer = setInterval(() => {
    void pollLedgerState()
  }, LEDGER_POLL_MS)
}

function stopLedgerWatchers() {
  if (ledgerPollTimer) {
    clearInterval(ledgerPollTimer)
    ledgerPollTimer = null
  }
}

// --- status capsule ---------------------------------------------------------
const statusPill = computed<'connecting' | 'listening' | 'replying' | 'toolbox' | 'error'>(() => {
  if (baiduAvatarError.value) return 'error'
  if (toolboxOpen.value) return 'toolbox'
  if (!baiduAvatarReady.value) return 'connecting'
  if (avatarStatus.value === 'speaking' || avatarStatus.value === 'processing') return 'replying'
  return 'listening'
})

const STATUS_KEY: Record<string, string> = {
  connecting: 'parent.avatarCall.statusConnecting',
  listening: 'parent.avatarCall.statusListening',
  replying: 'parent.avatarCall.statusReplying',
  toolbox: 'parent.avatarCall.statusToolbox',
  error: 'parent.avatarCall.statusError',
}

function formatClock(seconds: number | null): string {
  if (seconds === null || seconds < 0) return '--:--'
  const total = Math.max(0, Math.floor(seconds))
  const minutes = Math.floor(total / 60)
  const rest = total % 60
  return `${minutes}:${String(rest).padStart(2, '0')}`
}

const remainingBadge = computed(() => formatClock(ledgerRemainingSeconds.value))

// --- Baidu voice fallback (WebAudio PCM path, same as SessionPage) ----------
function decodeBase64PCM16(base64: string): Int16Array {
  const binary = window.atob(base64)
  const bytes = new Uint8Array(binary.length)
  for (let i = 0; i < binary.length; i++) {
    bytes[i] = binary.charCodeAt(i)
  }
  const length = Math.floor(bytes.byteLength / 2)
  const pcm = new Int16Array(length)
  const view = new DataView(bytes.buffer)
  for (let i = 0; i < length; i++) {
    pcm[i] = view.getInt16(i * 2, true)
  }
  return pcm
}

function clearBaiduVoiceFallbackBuffer() {
  baiduVoiceFallbackEvents.splice(0)
}

function bufferBaiduVoiceFallbackEvent(event: BaiduXilingAudioEvent) {
  if (event.first) clearBaiduVoiceFallbackBuffer()
  if (event.audio) baiduVoiceFallbackEvents.push(event)
}

function resetBaiduVoiceFallbackPlayback(closeContext = false) {
  for (const source of baiduVoiceSources) {
    try {
      source.stop()
    } catch {}
  }
  baiduVoiceSources = []
  baiduVoiceNextPlayAt = 0
  if (closeContext && baiduVoiceAudioContext) {
    void baiduVoiceAudioContext.close()
    baiduVoiceAudioContext = null
    baiduVoiceGainNode = null
  }
}

function applyBaiduVoiceOutputMuted() {
  if (baiduVoiceGainNode) baiduVoiceGainNode.gain.value = baiduOutputMuted.value ? 0 : 1
}

function ensureBaiduVoiceAudioContext(): AudioContext | null {
  if (baiduVoiceAudioContext && baiduVoiceAudioContext.state !== 'closed') {
    applyBaiduVoiceOutputMuted()
    return baiduVoiceAudioContext
  }
  const AudioContextCtor = window.AudioContext
    || (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext
  if (!AudioContextCtor) return null
  const ctx = new AudioContextCtor()
  baiduVoiceAudioContext = ctx
  baiduVoiceGainNode = ctx.createGain()
  baiduVoiceGainNode.connect(ctx.destination)
  applyBaiduVoiceOutputMuted()
  return ctx
}

async function playBaiduVoiceFallbackEvent(event: BaiduXilingAudioEvent) {
  if (event.first) resetBaiduVoiceFallbackPlayback(false)
  if (!event.audio) return
  const ctx = ensureBaiduVoiceAudioContext()
  const output = baiduVoiceGainNode
  if (!ctx || !output) return
  if (ctx.state === 'suspended') await ctx.resume().catch(() => {})
  const pcm = decodeBase64PCM16(event.audio)
  if (!pcm.length) return
  const sampleRate = baiduConfig.value?.audio_sample_rate || BAIDU_FALLBACK_AUDIO_SAMPLE_RATE
  const buffer = ctx.createBuffer(1, pcm.length, sampleRate)
  const channel = buffer.getChannelData(0)
  for (let i = 0; i < pcm.length; i++) {
    channel[i] = Math.max(-1, Math.min(1, pcm[i] / 32768))
  }
  const source = ctx.createBufferSource()
  source.buffer = buffer
  source.connect(output)
  const startAt = Math.max(ctx.currentTime + 0.02, baiduVoiceNextPlayAt || 0)
  source.start(startAt)
  baiduVoiceNextPlayAt = startAt + buffer.duration
  baiduVoiceSources.push(source)
  source.onended = () => {
    baiduVoiceSources = baiduVoiceSources.filter(item => item !== source)
  }
}

async function flushBaiduVoiceFallbackAudio() {
  if (!baiduVoiceFallbackEvents.length) return
  const events = baiduVoiceFallbackEvents.splice(0)
  for (const event of events) {
    await playBaiduVoiceFallbackEvent(event)
  }
}

// --- Direct lossless 16kHz PCM relay (restored from pre-LiveKit architecture) ---
// voice-agent relays native 16000Hz mono PCM16 directly from MiniMax TTS over
// /ws/chat/:id as `baidu_xiling_audio` events — zero WebAudio decimation or
// Opus resampling distortion, keeping lip-sync and audio silky smooth.
function feedReplyAudioEvent(event: BaiduXilingAudioEvent) {
  if (baiduVoiceFallbackActive.value) {
    void playBaiduVoiceFallbackEvent(event)
    return
  }
  bufferBaiduVoiceFallbackEvent(event)
  const player = baiduPlayerRef.value
  if (!player) {
    pendingBaiduAudioEvents.push(event)
    return
  }
  player.sendAudioEvent(event)
}

registerBaiduXilingAudioHandler(feedReplyAudioEvent)

// Keep the LiveKit remote <audio> element silent in Baidu Xiling mode so only
// the Baidu iframe plays lip-synced speech; in Anam SFU mode, LiveKit carries
// the synced Anam audio track so the element stays unmuted (controlled by the
// output mute button).
let livekitRemoteAudioEl: HTMLAudioElement | null = null

function ensureRemoteAudioElement(silent: boolean): HTMLAudioElement {
  const el = document.createElement('audio')
  el.autoplay = true
  el.muted = silent
  el.volume = silent ? 0 : 1
  if (silent) {
    el.dataset.silent = '1'
  }
  el.setAttribute('playsinline', '')
  livekitRemoteAudioEl = el
  return el
}

lk.setRemoteAudioElement(ensureRemoteAudioElement(true))

watch(anamVideoRef, (el) => {
  lk.setRemoteVideoElement(el)
}, { immediate: true })

watch(lk.remoteVideoActive, (active) => {
  if (!isAnamSfu.value || !active) return
  baiduConnectionState.value = { rtcReady: true, wsReady: true }
  baiduAvatarError.value = ''
  clearBaiduAvatarReadyTimer()
  void sendWSMessage({ type: 'client_media_ready' })
})

watch(baiduPlayerRef, (player) => {
  if (!player || baiduAvatarError.value || pendingBaiduAudioEvents.length === 0) return
  const events = pendingBaiduAudioEvents.splice(0)
  for (const event of events) {
    player.sendAudioEvent(event)
  }
})

function clearBaiduAvatarReadyTimer() {
  if (!baiduAvatarReadyTimer) return
  window.clearTimeout(baiduAvatarReadyTimer)
  baiduAvatarReadyTimer = null
}

function markBaiduAvatarError() {
  baiduAvatarError.value = t('parent.avatarCall.avatarError')
  pendingBaiduAudioEvents.splice(0)
  clearBaiduAvatarReadyTimer()
  void flushBaiduVoiceFallbackAudio()
}

function handleBaiduStateChanged(state: BaiduXilingConnectionState) {
  baiduConnectionState.value = state
  if (state.rtcReady && state.wsReady) {
    baiduAvatarError.value = ''
    clearBaiduVoiceFallbackBuffer()
    resetBaiduVoiceFallbackPlayback(true)
    clearBaiduAvatarReadyTimer()
    // FR-003: the avatar media path is up — tell the voice-agent (via the
    // engine relay queue) that media is ready so it can start its session
    // greeting. A duplicate signal is harmless: the agent keeps a one-shot
    // guard per session.
    void sendWSMessage({ type: 'client_media_ready' })
    return
  }
  if (state.wsReadyState === WebSocket.CLOSED) {
    markBaiduAvatarError()
  }
}

function handleBaiduRenderError() {
  markBaiduAvatarError()
}

watch(baiduAvatarReady, (ready) => {
  if (ready) clearBaiduAvatarReadyTimer()
})

// --- conversation panel -----------------------------------------------------
const chatDraft = ref('')
// B4 immersive: the full log + composer live in an overlay card, closed by
// default (the reference stage shows only the caption bubble); the 对话记录
// chip above the caption bubble opens it.
const chatExpanded = ref(false)

const logTurns = computed(() => {
  const list: { key: string; role: 'parent' | 'doctor'; content: string; citations?: ChatKnowledgeCitation[] }[] = []
  for (const message of messages.value) {
    const role = message.role === 'user' ? 'parent' : 'doctor'
    const content = typeof message.content === 'string' ? message.content : ''
    if (content.trim()) list.push({ key: `m-${list.length}`, role, content, citations: message.citations })
  }
  const transcript = currentTranscript.value.trim()
  if (transcript) list.push({ key: 'asr', role: 'parent', content: transcript })
  const reply = currentLLMResponse.value.trim()
  if (reply) list.push({ key: 'reply', role: 'doctor', content: reply })
  return list
})

const doctorThinking = computed(() => avatarStatus.value === 'processing' && !currentLLMResponse.value.trim())

// Default captions ON so parents can follow both voice and text simultaneously
// (the reference stage also shows the caption bubble by default).
// B4M2 (deferred pool): the OFF choice rides sessionStorage so a reload or a
// re-entered session keeps the parent's caption preference within the tab
// instead of resetting to ON on every mount.
const CAPTIONS_PREF_KEY = 'minna_captions_pref'

function storedCaptionsPref(): boolean {
  try {
    return window.sessionStorage.getItem(CAPTIONS_PREF_KEY) !== 'off'
  } catch {
    // Storage unavailable (private mode): the default stands.
    return true
  }
}

const captionsOn = ref(storedCaptionsPref())

function toggleCaptions(): void {
  captionsOn.value = !captionsOn.value
  try {
    window.sessionStorage.setItem(CAPTIONS_PREF_KEY, captionsOn.value ? 'on' : 'off')
  } catch {
    // Storage unavailable: the choice stays in-page memory.
  }
}

// B4: the caption bubble under the stage mirrors the latest conversation line;
// before anything is said it shows the approved reference idle copy
// (texts/d09 caption-text 「我还在听，你可以接着说。」).
const captionLine = computed(() => {
  const turns = logTurns.value
  if (turns.length) return turns[turns.length - 1].content
  if (doctorThinking.value) return t('parent.avatarCall.thinking')
  return t('parent.avatarCall.captionIdle')
})

function sendChatText() {
  const text = chatDraft.value.trim()
  if (!text) return
  chatDraft.value = ''
  sendText(text)
}

// --- controls ---------------------------------------------------------------
function toggleMic() {
  lk.toggleMicMuted()
}

function interruptSpeaking() {
  interruptDoctor()
  baiduPlayerRef.value?.interrupt()
}

async function toggleOutputMute() {
  baiduOutputMuted.value = !baiduOutputMuted.value
  if (isAnamSfu.value) {
    if (livekitRemoteAudioEl) {
      livekitRemoteAudioEl.muted = baiduOutputMuted.value
      livekitRemoteAudioEl.volume = baiduOutputMuted.value ? 0 : 1
    }
    return
  }
  applyBaiduVoiceOutputMuted()
  if (!baiduOutputMuted.value && baiduVoiceAudioContext?.state === 'suspended') {
    await baiduVoiceAudioContext.resume().catch(() => {})
  }
  baiduPlayerRef.value?.muteAudio(baiduOutputMuted.value)
}

// --- in-call toolbox drawer --------------------------------------------------
const toolboxOpen = ref(false)
const toolboxRawItems = ref<{ id: string; title_zh: string; title_en: string }[]>([])
const toolboxItems = computed(() => {
  const isZh = locale.value.startsWith('zh')
  return toolboxRawItems.value.map(item => ({
    id: item.id,
    title: isZh ? item.title_zh || item.title_en || item.id : item.title_en || item.title_zh || item.id,
  }))
})
const toolboxBusyId = ref('')
const toolboxNote = ref('')

async function loadToolbox() {
  try {
    const home = await fetchHomeCatalog()
    toolboxRawItems.value = home.toolbox.map(item => ({
      id: item.id,
      title_zh: item.title_zh,
      title_en: item.title_en,
    }))
  } catch {
    toolboxRawItems.value = []
  }
}

function openToolbox() {
  toolboxOpen.value = true
  toolboxNote.value = t('parent.avatarCall.toolboxPausedNote')
  // Pause the paid clock via the voice-agent (FR-027 hook ③): the WS message
  // reaches the agent bridge, which reports ledger_pause server-side. A
  // not-yet-started clock stays untouched (welcome stage is free anyway).
  if (lk.active.value && !ledgerPaused.value) {
    ledgerPaused.value = true
    sendWSMessage({ type: 'ledger_pause' })
  }
}

function closeToolbox() {
  toolboxOpen.value = false
  toolboxNote.value = ''
  // Resume WITHOUT touching the mic: the call stage stays exactly as it was.
  if (ledgerPaused.value) {
    ledgerPaused.value = false
    sendWSMessage({ type: 'ledger_resume' })
  }
}

async function openToolDemo(itemId: string) {
  toolboxBusyId.value = itemId
  try {
    const link = await fetchPlayUrl(itemId)
    const url = toMediaUrl(link.play_url)
    if (url) window.open(url, '_blank', 'noopener')
  } catch {
    toolboxNote.value = t('parent.avatarCall.toolboxActionFail')
  } finally {
    toolboxBusyId.value = ''
  }
}

async function downloadToolPdf(itemId: string) {
  toolboxBusyId.value = itemId
  try {
    const link = await fetchPlayUrl(itemId)
    const url = toMediaUrl(link.printable_url)
    if (url) window.open(url, '_blank', 'noopener')
  } catch {
    toolboxNote.value = t('parent.avatarCall.toolboxActionFail')
  } finally {
    toolboxBusyId.value = ''
  }
}

// --- hangup ------------------------------------------------------------------
let ended = false

async function endCall() {
  if (ended) return
  ended = true
  const transcriptSummary = logTurns.value
    .map(turn => `${turn.role === 'parent' ? '家长' : 'Dr Minna'}: ${turn.content.trim()}`)
    .filter(Boolean)
    .join('\n')
  const convId = launchState.value?.conversation_id?.trim() || ''
  if (sessionId.value && transcriptSummary) {
    saveCallTranscriptSummary(sessionId.value, transcriptSummary)
  }
  lk.stop()
  chatDisconnect()
  stopLedgerWatchers()
  const durationSeconds = callStartedAt.value
    ? Math.max(0, Math.floor((Date.now() - callStartedAt.value) / 1000))
    : 0
  if (sessionId.value) {
    await deleteSession(sessionId.value, false).catch(() => {})
    clearSessionLaunchState(sessionId.value)
  }
  void router.push({
    path: '/parent/call-summary',
    query: {
      session_id: sessionId.value,
      ...(convId ? { conversation_id: convId } : {}),
      duration_seconds: String(durationSeconds),
    },
  })
}

function goFreeVoice() {
  // Degrade choice: release this paid room first, then move to the free stage.
  void endCall()
  void router.push('/parent/voice')
}

function backHome() {
  void router.push('/parent')
}

// --- lifecycle ---------------------------------------------------------------
onMounted(async () => {
  if (!getParentToken()) {
    void router.replace({ path: '/login', query: { redirect: route.fullPath } })
    return
  }
  const state = loadSessionLaunchState(sessionId.value)
  if (!state) {
    launchMissing.value = true
    return
  }
  launchState.value = state
  if (isAnamSfu.value) {
    lk.setRemoteAudioElement(ensureRemoteAudioElement(false))
  }
  void loadToolbox()
  startLedgerPolling()
  if (baiduConfig.value) {
    clearBaiduAvatarReadyTimer()
    baiduAvatarReadyTimer = window.setTimeout(() => {
      if (!baiduAvatarReady.value) markBaiduAvatarError()
    }, BAIDU_AVATAR_READY_TIMEOUT_MS)
  }
  // A rejected WS handshake (engine briefly down) must not break the
  // mounted sequence: the stage still shows the connecting veil + controls.
  await chatConnect().catch(() => {})
  // Phase 6 (FR-026): join the LiveKit room already minted by startEngineL3Call
  // (reusing the same engine_session_id so no duplicate room or voice-agent is
  // spawned, and keeping chat WS owned by useChat on this page).
  const language = storedVoiceLanguage()
  callStartedAt.value = Date.now()
  try {
    await lk.start(
      language,
      state.conversation_id,
      state.livekit_url && state.livekit_token
        ? {
            sessionId: sessionId.value,
            livekitUrl: state.livekit_url,
            livekitToken: state.livekit_token,
            skipWs: true,
          }
        : undefined,
    )
  } catch {
    // Mic capture failures surface through LiveKit's own UI state.
  }
})

onUnmounted(() => {
  ended = true
  clearBaiduAvatarReadyTimer()
  resetBaiduVoiceFallbackPlayback(true)
  stopLedgerWatchers()
  lk.stop()
  chatDisconnect()
})
</script>

<template>
  <div class="call-shell">
    <!-- Not-ready / already-ended session: keep the site header so the parent
         can still navigate; only the ACTIVE call state is immersive (B4). -->
    <template v-if="launchMissing">
      <ParentHeader />
      <main class="call-missing">
        <div class="missing-card">
          <p class="missing-title">{{ t('parent.avatarCall.missingTitle') }}</p>
          <p class="missing-copy">{{ t('parent.avatarCall.missingCopy') }}</p>
          <button type="button" class="btn btn--primary" @click="backHome">
            {{ t('parent.avatarCall.backHome') }}
          </button>
        </div>
      </main>
    </template>

    <!-- Immersive call state (d09/m06): no site header — the in-page timer
         pill, stage, chips, caption bubble and the three reference controls. -->
    <main v-else class="call-page" data-testid="avatar-call-page">
      <!-- Top in-page pill: 本月面对面聊天还剩 mm:ss (m06 chip / d09 timer). -->
      <div class="call-timer" data-testid="avatar-call-minutes">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
          <circle cx="12" cy="12" r="8.5" />
          <path d="M12 7.5V12l3 2" />
        </svg>
        <span class="call-timer-text">{{ t('parent.avatarCall.minutesPill', { time: remainingBadge }) }}</span>
      </div>

      <!-- Big rounded portrait stage (m06: 2:3 portrait / d09: wide; Anam SFU
           streams 768x1152 2:3 portrait so keep a centered 2:3 portrait stage
           on desktop too, preventing cover-zoom face cropping). -->
      <section class="stage-card" :class="{ 'stage-card--portrait': isAnamSfu }">
        <div class="stage-screen">
          <video
            v-if="isAnamSfu"
            ref="anamVideoRef"
            class="stage-player stage-video"
            autoplay
            playsinline
            data-testid="anam-sfu-video"
          />
          <BaiduXilingPlayer
            v-else-if="baiduConfig"
            ref="baiduPlayerRef"
            :config="baiduConfig"
            class="stage-player"
            @state-changed="handleBaiduStateChanged"
            @render-error="handleBaiduRenderError"
          />
          <!-- F22 (NFR-C-02): persistent "AI-generated" corner badge on
               the avatar picture itself. -->
          <span class="stage-ai-tag" data-testid="avatar-call-ai-tag">{{
            t('parent.aiBadge.generated')
          }}</span>
          <div v-if="!baiduAvatarReady" class="stage-veil">
            <template v-if="!baiduAvatarError">
              <span class="veil-ring" aria-hidden="true"></span>
              <p class="veil-copy">{{ t('parent.avatarCall.statusConnecting') }}</p>
            </template>
            <template v-else>
              <p class="veil-copy veil-copy--warn">{{ baiduAvatarError }}</p>
              <button type="button" class="btn btn--ghost" @click="goFreeVoice">
                {{ t('parent.avatarCall.degradeVoice') }}
              </button>
            </template>
          </div>
        </div>
      </section>

      <!-- Capsule chips row: Wave-13 extras kept above the caption bubble,
           restyled to the reference capsule look. -->
      <div class="chip-row" data-testid="avatar-call-chips">
        <span class="status-pill" :class="`status-pill--${statusPill}`" data-testid="avatar-call-status">
          <span class="status-dot" aria-hidden="true"></span>
          {{ t(STATUS_KEY[statusPill]) }}
        </span>
        <!-- Wave 12 (Spec 17 FE-2): the language was pinned BEFORE the call on
             the prep page; this chip is read-only proof of which voice speaks. -->
        <span class="call-lang-chip" data-testid="avatar-call-language">{{ languageLabel }}</span>
        <!-- F22 (NFR-C-02): the avatar surface says who it is — AI, not the
             human doctor. Read-only, always visible while the call page is. -->
        <AiIdentityBadge note data-testid="avatar-call-ai-badge" />
        <button
          type="button"
          class="chip-btn"
          data-testid="avatar-call-chat-toggle"
          :aria-expanded="chatExpanded"
          @click="chatExpanded = !chatExpanded"
        >
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
            <path d="M4 7a2 2 0 0 1 2-2h12a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H10l-4.5 3.5V17H6a2 2 0 0 1-2-2V7Z" />
          </svg>
          {{ chatExpanded ? t('parent.avatarCall.collapseChat') : t('parent.avatarCall.expandChat') }}
        </button>
        <button type="button" class="chip-btn" @click="interruptSpeaking">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" aria-hidden="true">
            <path d="M9 6.5v11M14.5 6.5v11" />
          </svg>
          {{ t('parent.avatarCall.interrupt') }}
        </button>
        <button type="button" class="chip-btn" @click="openToolbox">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
            <path d="M4 8.5h16v10a1.5 1.5 0 0 1-1.5 1.5h-13A1.5 1.5 0 0 1 4 18.5v-10Z" />
            <path d="M9 8.5V6a2 2 0 0 1 2-2h2a2 2 0 0 1 2 2v2.5" />
          </svg>
          {{ t('parent.avatarCall.toolbox') }}
        </button>
        <button
          type="button"
          class="chip-btn"
          :class="{ 'chip-btn--active': baiduOutputMuted }"
          @click="toggleOutputMute"
        >
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
            <path d="M5 10v4h3l4 3.5v-11L8 10H5Z" />
            <path v-if="!baiduOutputMuted" d="M15.5 9.5a3.5 3.5 0 0 1 0 5" />
            <path v-else d="m15.5 9.5 4 5m0-5-4 5" />
          </svg>
          {{ baiduOutputMuted ? t('parent.avatarCall.unmute') : t('parent.avatarCall.mute') }}
        </button>
      </div>

      <!-- Caption bubble (d09/m06): idle copy is the approved reference
           string; live it mirrors the latest conversation line. -->
      <p v-if="captionsOn" class="caption-bubble" data-testid="avatar-call-caption">{{ captionLine }}</p>

      <!-- Conversation overlay: full log + composer (功能保留, opens from the
           对话记录 chip; closed in the immersive default). -->
      <div v-if="chatExpanded" class="chat-card" data-testid="avatar-call-chat">
        <header class="chat-head">
          <button
            type="button"
            class="chat-close"
            :aria-label="t('parent.avatarCall.collapseChat')"
            @click="chatExpanded = false"
          >
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" aria-hidden="true">
              <path d="m6.5 6.5 11 11m0-11-11 11" />
            </svg>
          </button>
        </header>
        <div class="chat-log">
          <template v-if="captionsOn">
            <p v-if="logTurns.length === 0 && !doctorThinking" class="chat-empty">
              {{ t('parent.avatarCall.chatEmpty') }}
            </p>
            <template v-for="turn in logTurns" :key="turn.key">
              <p v-if="turn.role === 'parent'" class="bubble bubble--parent">{{ turn.content }}</p>
              <template v-else>
                <p class="bubble bubble--doctor">{{ turn.content }}</p>
                <!-- WP5 (O7): show the source pill only when citations exist. -->
                <CitationPill v-if="turn.citations?.length" :citations="turn.citations" />
              </template>
            </template>
            <CitationPill v-if="kbSearching && !doctorThinking" searching />
            <p v-if="doctorThinking" class="bubble bubble--doctor bubble--thinking">
              {{ t('parent.avatarCall.thinking') }}
            </p>
          </template>
          <p v-else class="chat-empty">{{ t('parent.avatarCall.captionsOffNote') }}</p>
        </div>
        <form class="chat-form" @submit.prevent="sendChatText">
          <input
            v-model="chatDraft"
            type="text"
            class="chat-input"
            :placeholder="t('parent.avatarCall.chatPlaceholder')"
            :aria-label="t('parent.avatarCall.chatPlaceholder')"
          >
          <button type="submit" class="btn btn--primary chat-send" :disabled="!chatDraft.trim()">
            {{ t('u.send') }}
          </button>
        </form>
      </div>

      <!-- Reference control row: 显示字幕 (outline pill) | big green mic |
           返回首页 (outline pill). The end pill keeps the hangup→小结 flow. -->
      <div class="control-row" data-testid="avatar-call-controls">
        <button
          type="button"
          class="ctl ctl--pill"
          data-testid="avatar-call-captions"
          :aria-pressed="captionsOn"
          @click="toggleCaptions"
        >
          {{ captionsOn ? t('parent.avatarCall.captionsHide') : t('parent.avatarCall.captionsShow') }}
        </button>
        <button
          type="button"
          class="ctl ctl--mic"
          :class="{ 'ctl--mic-muted': isMuted }"
          :aria-pressed="!isMuted"
          :aria-label="isMuted ? t('parent.avatarCall.micOff') : t('parent.avatarCall.micOn')"
          data-testid="avatar-call-mic"
          @click="toggleMic"
        >
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
            <path d="M12 3.5a3 3 0 0 1 3 3v5a3 3 0 0 1-6 0v-5a3 3 0 0 1 3-3Z" />
            <path d="M6.5 11.5a5.5 5.5 0 0 0 11 0M12 17v3.5" />
            <path v-if="isMuted" d="M4.5 4 19.5 20" />
          </svg>
        </button>
        <button
          type="button"
          class="ctl ctl--pill"
          data-testid="avatar-call-end"
          :title="t('parent.avatarCall.endCall')"
          @click="endCall"
        >
          {{ t('parent.avatarCall.backHome') }}
        </button>
      </div>

      <!-- Zero-balance hand-off card -->
      <div v-if="ledgerDegrade" class="degrade-card" role="dialog" aria-modal="false" data-testid="avatar-call-degrade">
        <p class="degrade-title">{{ t('parent.avatarCall.zeroTitle') }}</p>
        <p class="degrade-copy">{{ t('parent.avatarCall.zeroCopy') }}</p>
        <button type="button" class="btn btn--primary" @click="goFreeVoice">
          {{ t('parent.avatarCall.zeroAction') }}
        </button>
      </div>

      <!-- In-call toolbox drawer -->
      <Transition name="drawer">
        <aside v-if="toolboxOpen" class="toolbox-drawer" data-testid="avatar-call-toolbox">
          <header class="toolbox-head">
            <p class="toolbox-title">{{ t('parent.avatarCall.toolboxTitle') }}</p>
            <button type="button" class="toolbox-close" @click="closeToolbox">
              {{ t('parent.avatarCall.toolboxClose') }}
            </button>
          </header>
          <p v-if="toolboxNote" class="toolbox-note">{{ toolboxNote }}</p>
          <p class="toolbox-hint">{{ t('parent.avatarCall.toolboxHint') }}</p>
          <p v-if="toolboxItems.length === 0" class="toolbox-empty">{{ t('parent.avatarCall.toolboxEmpty') }}</p>
          <ul v-else class="toolbox-list">
            <li v-for="item in toolboxItems" :key="item.id" class="toolbox-item">
              <span class="toolbox-item-title">{{ item.title }}</span>
              <span class="toolbox-item-actions">
                <button type="button" class="btn btn--ghost" :disabled="toolboxBusyId === item.id" @click="openToolDemo(item.id)">
                  {{ t('parent.avatarCall.watchDemo') }}
                </button>
                <button type="button" class="btn btn--ghost" :disabled="toolboxBusyId === item.id" @click="downloadToolPdf(item.id)">
                  {{ t('parent.avatarCall.downloadPdf') }}
                </button>
              </span>
            </li>
          </ul>
        </aside>
      </Transition>
    </main>
  </div>
</template>

<style scoped>
/* Immersive call shell (d09/m06). Mobile-first = m06 geometry; the single
   desktop tier starts at 1280 (AM8: same breakpoint as the site shell, so no
   hamburger-header + desktop-body mismatch in the 900–1279 band). */
.call-shell {
  min-height: 100dvh;
  background: var(--color-call-page-mobile);
  color: var(--color-body);
  font-family: var(--font-sans);
}

/* --- not-ready state (header kept, card restyled to tokens) --------------- */
.call-missing {
  display: grid;
  place-items: center;
  min-height: 72vh;
  padding: 24px;
}

.missing-card {
  max-width: 380px;
  width: 100%;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-card);
  background: var(--color-card);
  padding: 26px 22px;
  text-align: center;
  box-shadow: var(--shadow-card);
}

.missing-title {
  margin: 0;
  font-family: var(--font-serif);
  font-size: 19px;
  font-weight: 700;
  color: var(--color-heading);
}

.missing-copy {
  margin: 10px 0 16px;
  font-size: 13px;
  line-height: 1.7;
  color: var(--color-secondary);
}

/* --- immersive call page --------------------------------------------------- */
.call-page {
  position: relative;
  max-width: 1200px;
  margin: 0 auto;
  padding: 14px 12px 18px;
  box-sizing: border-box;
  display: flex;
  flex-direction: column;
  min-height: 100dvh;
}

/* m06 timer chip: centered above the stage, cream-green capsule. */
.call-timer {
  align-self: center;
  display: inline-flex;
  align-items: center;
  gap: 8px;
  border-radius: var(--radius-pill);
  background: var(--color-call-chip);
  color: var(--color-primary-active);
  font-size: 15px;
  font-weight: 500;
  padding: 10px 22px;
  white-space: nowrap;
}

.call-timer svg {
  width: 20px;
  height: 20px;
  flex: none;
}

.call-timer-text {
  font-variant-numeric: tabular-nums;
  letter-spacing: 0.3px;
}

/* m06 stage: 2:3 portrait, radius 20, warm shadow. */
.stage-card {
  margin-top: 14px;
  border-radius: 20px;
  background: var(--color-stage);
  overflow: hidden;
  box-shadow: var(--shadow-call-stage-mobile);
}

.stage-screen {
  position: relative;
  width: 100%;
  aspect-ratio: 2 / 3;
  max-height: 68vh;
  overflow: hidden;
}

.stage-player {
  position: absolute;
  inset: 0;
}

.stage-player :deep(iframe) {
  width: 100%;
  height: 100%;
  border: none;
  display: block;
}

.stage-video {
  width: 100%;
  height: 100%;
  object-fit: contain;
  object-position: center center;
  display: block;
  background: var(--color-stage);
}

/* F22: corner badge on the avatar picture (NFR-C-02 「AI 生成」角标). */
.stage-ai-tag {
  position: absolute;
  top: 10px;
  right: 10px;
  z-index: 2;
  border-radius: 999px;
  background: rgba(47, 82, 67, 0.78);
  color: var(--color-call-on-green);
  font-size: 11px;
  font-weight: 600;
  letter-spacing: 0.04em;
  padding: 3px 10px;
  pointer-events: none;
}

.stage-veil {
  position: absolute;
  inset: 0;
  display: grid;
  place-items: center;
  align-content: center;
  gap: 14px;
  background: linear-gradient(150deg, rgba(27, 67, 50, 0.92), rgba(41, 77, 57, 0.88));
  text-align: center;
  padding: 20px;
}

.veil-ring {
  width: 54px;
  height: 54px;
  border-radius: 50%;
  border: 3px solid rgba(246, 244, 236, 0.25);
  border-top-color: var(--color-border);
  animation: veil-spin 1.1s linear infinite;
}

@keyframes veil-spin {
  to {
    transform: rotate(360deg);
  }
}

.veil-copy {
  margin: 0;
  color: var(--color-card);
  font-size: 14px;
}

.veil-copy--warn {
  line-height: 1.7;
  max-width: 420px;
}

/* --- chips row (Wave-13 extras, reference capsule look) -------------------- */
.chip-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: center;
  gap: 8px;
  margin: 16px 0 10px;
}

.chip-btn {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-pill);
  background: var(--color-card);
  color: var(--color-body);
  font-family: inherit;
  font-size: 13px;
  font-weight: 600;
  padding: 8px 14px;
  cursor: pointer;
  white-space: nowrap;
}

.chip-btn svg {
  width: 15px;
  height: 15px;
  flex: none;
}

.chip-btn:active {
  background: var(--color-panel);
}

.chip-btn--active {
  border-color: var(--color-primary);
  background: var(--color-panel);
  color: var(--color-heading);
}

/* Status capsule (live call state). */
.status-pill {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  border-radius: var(--radius-pill);
  border: 1px solid var(--color-border);
  background: var(--color-card);
  color: var(--color-heading);
  font-size: 12.5px;
  padding: 8px 14px;
}

.status-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: var(--color-secondary);
}

.status-pill--listening .status-dot {
  background: var(--color-success);
  animation: dot-breathe 1.6s ease-in-out infinite;
}

.status-pill--replying {
  background: var(--color-panel);
}

.status-pill--replying .status-dot {
  background: var(--color-success);
  animation: dot-breathe 1.1s ease-in-out infinite;
}

.status-pill--toolbox {
  background: var(--color-warn-bg);
  border-color: var(--color-warn-border);
  color: var(--color-warn);
}

.status-pill--toolbox .status-dot {
  background: var(--color-warn);
}

.status-pill--error {
  background: var(--color-urgent-bg);
  border-color: var(--color-urgent-border);
  color: var(--color-urgent);
}

.status-pill--error .status-dot {
  background: var(--color-urgent);
}

@keyframes dot-breathe {
  0%,
  100% {
    transform: scale(1);
    opacity: 1;
  }
  50% {
    transform: scale(1.35);
    opacity: 0.55;
  }
}

/* Wave 12: read-only language chip (pinned on the prep page before minting). */
.call-lang-chip {
  display: inline-flex;
  align-items: center;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-pill);
  background: var(--color-card);
  color: var(--color-secondary);
  font-size: 12px;
  font-weight: 600;
  padding: 8px 14px;
  white-space: nowrap;
}

/* --- caption bubble (d09/m06): deep green pill under the stage ------------ */
.caption-bubble {
  margin: 0 auto 12px;
  max-width: min(620px, 94%);
  box-sizing: border-box;
  border-radius: var(--radius-pill);
  background: var(--color-call-caption);
  color: var(--color-call-on-green);
  font-size: 16px;
  font-weight: 500;
  line-height: 1.5;
  text-align: center;
  padding: 11px 22px;
  white-space: pre-wrap;
  word-break: break-word;
}

/* --- conversation overlay --------------------------------------------------
   Full log + composer in a floating card; the 对话记录 chip opens it above
   the controls. Kept from Wave 13 (功能保留), restyled to tokens. */
.chat-card {
  position: fixed;
  left: 50%;
  bottom: 150px;
  transform: translateX(-50%);
  z-index: 70;
  width: min(620px, calc(100vw - 24px));
  max-height: 46vh;
  display: flex;
  flex-direction: column;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-card);
  background: var(--color-card);
  box-shadow: var(--shadow-card);
  overflow: hidden;
  box-sizing: border-box;
}

.chat-head {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  padding: 10px 12px 0;
}

.chat-close {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 30px;
  height: 30px;
  border: 1px solid var(--color-border);
  border-radius: 50%;
  background: var(--color-panel);
  color: var(--color-secondary);
  cursor: pointer;
  padding: 0;
}

.chat-close svg {
  width: 14px;
  height: 14px;
}

.chat-log {
  flex: 1;
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding: 10px 16px 14px;
  overflow-y: auto;
  min-height: 0;
}

.chat-empty {
  margin: 6px 0;
  text-align: center;
  font-size: 12.5px;
  color: var(--color-secondary);
}

.bubble {
  margin: 0;
  max-width: 86%;
  padding: 8px 13px;
  border-radius: 14px;
  font-size: 13px;
  line-height: 1.6;
  white-space: pre-wrap;
  word-break: break-word;
}

.bubble--parent {
  align-self: flex-end;
  background: var(--color-panel);
  color: var(--color-heading);
}

.bubble--doctor {
  align-self: flex-start;
  background: var(--color-panel);
  border: 1px solid var(--color-border);
  color: var(--color-body);
}

.bubble--thinking {
  border-style: dashed;
  color: var(--color-secondary);
}

.chat-form {
  display: flex;
  gap: 8px;
  padding: 10px 12px 14px;
  border-top: 1px solid var(--color-border);
}

.chat-input {
  flex: 1;
  min-width: 0;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-pill);
  background: var(--color-card);
  padding: 10px 16px;
  font-family: inherit;
  font-size: 13px;
  color: var(--color-body);
  outline: none;
}

.chat-input:focus {
  border-color: var(--color-primary);
}

.chat-send {
  padding: 10px 16px;
}

.btn {
  border-radius: var(--radius-pill);
  font-family: inherit;
  font-size: 13px;
  font-weight: 600;
  padding: 10px 18px;
  cursor: pointer;
  white-space: nowrap;
}

.btn--primary {
  border: none;
  background: var(--color-primary);
  color: var(--color-card);
}

.btn--primary:disabled {
  background: var(--color-disabled);
  cursor: not-allowed;
}

.btn--ghost {
  border: 1px solid var(--color-border);
  background: transparent;
  color: var(--color-secondary);
}

/* --- reference control row (显示字幕 | mic | 返回首页) --------------------- */
.control-row {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 20px;
  margin-top: auto;
  padding: 10px 0 8px;
}

.ctl {
  cursor: pointer;
}

/* Outline pills (m06: 108×47.5 → practical 108×48). */
.ctl--pill {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-width: 108px;
  min-height: 48px;
  box-sizing: border-box;
  padding: 0 18px;
  border: 2px solid var(--color-primary);
  border-radius: var(--radius-pill);
  background: transparent;
  color: var(--color-primary-active);
  font-family: inherit;
  font-size: 16px;
  font-weight: 600;
  letter-spacing: 0.5px;
  white-space: nowrap;
}

.ctl--pill:active {
  background: var(--color-call-chip);
}

/* Big green mic circle (m06: 99px). */
.ctl--mic {
  width: 99px;
  height: 99px;
  flex: none;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  border: none;
  border-radius: 50%;
  background: var(--color-call-mic);
  color: var(--color-call-on-green);
  box-shadow: var(--shadow-call-mic);
}

.ctl--mic svg {
  width: 42px;
  height: 42px;
}

.ctl--mic:active {
  background: var(--color-primary-active);
}

.ctl--mic-muted {
  background: transparent;
  border: 2px solid var(--color-primary);
  color: var(--color-primary-active);
  box-shadow: none;
}

/* --- zero-balance hand-off card (unchanged behaviour, tokens only) --------- */
.degrade-card {
  position: fixed;
  left: 50%;
  bottom: 26px;
  transform: translateX(-50%);
  z-index: 80;
  width: min(420px, calc(100vw - 32px));
  border: 1px solid var(--color-border);
  border-radius: var(--radius-card);
  background: var(--color-card);
  box-shadow: var(--shadow-card);
  padding: 20px 20px 18px;
  text-align: center;
  box-sizing: border-box;
}

.degrade-title {
  margin: 0;
  font-size: 16px;
  font-weight: 700;
  color: var(--color-heading);
}

.degrade-copy {
  margin: 8px 0 14px;
  font-size: 13px;
  line-height: 1.7;
  color: var(--color-secondary);
}

.degrade-card .btn--primary {
  width: 100%;
}

/* --- in-call toolbox drawer (kept from Wave 13) ----------------------------- */
.toolbox-drawer {
  position: fixed;
  top: 0;
  right: 0;
  bottom: 0;
  z-index: 85;
  width: min(400px, 92vw);
  background: var(--color-card);
  border-left: 1px solid var(--color-border);
  box-shadow: -18px 0 48px rgba(27, 67, 50, 0.2);
  padding: 18px 18px 24px;
  overflow-y: auto;
  box-sizing: border-box;
}

.drawer-enter-active,
.drawer-leave-active {
  transition: transform 200ms ease;
}

.drawer-enter-from,
.drawer-leave-to {
  transform: translateX(100%);
}

.toolbox-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
}

.toolbox-title {
  margin: 0;
  font-size: 16px;
  font-weight: 700;
  color: var(--color-heading);
}

.toolbox-close {
  border: 1px solid var(--color-border);
  border-radius: var(--radius-pill);
  background: transparent;
  color: var(--color-secondary);
  font-family: inherit;
  font-size: 12.5px;
  padding: 7px 14px;
  cursor: pointer;
}

.toolbox-note {
  margin: 12px 0 0;
  border: 1px solid var(--color-warn-border);
  border-radius: 12px;
  background: var(--color-warn-bg);
  color: var(--color-warn);
  font-size: 12.5px;
  line-height: 1.6;
  padding: 9px 12px;
}

.toolbox-hint {
  margin: 10px 0 0;
  font-size: 12px;
  color: var(--color-secondary);
}

.toolbox-empty {
  margin: 18px 0;
  text-align: center;
  font-size: 12.5px;
  color: var(--color-secondary);
}

.toolbox-list {
  list-style: none;
  margin: 12px 0 0;
  padding: 0;
  display: grid;
  gap: 10px;
}

.toolbox-item {
  border: 1px solid var(--color-border);
  border-radius: 16px;
  background: var(--color-panel);
  padding: 12px 14px;
}

.toolbox-item-title {
  display: block;
  font-size: 13.5px;
  font-weight: 600;
  color: var(--color-body);
  line-height: 1.5;
}

.toolbox-item-actions {
  display: flex;
  gap: 8px;
  margin-top: 10px;
}

/* --- desktop ≥1280: d09 geometry -------------------------------------------
   AM8 sweep: the page's old 900/899 queries move to the shell's 1280/1279
   breakpoints — 900–1279 now renders the (hamburger-header-consistent) mobile
   composition instead of pairing a hamburger header with a desktop body. */
@media (min-width: 1280px) {
  .call-shell {
    background: var(--color-call-page);
  }

  .call-page {
    padding: 14px 16px 20px;
  }

  /* d09 timer pill: overlaid on the stage's top-right, 22px inside the frame. */
  .call-timer {
    position: absolute;
    top: 58px;
    right: 30px;
    z-index: 3;
    background: var(--color-call-timer);
    color: var(--color-call-timer-text);
    font-size: 25px;
    font-weight: 400;
    letter-spacing: 0.7px;
    padding: 16px 34px;
    box-shadow: var(--shadow-call-timer);
  }

  .call-timer svg {
    width: 30px;
    height: 30px;
  }

  /* d09 stage: 1197×612 on a 1440 screen, radius 36. */
  .stage-card {
    margin-top: 14px;
    border-radius: 36px;
    box-shadow: var(--shadow-call-stage);
  }

  .stage-screen {
    aspect-ratio: 1197 / 612;
    max-height: none;
  }

  /* Anam SFU streams 768x1152 (2:3 portrait): keep a centered 2:3 portrait
     stage on desktop so full head, face, mouth, and shoulders stay visible
     above the controls with zero cover-zoom cropping and zero distortion. */
  .stage-card--portrait {
    width: min(440px, calc(62vh * 2 / 3));
    margin: 14px auto 0;
  }

  .stage-card--portrait .stage-screen {
    aspect-ratio: 2 / 3;
    max-height: 62vh;
  }

  /* The timer pill owns the stage's top-right (d09); the F22 AI 生成 tag
     moves to the top-left corner so both stay visible. */
  .stage-ai-tag {
    font-size: 13px;
    top: 18px;
    right: auto;
    left: 20px;
  }

  .veil-copy {
    font-size: 16px;
  }

  .chip-btn,
  .status-pill,
  .call-lang-chip {
    font-size: 13.5px;
    padding: 9px 16px;
  }

  .chip-row {
    margin: 14px 0 10px;
  }

  /* d09 caption line is a single 33px line in the mock; live replies are
     multi-line, so 24px keeps the pill readable without covering the stage. */
  .caption-bubble {
    font-size: 24px;
    padding: 14px 30px;
    max-width: min(760px, 80%);
    margin-bottom: 14px;
  }

  .chat-card {
    bottom: 190px;
    max-height: 50vh;
  }

  /* d09 controls: mic 127px circle, 198×86 pills, 28px labels. */
  .control-row {
    gap: 40px;
    padding: 12px 0 10px;
  }

  .ctl--pill {
    min-width: 198px;
    min-height: 86px;
    font-size: 28px;
    font-weight: 500;
    letter-spacing: 1px;
    padding: 0 26px;
  }

  .ctl--mic {
    width: 127px;
    height: 127px;
    background: var(--color-call-mic-desktop);
    box-shadow: var(--shadow-call-mic);
  }

  .ctl--mic svg {
    width: 56px;
    height: 56px;
  }

  .ctl--mic-muted {
    background: transparent;
  }

  .ctl--mic-muted svg {
    width: 50px;
    height: 50px;
  }
}

@media (prefers-reduced-motion: reduce) {
  .veil-ring,
  .status-dot {
    animation: none;
  }
}
</style>
