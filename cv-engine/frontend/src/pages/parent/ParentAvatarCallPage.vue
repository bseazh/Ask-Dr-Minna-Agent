<script setup lang="ts">
// Parent face-to-face avatar call page (Spec 16 M-E2). A warm cream stage
// with the Baidu Xiling real-time avatar in a large rounded card, a cream
// conversation panel beside it, and the full commercial loop. The call rides
// the LiveKit room (Phase 6 / FR-026): the parent mic publishes into the room,
// the voice-agent does ASR / brain / TTS, and the browser taps the agent's
// audio track (WebAudio) to feed the Baidu player — picture + lip-sync render
// locally while the ledger lifecycle (first utterance / pause / tick / finish)
// is reported by the voice-agent against the session-center conversation
// (FR-027). The browser never reports duration; the two-minute reminder is
// spoken by the agent from the server-side copy (FR-028).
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
  type BaiduXilingSessionConfig,
  type SessionLaunchState,
} from '../../utils/sessionLaunchState'
import { fetchHomeCatalog, fetchPlayUrl, toMediaUrl } from '../../services/catalog'

const router = useRouter()
const route = useRoute()
const { t } = useI18n()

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
const pendingBaiduAudioEvents: BaiduXilingAudioEvent[] = []

const baiduConfig = computed<BaiduXilingSessionConfig | null>(() => launchState.value?.baidu_xiling ?? null)
const characterId = computed(() => launchState.value?.character_id || '')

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
  loadHistory,
  sendWSMessage,
  interrupt: interruptDoctor,
} = useChat(() => sessionId.value)

// The parent mic is captured through the direct WebRTC peer; on a Baidu
// session the engine ASR listens to that track.
const micReady = ref(false)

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

// --- greeting stage (FR-028: the agent speaks the server-side welcome copy
// into the room; the browser only tracks whether it already started) ----------
const greetingSeen = ref(false)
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
const statusPill = computed<'connecting' | 'welcome' | 'listening' | 'replying' | 'toolbox' | 'error'>(() => {
  if (baiduAvatarError.value) return 'error'
  if (toolboxOpen.value) return 'toolbox'
  if (!baiduAvatarReady.value) return 'connecting'
  if (!greetingSeen.value) return 'welcome'
  if (avatarStatus.value === 'speaking' || avatarStatus.value === 'processing') return 'replying'
  return 'listening'
})

const STATUS_KEY: Record<string, string> = {
  connecting: 'parent.avatarCall.statusConnecting',
  welcome: 'parent.avatarCall.statusWelcome',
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

// --- LiveKit audio tap (FR-026: 声音由浏览器喂给百度数字人) -----------------
// The voice-agent publishes the synthesized reply into the room. The browser
// taps that remote track through WebAudio, decimates it to the Baidu render
// rate, and streams PCM16 frames to the player as AUDIO_STREAM_RENDER events
// — the avatar renders picture + lip-sync from exactly the audio the parent
// hears. A muted <audio> keeps the raw playback silent so nothing double-plays.
const METERED_ELEMENT_FALLBACK_RATE = 16000
const TAP_FRAME_SAMPLES = 1600 // 100 ms of PCM16 @16k per Baidu event

let tapCtx: AudioContext | null = null
let tapSource: MediaStreamAudioSourceNode | null = null
let tapProcessor: ScriptProcessorNode | null = null
let tapSilentGain: GainNode | null = null
let tapSampleRate = METERED_ELEMENT_FALLBACK_RATE
let tapPending: number[] = []
let replyRequestId = ''
let replyFirstChunkPending = false
let replyTurnSeq = 0

function ensureMutedRemoteElement(): HTMLAudioElement {
  const el = document.createElement('audio')
  el.autoplay = true
  el.muted = true
  el.setAttribute('playsinline', '')
  return el
}

function downsampleToInt16(input: Float32Array, ratio: number): number[] {
  const out: number[] = []
  for (let i = 0; i < input.length; i += ratio) {
    const s = Math.max(-1, Math.min(1, input[i]))
    out.push(Math.round(s * 32767))
  }
  return out
}

function pcm16ToBase64(samples: number[]): string {
  const bytes = new Uint8Array(samples.length * 2)
  const view = new DataView(bytes.buffer)
  for (let i = 0; i < samples.length; i++) {
    view.setInt16(i * 2, samples[i], true)
  }
  let binary = ''
  const CHUNK = 0x8000
  for (let i = 0; i < bytes.length; i += CHUNK) {
    binary += String.fromCharCode(...bytes.subarray(i, i + CHUNK))
  }
  return window.btoa(binary)
}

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

function startReplyUtterance() {
  replyTurnSeq += 1
  replyRequestId = globalThis.crypto?.randomUUID?.() || `reply-${Date.now()}`
  replyFirstChunkPending = true
}

function finishReplyUtterance() {
  if (!replyRequestId) return
  feedReplyAudioEvent({ requestId: replyRequestId, audio: '', first: false, last: true, turnSeq: replyTurnSeq })
  replyRequestId = ''
  replyFirstChunkPending = false
}

function handleTappedAudio(input: Float32Array) {
  if (!replyRequestId) return
  const ratio = Math.max(1, Math.round(tapSampleRate / METERED_ELEMENT_FALLBACK_RATE))
  tapPending.push(...downsampleToInt16(input, ratio))
  while (tapPending.length >= TAP_FRAME_SAMPLES) {
    const frame = tapPending.splice(0, TAP_FRAME_SAMPLES)
    feedReplyAudioEvent({
      requestId: replyRequestId,
      audio: pcm16ToBase64(frame),
      first: replyFirstChunkPending,
      last: false,
      turnSeq: replyTurnSeq,
    })
    replyFirstChunkPending = false
  }
}

function stopAudioTap() {
  try {
    tapProcessor?.disconnect()
    tapSource?.disconnect()
    tapSilentGain?.disconnect()
  } catch {}
  tapProcessor = null
  tapSource = null
  tapSilentGain = null
  if (tapCtx && tapCtx.state !== 'closed') void tapCtx.close().catch(() => {})
  tapCtx = null
  tapPending = []
}

watch(lk.remoteAudioTrack, (track) => {
  if (!track) return
  stopAudioTap()
  const AudioContextCtor = window.AudioContext
    || (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext
  if (!AudioContextCtor) return
  const ctx = new AudioContextCtor()
  tapCtx = ctx
  tapSampleRate = ctx.sampleRate
  tapSource = ctx.createMediaStreamSource(new MediaStream([track]))
  tapProcessor = ctx.createScriptProcessor(2048, 1, 1)
  tapProcessor.onaudioprocess = (ev) => {
    handleTappedAudio(new Float32Array(ev.inputBuffer.getChannelData(0)))
  }
  // A zero-gain tail keeps the processing graph pulling (muted output).
  tapSilentGain = ctx.createGain()
  tapSilentGain.gain.value = 0
  tapSource.connect(tapProcessor)
  tapProcessor.connect(tapSilentGain)
  tapSilentGain.connect(ctx.destination)
}, { immediate: true })

lk.setRemoteAudioElement(ensureMutedRemoteElement())

// Utterance boundaries ride the agent state the engine relays: speaking starts
// a fresh Baidu render request, leaving speaking closes it (last=true).
watch(avatarStatus, (status, prev) => {
  if (status === 'speaking' && prev !== 'speaking') {
    greetingSeen.value = true
    startReplyUtterance()
  } else if (prev === 'speaking' && status !== 'speaking') {
    finishReplyUtterance()
  }
  if (status === 'speaking') {
    greetingSeen.value = true
  }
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
    // FR-003: the avatar media path is up — tell the engine to start the
    // one-time server-side welcome greeting. The engine speaks the confirmed
    // copy verbatim (no Brain, no billing); a duplicate signal is harmless
    // because the engine keeps a one-shot guard per session.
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

// WP5: captions (the conversation text) default OFF on the call page — the
// parent is here to talk, not to read. The topbar toggle reveals both sides'
// bubbles plus the thinking line; nothing renders while it is off.
const captionsOn = ref(false)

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
  applyBaiduVoiceOutputMuted()
  if (!baiduOutputMuted.value && baiduVoiceAudioContext?.state === 'suspended') {
    await baiduVoiceAudioContext.resume().catch(() => {})
  }
  baiduPlayerRef.value?.muteAudio(baiduOutputMuted.value)
}

// --- in-call toolbox drawer --------------------------------------------------
const toolboxOpen = ref(false)
const toolboxItems = ref<{ id: string; title: string }[]>([])
const toolboxBusyId = ref('')
const toolboxNote = ref('')

async function loadToolbox() {
  try {
    const home = await fetchHomeCatalog()
    toolboxItems.value = home.toolbox.map(item => ({
      id: item.id,
      title: item.title_zh || item.title_en || item.id,
    }))
  } catch {
    toolboxItems.value = []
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
  lk.stop()
  stopAudioTap()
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
  if (characterId.value) loadHistory(characterId.value)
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
    micReady.value = false
  }
})

onUnmounted(() => {
  ended = true
  clearBaiduAvatarReadyTimer()
  resetBaiduVoiceFallbackPlayback(true)
  stopLedgerWatchers()
  stopAudioTap()
  lk.stop()
  chatDisconnect()
})
</script>

<template>
  <div class="call-shell">
    <!-- WP4: immersive page — the bottom tab bar would cover the own controls. -->
  <ParentHeader immersive />

    <!-- Missing / already-ended session: gentle cream card, no dark state. -->
    <main v-if="launchMissing" class="call-missing">
      <div class="missing-card">
        <p class="missing-title">{{ t('parent.avatarCall.missingTitle') }}</p>
        <p class="missing-copy">{{ t('parent.avatarCall.missingCopy') }}</p>
        <button type="button" class="btn btn--primary" @click="backHome">
          {{ t('parent.avatarCall.backHome') }}
        </button>
      </div>
    </main>

    <main v-else class="call-page" data-testid="avatar-call-page">
      <!-- Top status bar: minutes badge + live status pill. -->
      <div class="call-topbar">
        <span class="status-pill" :class="`status-pill--${statusPill}`" data-testid="avatar-call-status">
          <span class="status-dot" aria-hidden="true"></span>
          {{ t(STATUS_KEY[statusPill]) }}
        </span>
        <span v-if="statusPill === 'welcome'" class="welcome-note">{{ t('parent.avatarCall.welcomeNote') }}</span>
        <!-- Wave 12 (Spec 17 FE-2): the language was pinned BEFORE the call on
             the prep page; this chip is read-only proof of which voice speaks. -->
        <span class="call-lang-chip" data-testid="avatar-call-language">{{ languageLabel }}</span>
        <!-- F22 (NFR-C-02): the avatar surface says who it is — AI, not the
             human doctor. Read-only, always visible while the call page is. -->
        <AiIdentityBadge note data-testid="avatar-call-ai-badge" />
        <!-- WP5: captions toggle, default off, lives in the top bar. -->
        <button
          type="button"
          class="captions-toggle"
          :class="{ 'captions-toggle--on': captionsOn }"
          :aria-pressed="captionsOn"
          data-testid="avatar-call-captions"
          @click="captionsOn = !captionsOn"
        >
          {{ captionsOn ? t('parent.avatarCall.captionsHide') : t('parent.avatarCall.captionsShow') }}
        </button>
        <span class="minutes-badge" data-testid="avatar-call-minutes">
          {{ t('parent.avatarCall.minutesLeft') }}
          <strong>{{ remainingBadge }}</strong>
        </span>
      </div>

      <div class="call-layout">
        <!-- Stage column -->
        <section class="stage-col">
          <div class="stage-card">
            <div class="stage-screen">
              <BaiduXilingPlayer
                v-if="baiduConfig"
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

            <!-- Master control bar -->
            <div class="control-bar" data-testid="avatar-call-controls">
              <button type="button" class="ctl" :class="{ 'ctl--active': !isMuted }" @click="toggleMic">
                <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
                  <path d="M12 4a3 3 0 0 1 3 3v5a3 3 0 0 1-6 0V7a3 3 0 0 1 3-3Z" />
                  <path d="M6.5 11.5a5.5 5.5 0 0 0 11 0M12 17v3.5" />
                </svg>
                <span>{{ isMuted ? t('parent.avatarCall.micOff') : t('parent.avatarCall.micOn') }}</span>
              </button>
              <button type="button" class="ctl" @click="interruptSpeaking">
                <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" aria-hidden="true">
                  <path d="M9 6.5v11M14.5 6.5v11" />
                </svg>
                <span>{{ t('parent.avatarCall.interrupt') }}</span>
              </button>
              <button type="button" class="ctl" @click="openToolbox">
                <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
                  <path d="M4 8.5h16v10a1.5 1.5 0 0 1-1.5 1.5h-13A1.5 1.5 0 0 1 4 18.5v-10Z" />
                  <path d="M9 8.5V6a2 2 0 0 1 2-2h2a2 2 0 0 1 2 2v2.5" />
                </svg>
                <span>{{ t('parent.avatarCall.toolbox') }}</span>
              </button>
              <button type="button" class="ctl" :class="{ 'ctl--active': baiduOutputMuted }" @click="toggleOutputMute">
                <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
                  <path d="M5 10v4h3l4 3.5v-11L8 10H5Z" />
                  <path v-if="!baiduOutputMuted" d="M15.5 9.5a3.5 3.5 0 0 1 0 5" />
                  <path v-else d="m15.5 9.5 4 5m0-5-4 5" />
                </svg>
                <span>{{ baiduOutputMuted ? t('parent.avatarCall.unmute') : t('parent.avatarCall.mute') }}</span>
              </button>
              <button type="button" class="ctl ctl--end" data-testid="avatar-call-end" @click="endCall">
                <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" aria-hidden="true">
                  <path d="M4 14.5c4.8-4.6 11.2-4.6 16 0l-2.2 2.6c-1-.8-2.3-1.4-3.6-1.7l-.4-2.6a10 10 0 0 0-3.6 0l-.4 2.6c-1.3.3-2.6.9-3.6 1.7L4 14.5Z" />
                </svg>
                <span>{{ t('parent.avatarCall.endCall') }}</span>
              </button>
            </div>
          </div>
        </section>

        <!-- Conversation column -->
        <section class="chat-col" :class="{ 'chat-col--open': chatExpanded }">
          <div class="chat-card">
            <button
              type="button"
              class="chat-toggle"
              data-testid="avatar-call-chat-toggle"
              :aria-expanded="chatExpanded"
              @click="chatExpanded = !chatExpanded"
            >
              {{ chatExpanded ? t('parent.avatarCall.collapseChat') : t('parent.avatarCall.expandChat') }}
              <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.8" :class="{ flip: chatExpanded }" aria-hidden="true">
                <path d="m4 6 4 4 4-4" stroke-linecap="round" stroke-linejoin="round" />
              </svg>
            </button>
            <div class="chat-log" data-testid="avatar-call-chat">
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
        </section>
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
.call-shell {
  min-height: 100dvh;
  background: var(--color-page);
  color: var(--color-body);
  font-family: 'Noto Serif SC', 'Songti SC', serif;
}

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
  border-radius: 20px;
  background: var(--color-card);
  padding: 26px 22px;
  text-align: center;
  box-shadow: 0 14px 34px rgba(27, 67, 50, 0.1);
}

.missing-title {
  margin: 0;
  font-size: 17px;
  font-weight: 700;
  color: var(--color-heading);
}

.missing-copy {
  margin: 10px 0 16px;
  font-size: 13px;
  line-height: 1.7;
  color: var(--color-secondary);
}

.call-page {
  position: relative;
  max-width: 1180px;
  margin: 0 auto;
  padding: 14px 16px 26px;
  box-sizing: border-box;
}

.call-topbar {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  margin-bottom: 12px;
}

/* F22: corner badge on the avatar picture (NFR-C-02 「AI 生成」角标). */
.stage-ai-tag {
  position: absolute;
  top: 10px;
  right: 10px;
  z-index: 2;
  border-radius: 999px;
  background: rgba(47, 82, 67, 0.78);
  color: #f4f1e6;
  font-size: 11px;
  font-weight: 600;
  letter-spacing: 0.04em;
  padding: 3px 10px;
  pointer-events: none;
}

/* Wave 12: read-only language chip (pinned on the prep page before minting). */
.call-lang-chip {
  display: inline-flex;
  align-items: center;
  border: 1px solid var(--color-border);
  border-radius: 999px;
  background: var(--color-panel);
  color: var(--color-secondary);
  font-size: 11.5px;
  font-weight: 600;
  padding: 5px 12px;
  white-space: nowrap;
}

/* WP5: captions toggle — quiet chip when off, brand green when on. */
.captions-toggle {
  display: inline-flex;
  align-items: center;
  border: 1px solid var(--color-border);
  border-radius: 999px;
  background: var(--color-card);
  color: var(--color-secondary);
  font-size: 11.5px;
  font-weight: 600;
  padding: 5px 12px;
  white-space: nowrap;
  cursor: pointer;
}

.captions-toggle--on {
  border-color: var(--color-primary);
  background: var(--color-panel);
  color: var(--color-heading);
}

.status-pill {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  border-radius: 999px;
  border: 1px solid var(--color-border);
  background: var(--color-card);
  color: var(--color-heading);
  font-size: 12.5px;
  padding: 6px 14px;
}

.status-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: var(--color-secondary);
}

.status-pill--welcome {
  background: var(--color-panel);
  border-color: var(--color-border);
}

.status-pill--welcome .status-dot {
  background: var(--color-success);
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

.welcome-note {
  font-size: 11.5px;
  color: var(--color-secondary);
}

.minutes-badge {
  margin-left: auto;
  display: inline-flex;
  align-items: center;
  gap: 8px;
  border: 1px solid var(--color-border);
  border-radius: 999px;
  background: var(--color-card);
  color: var(--color-heading);
  font-size: 12px;
  padding: 6px 14px;
  white-space: nowrap;
}

.minutes-badge strong {
  font-family: 'Azeret Mono', ui-monospace, monospace;
  font-size: 13px;
  font-variant-numeric: tabular-nums;
}

.reminder-banner {
  border: 1px solid var(--color-warn-border);
  border-radius: 14px;
  background: linear-gradient(115deg, #f9f1dd, #f4e7c3);
  color: var(--color-warn);
  font-size: 13px;
  line-height: 1.7;
  padding: 10px 16px;
  margin-bottom: 12px;
  box-shadow: 0 8px 20px rgba(200, 154, 60, 0.16);
}

.call-layout {
  display: grid;
  grid-template-columns: 1fr;
  gap: 14px;
}

.stage-card {
  border: 1px solid var(--color-border);
  border-radius: 24px;
  background: var(--color-card);
  overflow: hidden;
  box-shadow: 0 18px 44px rgba(27, 67, 50, 0.12);
}

.stage-screen {
  position: relative;
  width: 100%;
  aspect-ratio: 4 / 3;
  background: var(--color-stage);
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

/* Master control bar */
.control-bar {
  display: flex;
  align-items: stretch;
  justify-content: center;
  gap: 8px;
  padding: 12px;
  background: var(--color-panel);
  border-top: 1px solid var(--color-border);
  flex-wrap: wrap;
}

.ctl {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  border: 1px solid var(--color-border);
  border-radius: 999px;
  background: var(--color-card);
  color: var(--color-body);
  font-family: inherit;
  font-size: 12.5px;
  padding: 10px 16px;
  cursor: pointer;
  white-space: nowrap;
}

.ctl svg {
  width: 17px;
  height: 17px;
  flex: none;
}

.ctl:active {
  background: var(--color-panel);
}

.ctl--active {
  background: var(--color-panel);
  border-color: var(--color-border);
  color: var(--color-heading);
}

.ctl--end {
  background: var(--color-urgent);
  border-color: var(--color-urgent);
  color: var(--color-card);
  font-weight: 700;
  padding: 10px 22px;
}

.ctl--end:active {
  background: var(--color-urgent-active);
}

/* Conversation card */
.chat-card {
  border: 1px solid var(--color-border);
  border-radius: 24px;
  background: var(--color-card);
  overflow: hidden;
  display: flex;
  flex-direction: column;
  min-height: 220px;
}

.chat-toggle {
  display: flex;
  align-items: center;
  justify-content: space-between;
  width: 100%;
  border: none;
  background: var(--color-panel);
  color: var(--color-body);
  font-family: inherit;
  font-size: 13px;
  font-weight: 600;
  padding: 12px 18px;
  cursor: pointer;
}

.chat-toggle svg {
  width: 14px;
  height: 14px;
  transition: transform 140ms ease;
}

.chat-toggle svg.flip {
  transform: rotate(180deg);
}

.chat-log {
  display: none;
  flex: 1;
  flex-direction: column;
  gap: 8px;
  padding: 14px 16px;
  overflow-y: auto;
  max-height: 300px;
}

.chat-col--open .chat-log {
  display: flex;
}

.chat-empty {
  margin: 6px 0;
  text-align: center;
  font-size: 12px;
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
  display: none;
  gap: 8px;
  padding: 10px 12px 14px;
}

.chat-col--open .chat-form {
  display: flex;
}

.chat-input {
  flex: 1;
  min-width: 0;
  border: 1px solid var(--color-border);
  border-radius: 999px;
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

.btn {
  border-radius: 999px;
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

.chat-send {
  padding: 10px 16px;
}

/* Zero-balance hand-off card */
.degrade-card {
  position: fixed;
  left: 50%;
  bottom: 26px;
  transform: translateX(-50%);
  z-index: 80;
  width: min(420px, calc(100vw - 32px));
  border: 1px solid var(--color-border);
  border-radius: 20px;
  background: var(--color-card);
  box-shadow: 0 24px 60px rgba(27, 67, 50, 0.28);
  padding: 20px 20px 18px;
  text-align: center;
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

/* Toolbox drawer */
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
  border-radius: 999px;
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

/* Desktop: stage left, conversation right. */
@media (min-width: 900px) {
  .call-layout {
    grid-template-columns: minmax(0, 1.7fr) minmax(300px, 1fr);
    align-items: start;
  }

  .stage-screen {
    aspect-ratio: 16 / 10;
  }

  .chat-col--open .chat-log,
  .chat-log {
    display: flex;
    max-height: none;
    min-height: 320px;
  }

  .chat-form {
    display: flex;
  }

  .chat-toggle {
    cursor: default;
    pointer-events: none;
  }
}

/* Phones: big stage on top, chat opens over it. */
@media (max-width: 899px) {
  .stage-screen {
    aspect-ratio: auto;
    height: 46vh;
    min-height: 300px;
  }

  .ctl {
    flex: 1 1 30%;
    justify-content: center;
    padding: 12px 8px;
    font-size: 12px;
  }

  .ctl--end {
    flex-basis: 100%;
    order: 9;
    min-height: 50px;
  }

  .chat-col--open .chat-log {
    max-height: 38vh;
  }
}

@media (prefers-reduced-motion: reduce) {
  .veil-ring,
  .status-dot {
    animation: none;
  }
}
</style>
