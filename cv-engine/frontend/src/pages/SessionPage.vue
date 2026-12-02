<script setup lang="ts">
import { ref, watch, watchEffect, unref, onUnmounted, computed, onMounted } from 'vue'
import { useRouter, useRoute } from 'vue-router'
import { useI18n } from 'vue-i18n'
import VideoPlayer from '../components/VideoPlayer.vue'
import BaiduXilingPlayer from '../components/BaiduXilingPlayer.vue'
import AnamAvatarPlayer from '../components/AnamAvatarPlayer.vue'
import ChatPanel from '../components/ChatPanel.vue'
import { useWebRTC } from '../composables/useWebRTC'
import { useDirectWebRTC } from '../composables/useDirectWebRTC'
import { useChat, type BaiduXilingAudioEvent } from '../composables/useChat'
import { useVisualInput, type VisualInputConfig } from '../composables/useVisualInput'
import { createAnamSessionToken, deleteSession } from '../services/api'
import { getParentToken } from '../services/parentAuth'
import {
  finishL3Call,
  markFirstUtterance,
  pauseL3Timer,
  resumeL3Timer,
  tickL3Session,
} from '../services/sessionHooks'
import {
  clearSessionLaunchState,
  loadSessionLaunchState,
  saveSessionLaunchState,
  sessionLaunchStateFromQuery,
} from '../utils/sessionLaunchState'
import { loadPrepTopic, savePrepTopic } from '../constants/parentPromptPresets'

const router = useRouter()
const route = useRoute()
const { t, locale } = useI18n()
let sessionDisposed = false
const sessionId = computed(() => route.params.id as string)

const videoPlayerRef = ref<InstanceType<typeof VideoPlayer> | null>(null)
const baiduPlayerRef = ref<InstanceType<typeof BaiduXilingPlayer> | null>(null)
const anamPlayerRef = ref<InstanceType<typeof AnamAvatarPlayer> | null>(null)
const pendingBaiduAudioEvents: BaiduXilingAudioEvent[] = []
const pendingAnamAudioEvents: BaiduXilingAudioEvent[] = []
const sessionVideoShellRef = ref<HTMLElement | null>(null)
const avatarFallbackBadgeRef = ref<HTMLElement | null>(null)
const avatarFallbackPopoverRef = ref<HTMLElement | null>(null)
const visualPreviewShellRef = ref<HTMLElement | null>(null)
const visualPreviewRef = ref<HTMLVideoElement | null>(null)
const visualPreviewPosition = ref<{ x: number; y: number } | null>(null)
const isVisualPreviewDragging = ref(false)
const elapsed = ref(0)
const clockMs = ref(Date.now())
let timer: ReturnType<typeof setInterval> | null = null
const showDiag = ref(false)
const isChatCollapsed = ref(false)
const isChatResizing = ref(false)
const chatSidebarRef = ref<HTMLElement | null>(null)
const chatSidebarWidth = ref<number | null>(null)

const CHAT_SIDEBAR_MIN_WIDTH = 320
const CHAT_SIDEBAR_DESKTOP_BASE_WIDTH = 360
const CHAT_SIDEBAR_DESKTOP_MAX_WIDTH = 560
const CHAT_SIDEBAR_DESKTOP_RATIO = 0.4
const CHAT_SIDEBAR_MOBILE_MAX_WIDTH = 420
const CHAT_SIDEBAR_MOBILE_RATIO = 0.82
const CHAT_SIDEBAR_COLLAPSE_RESISTANCE = 96

// Wave 8-B: topic picked on /parent/call-prep (sessionStorage) - greet the
// parent with a gentle one-line reminder they can dismiss.
const prepTopic = ref('')
const showPrepTopic = ref(false)

function dismissPrepTopic() {
  showPrepTopic.value = false
  savePrepTopic(null)
}

const queryLaunchState = sessionLaunchStateFromQuery(sessionId.value, route.query as Record<string, unknown>)
if (queryLaunchState) {
  saveSessionLaunchState(queryLaunchState)
}
const launchState = ref(loadSessionLaunchState(sessionId.value) || queryLaunchState)
const streamingMode = launchState.value?.streaming_mode || 'direct'
const baiduXilingConfig = computed(() => launchState.value?.baidu_xiling)
const isBaiduXilingSession = computed(() => !!baiduXilingConfig.value)
const anamConfig = computed(() => launchState.value?.anam)
const isAnamSession = computed(() => !!anamConfig.value)
const isExternalAvatarSession = computed(() => isBaiduXilingSession.value || isAnamSession.value)
const audioInputConfig = computed(() => launchState.value?.audio_input)
const hasAudioInputCapability = computed(() => audioInputConfig.value?.enabled ?? true)
const usesMediaPeerOutput = computed(() => !isExternalAvatarSession.value)
const shouldUseMediaPeer = computed(() => usesMediaPeerOutput.value || hasAudioInputCapability.value)

function truthyDebugFlag(value: unknown): boolean {
  const raw = Array.isArray(value) ? value[0] : value
  return raw === true || raw === '1' || raw === 'true' || raw === 'yes'
}

function readAVCalibrationEnabled(): boolean {
  if (truthyDebugFlag(route.query.avCalibration) || truthyDebugFlag(route.query.av_calibration)) {
    return true
  }
  try {
    return window.localStorage.getItem('cyberverse.avCalibration') === '1'
  } catch {
    return false
  }
}

const avCalibrationEnabled = readAVCalibrationEnabled()

function parseVisualInputConfig(): Partial<VisualInputConfig> | undefined {
  return launchState.value?.visual_input
}

const visualInputConfig = computed(() => parseVisualInputConfig())
const hasVisualInputCapability = computed(() => !!visualInputConfig.value)
const idleStrategy = computed(() => launchState.value?.idle_strategy || 'cached_video')

// Both composables are called unconditionally (Vue requirement),
// but only the active one is wired up.
const lk = useWebRTC()
const dp = useDirectWebRTC()
const isDirectMode = streamingMode === 'direct'

const videoElement = isDirectMode ? dp.videoElement : lk.videoElement
const connectionState = isDirectMode ? dp.connectionState : lk.connectionState
const debugState = isDirectMode ? dp.debugState : lk.debugState
const isMuted = isDirectMode ? dp.isMuted : lk.isMuted
const isOutputMuted = isDirectMode ? dp.isOutputMuted : lk.isOutputMuted
const micBarLevels = isDirectMode ? dp.micBarLevels : lk.micBarLevels
const toggleMute = isDirectMode ? dp.toggleMute : lk.toggleMute
const toggleOutputMute = isDirectMode ? dp.toggleOutputMute : lk.toggleOutputMute
const webrtcDisconnect = isDirectMode ? dp.disconnect : lk.disconnect
const setAVSyncLoggingEnabled = isDirectMode ? dp.setAVSyncLoggingEnabled : lk.setAVSyncLoggingEnabled

type BaiduXilingConnectionState = {
  rtcReady: boolean
  wsReady: boolean
  wsReadyState?: number
}

const baiduOutputMuted = ref(false)
const baiduXilingConnectionState = ref<BaiduXilingConnectionState>({ rtcReady: false, wsReady: false })
const baiduAvatarError = ref('')
const anamSessionToken = ref('')
const anamAvatarReady = ref(false)
const anamAvatarError = ref('')
const showAvatarFallbackDetails = ref(false)
const outputMutedVisual = computed(() => isExternalAvatarSession.value ? baiduOutputMuted.value : isOutputMuted.value)
const outputButtonTitle = computed(() =>
  outputMutedVisual.value ? t('session.outputUnmute') : t('session.outputMute')
)
const baiduAvatarReady = computed(() =>
  isBaiduXilingSession.value
  && baiduXilingConnectionState.value.rtcReady
  && baiduXilingConnectionState.value.wsReady
  && !baiduAvatarError.value
)
const baiduVoiceFallbackActive = computed(() => isBaiduXilingSession.value && !!baiduAvatarError.value)
const externalAvatarFallbackActive = computed(() => baiduVoiceFallbackActive.value)
const baiduAvatarNotice = computed(() => {
  if (!isExternalAvatarSession.value) return ''
  if (isAnamSession.value) {
    if (anamAvatarError.value) return anamAvatarError.value
    if (!anamAvatarReady.value) return t('session.anamConnecting')
    return ''
  }
  if (baiduAvatarError.value) return baiduAvatarError.value
  if (!baiduAvatarReady.value) return t('session.baiduConnecting')
  return ''
})
const mediaConnected = computed(() => {
  if (isBaiduXilingSession.value) {
    const voiceReady = !shouldUseMediaPeer.value || connectionState.value === 'connected'
    return chatConnected.value && voiceReady && (baiduAvatarReady.value || baiduVoiceFallbackActive.value)
  }
  if (isAnamSession.value) {
    const voiceReady = !shouldUseMediaPeer.value || connectionState.value === 'connected'
    return chatConnected.value && voiceReady && anamAvatarReady.value
  }
  if (!shouldUseMediaPeer.value) return chatConnected.value
  return connectionState.value === 'connected'
})

watchEffect(() => {
  if (isExternalAvatarSession.value) {
    videoElement.value = null
    return
  }
  const inst = videoPlayerRef.value
  const inner = inst?.videoRef
  videoElement.value = inner ? unref(inner) : null
})

const characterId = computed(() => launchState.value?.character_id || '')

const {
  messages,
  currentTranscript,
  currentLLMResponse,
  avatarStatus,
  idleVideoUrl,
  idleVideoUrls,
  historyLoading,
  historyHasMore,
  sendText,
  connect: chatConnect,
  disconnect: chatDisconnect,
  loadHistory,
  registerSignalingHandler,
  registerBaiduXilingAudioHandler,
  sendSignaling,
  sendWSMessage,
  isConnected: chatConnected,
} = useChat(() => sessionId.value, undefined, onParentSpeech)

registerBaiduXilingAudioHandler((event) => {
  if (isAnamSession.value) {
    const anamPlayer = anamPlayerRef.value
    if (!anamPlayer) {
      pendingAnamAudioEvents.push(event)
      return
    }
    anamPlayer.sendAudioEvent(event)
    return
  }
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
})

watch(anamPlayerRef, (player) => {
  if (!player || pendingAnamAudioEvents.length === 0) return
  const events = pendingAnamAudioEvents.splice(0)
  for (const event of events) {
    player.sendAudioEvent(event)
  }
})

function handleAnamStateChanged(state: { ready: boolean }) {
  anamAvatarReady.value = state.ready
  if (state.ready) anamAvatarError.value = ''
}

function handleAnamError(payload: { message: string }) {
  anamAvatarError.value = t('session.anamErrorWithDetail', { detail: payload.message })
  anamAvatarReady.value = false
}

watch(baiduPlayerRef, (player) => {
  if (!player || baiduAvatarError.value || pendingBaiduAudioEvents.length === 0) return
  const events = pendingBaiduAudioEvents.splice(0)
  for (const event of events) {
    player.sendAudioEvent(event)
  }
})

// --- Wave 3 minute-ledger mirrors (Spec 05 Step 3) -------------------------
// The engine settles the real billable seconds through its internal hooks; the
// parent-facing mirrors below only drive the UX contract: first-utterance
// clock start, the 2-minute spoken reminder, the zero-balance degrade choice,
// the toolbox pause/resume and the hangup finish backstop (billable 0).
// Everything is best-effort: a ledger hiccup never interrupts the call.
const ledgerMirrorEnabled = computed(() =>
  !!getParentToken() && (launchState.value?.return_path || '').startsWith('/parent'),
)
// Inline bilingual copy: i18n message files are owned by the platform track.
const zh = computed(() => locale.value.startsWith('zh'))
const ledgerFirstUtteranceAtMs = ref(0) // 0 = the parent has not spoken yet
const ledgerPausedAccumMs = ref(0)
const ledgerPausedAtMs = ref(0) // 0 = clock running
const ledgerPaused = ref(false)
const ledgerReminder = ref('')
const ledgerDegrade = ref(false)
let ledgerTickTimer: ReturnType<typeof setInterval> | null = null
let ledgerReminderTimer: ReturnType<typeof setTimeout> | null = null

const ledgerClockStarted = computed(() => ledgerMirrorEnabled.value && ledgerFirstUtteranceAtMs.value > 0)

function onParentSpeech() {
  // Hook ② mirror: the parent's first valid ASR transcript starts the clock.
  if (!ledgerMirrorEnabled.value || ledgerFirstUtteranceAtMs.value > 0) return
  ledgerFirstUtteranceAtMs.value = Date.now()
  void markFirstUtterance(sessionId.value).catch(() => {})
  ledgerTickTimer = setInterval(() => {
    void tickLedgerClock()
  }, 10000)
}

function ledgerElapsedSeconds(): number {
  if (!ledgerFirstUtteranceAtMs.value) return 0
  const now = Date.now()
  const pausedMs = ledgerPausedAccumMs.value + (ledgerPausedAtMs.value ? now - ledgerPausedAtMs.value : 0)
  return Math.max(0, Math.floor((now - ledgerFirstUtteranceAtMs.value - pausedMs) / 1000))
}

async function tickLedgerClock() {
  if (!ledgerMirrorEnabled.value || ledgerDegrade.value || ledgerFirstUtteranceAtMs.value === 0) return
  try {
    const result = await tickL3Session(sessionId.value, ledgerElapsedSeconds())
    if (result.two_minute_reminder) {
      ledgerReminder.value = result.two_minute_reminder
      if (ledgerReminderTimer) clearTimeout(ledgerReminderTimer)
      ledgerReminderTimer = setTimeout(() => {
        ledgerReminder.value = ''
      }, 12000)
    }
    if (result.degrade_to_audio) {
      ledgerDegrade.value = true
      ledgerReminder.value = ''
    }
  } catch {
    // Reminder/degrade evaluation is advisory only.
  }
}

async function toggleLedgerPause() {
  if (!ledgerClockStarted.value || ledgerDegrade.value) return
  if (!ledgerPaused.value) {
    ledgerPaused.value = true
    ledgerPausedAtMs.value = Date.now()
    await pauseL3Timer(sessionId.value).catch(() => {})
    return
  }
  ledgerPaused.value = false
  if (ledgerPausedAtMs.value) {
    ledgerPausedAccumMs.value += Date.now() - ledgerPausedAtMs.value
    ledgerPausedAtMs.value = 0
  }
  await resumeL3Timer(sessionId.value).catch(() => {})
}

function stopLedgerWatchers() {
  if (ledgerTickTimer) {
    clearInterval(ledgerTickTimer)
    ledgerTickTimer = null
  }
  if (ledgerReminderTimer) {
    clearTimeout(ledgerReminderTimer)
    ledgerReminderTimer = null
  }
}

const visualInput = useVisualInput(
  (msg) => sendWSMessage(msg),
  () => visualInputConfig.value,
)
const startupGreetingReadySent = ref(false)
const canUseVisualInput = computed(() =>
  hasVisualInputCapability.value && chatConnected.value && (visualInputConfig.value?.enabled ?? false)
)
const visualPreviewStyle = computed(() => {
  const pos = visualPreviewPosition.value
  if (!pos) return undefined
  return {
    left: `${pos.x}px`,
    top: `${pos.y}px`,
    right: 'auto',
    bottom: 'auto',
  }
})

const VISUAL_PREVIEW_MARGIN = 12
const BAIDU_ACTIVE_SESSION_PREFIX = 'cyberverse.baidu_xiling.active.'
// Xiling H5 loads its SDK, model and RTC stream inside the iframe; the full
// handshake can take well over 15s on a cold start. 45s avoids spurious
// voice-agent fallbacks.
const BAIDU_AVATAR_READY_TIMEOUT_MS = 45000
const BAIDU_FALLBACK_AUDIO_SAMPLE_RATE = 16000

type VisualPreviewDragState = {
  pointerId: number
  offsetX: number
  offsetY: number
  previewEl: HTMLElement
}

let visualPreviewDragState: VisualPreviewDragState | null = null

type ChatSidebarResizeState = {
  pointerId: number
  rightEdge: number
  minWidth: number
  maxWidth: number
  minReachedClientX: number | null
  handleEl: HTMLElement
}

let chatSidebarResizeState: ChatSidebarResizeState | null = null
let baiduAvatarReadyTimer: ReturnType<typeof window.setTimeout> | null = null
const baiduVoiceFallbackEvents: BaiduXilingAudioEvent[] = []
let baiduVoiceAudioContext: AudioContext | null = null
let baiduVoiceGainNode: GainNode | null = null
let baiduVoiceNextPlayAt = 0
let baiduVoiceSources: AudioBufferSourceNode[] = []

const chatSidebarStyle = computed<Record<string, string> | undefined>(() => {
  if (chatSidebarWidth.value === null) return undefined
  return {
    '--chat-sidebar-width': `${chatSidebarWidth.value}px`,
  }
})

watch([chatConnected, connectionState], ([chatReady, mediaState]) => {
  if (!shouldUseMediaPeer.value || isExternalAvatarSession.value) return
  if (startupGreetingReadySent.value) return
  if (idleStrategy.value !== 'silent_inference') return
  if (!chatReady || mediaState !== 'connected') return
  if (sendWSMessage({ type: 'client_media_ready' })) {
    startupGreetingReadySent.value = true
  }
})

watch(baiduAvatarReady, (ready) => {
  if (ready) {
    clearBaiduAvatarReadyTimer()
  }
})

function baiduActiveSessionKey(): string {
  return `${BAIDU_ACTIVE_SESSION_PREFIX}${characterId.value}`
}

function clearBaiduAvatarReadyTimer() {
  if (!baiduAvatarReadyTimer) return
  window.clearTimeout(baiduAvatarReadyTimer)
  baiduAvatarReadyTimer = null
}

function markBaiduAvatarError(message: string) {
  baiduAvatarError.value = message
  pendingBaiduAudioEvents.splice(0)
  clearBaiduAvatarReadyTimer()
  void flushBaiduVoiceFallbackAudio()
}

function clearBaiduVoiceFallbackBuffer() {
  baiduVoiceFallbackEvents.splice(0)
}

function bufferBaiduVoiceFallbackEvent(event: BaiduXilingAudioEvent) {
  if (event.first) {
    clearBaiduVoiceFallbackBuffer()
  }
  if (event.audio) {
    baiduVoiceFallbackEvents.push(event)
  }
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

function ensureBaiduVoiceAudioContext(): AudioContext | null {
  if (baiduVoiceAudioContext && baiduVoiceAudioContext.state !== 'closed') {
    applyBaiduVoiceOutputMuted()
    return baiduVoiceAudioContext
  }
  const AudioContextCtor = window.AudioContext || (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext
  if (!AudioContextCtor) return null
  const ctx = new AudioContextCtor()
  baiduVoiceAudioContext = ctx
  baiduVoiceGainNode = ctx.createGain()
  baiduVoiceGainNode.connect(ctx.destination)
  applyBaiduVoiceOutputMuted()
  return ctx
}

function applyBaiduVoiceOutputMuted() {
  if (!baiduVoiceGainNode) return
  baiduVoiceGainNode.gain.value = baiduOutputMuted.value ? 0 : 1
}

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

async function playBaiduVoiceFallbackEvent(event: BaiduXilingAudioEvent) {
  if (event.first) {
    resetBaiduVoiceFallbackPlayback(false)
  }
  if (!event.audio) return
  const ctx = ensureBaiduVoiceAudioContext()
  const output = baiduVoiceGainNode
  if (!ctx || !output) return
  if (ctx.state === 'suspended') {
    await ctx.resume().catch(() => {})
  }
  const pcm = decodeBase64PCM16(event.audio)
  if (pcm.length === 0) return
  const sampleRate = baiduXilingConfig.value?.audio_sample_rate || BAIDU_FALLBACK_AUDIO_SAMPLE_RATE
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

function armBaiduAvatarReadyTimer() {
  clearBaiduAvatarReadyTimer()
  if (!isBaiduXilingSession.value) return
  baiduAvatarReadyTimer = window.setTimeout(() => {
    if (!baiduAvatarReady.value) {
      markBaiduAvatarError(t('session.baiduConnectionTimeout'))
    }
  }, BAIDU_AVATAR_READY_TIMEOUT_MS)
}

function readBaiduErrorDetail(body: unknown): string {
  if (!body) return ''
  if (typeof body === 'string') return body.trim()
  if (typeof body !== 'object') return ''
  const record = body as Record<string, unknown>
  for (const key of ['message', 'msg', 'error', 'reason']) {
    const value = record[key]
    if (typeof value === 'string' && value.trim()) return value.trim()
  }
  return ''
}

function withBaiduErrorDetail(message: string, detail: string): string {
  if (!detail) return message
  return t('session.baiduErrorWithDetail', { message, detail })
}

function handleBaiduStateChanged(state: BaiduXilingConnectionState) {
  baiduXilingConnectionState.value = state
  if (state.rtcReady && state.wsReady) {
    baiduAvatarError.value = ''
    clearBaiduVoiceFallbackBuffer()
    resetBaiduVoiceFallbackPlayback(true)
    clearBaiduAvatarReadyTimer()
    return
  }
  if (state.wsReadyState === WebSocket.CLOSED) {
    markBaiduAvatarError(t('session.baiduConnectionClosed'))
  }
}

function handleBaiduRenderError(payload: { code?: number; body?: unknown }) {
  const detail = readBaiduErrorDetail(payload.body) || (payload.code ? `code=${payload.code}` : '')
  markBaiduAvatarError(withBaiduErrorDetail(t('session.baiduRenderError'), detail))
}

function markBaiduSessionActive() {
  if (!isBaiduXilingSession.value || !characterId.value || !sessionId.value) return
  try {
    localStorage.setItem(baiduActiveSessionKey(), sessionId.value)
  } catch {}
}

function clearBaiduSessionActive() {
  if (!isBaiduXilingSession.value || !characterId.value || !sessionId.value) return
  try {
    const key = baiduActiveSessionKey()
    if (localStorage.getItem(key) === sessionId.value) {
      localStorage.removeItem(key)
    }
  } catch {}
}

function handleBaiduActiveSessionChange(event: StorageEvent) {
  if (!isBaiduXilingSession.value || !characterId.value || !sessionId.value) return
  if (event.key !== baiduActiveSessionKey()) return
  if (!event.newValue || event.newValue === sessionId.value) return
  void handleDisconnect()
}

function clampValue(value: number, min: number, max: number): number {
  if (max < min) return min
  return Math.min(Math.max(value, min), max)
}

function getChatSidebarMaxWidth(): number {
  const viewportWidth = window.innerWidth
  if (window.matchMedia('(max-width: 900px)').matches) {
    return Math.min(viewportWidth * CHAT_SIDEBAR_MOBILE_RATIO, CHAT_SIDEBAR_MOBILE_MAX_WIDTH)
  }
  return clampValue(
    viewportWidth * CHAT_SIDEBAR_DESKTOP_RATIO,
    CHAT_SIDEBAR_DESKTOP_BASE_WIDTH,
    CHAT_SIDEBAR_DESKTOP_MAX_WIDTH,
  )
}

function getChatSidebarMinWidth(maxWidth: number): number {
  return Math.min(CHAT_SIDEBAR_MIN_WIDTH, maxWidth)
}

function stopChatSidebarResize(event?: PointerEvent) {
  if (event && chatSidebarResizeState?.pointerId !== event.pointerId) return

  if (chatSidebarResizeState) {
    try {
      chatSidebarResizeState.handleEl.releasePointerCapture(chatSidebarResizeState.pointerId)
    } catch {}
  }

  chatSidebarResizeState = null
  isChatResizing.value = false
  window.removeEventListener('pointermove', handleChatSidebarPointerMove)
  window.removeEventListener('pointerup', stopChatSidebarResize)
  window.removeEventListener('pointercancel', stopChatSidebarResize)
}

function handleChatSidebarPointerMove(event: PointerEvent) {
  const resize = chatSidebarResizeState
  if (!resize || event.pointerId !== resize.pointerId) return

  const rawWidth = resize.rightEdge - event.clientX
  if (rawWidth <= resize.minWidth) {
    if (resize.minReachedClientX === null) {
      resize.minReachedClientX = event.clientX
    }

    chatSidebarWidth.value = resize.minWidth
    if (event.clientX - resize.minReachedClientX >= CHAT_SIDEBAR_COLLAPSE_RESISTANCE) {
      isChatCollapsed.value = true
      event.preventDefault()
      stopChatSidebarResize(event)
      return
    }

    event.preventDefault()
    return
  }

  resize.minReachedClientX = null
  chatSidebarWidth.value = clampValue(rawWidth, resize.minWidth, resize.maxWidth)
  event.preventDefault()
}

function handleChatSidebarPointerDown(event: PointerEvent) {
  if (event.button !== 0 || isChatCollapsed.value) return

  const sidebar = chatSidebarRef.value
  const handleEl = event.currentTarget as HTMLElement | null
  if (!sidebar || !handleEl) return

  const rect = sidebar.getBoundingClientRect()
  const maxWidth = getChatSidebarMaxWidth()
  const minWidth = getChatSidebarMinWidth(maxWidth)
  const currentWidth = clampValue(rect.width || maxWidth, minWidth, maxWidth)

  chatSidebarWidth.value = currentWidth
  chatSidebarResizeState = {
    pointerId: event.pointerId,
    rightEdge: rect.right,
    minWidth,
    maxWidth,
    minReachedClientX: currentWidth <= minWidth + 1 ? event.clientX : null,
    handleEl,
  }
  isChatResizing.value = true

  handleEl.setPointerCapture(event.pointerId)
  window.addEventListener('pointermove', handleChatSidebarPointerMove)
  window.addEventListener('pointerup', stopChatSidebarResize)
  window.addEventListener('pointercancel', stopChatSidebarResize)
  event.preventDefault()
}

function keepChatSidebarWidthInBounds() {
  if (chatSidebarWidth.value === null) return
  const maxWidth = getChatSidebarMaxWidth()
  const minWidth = getChatSidebarMinWidth(maxWidth)
  chatSidebarWidth.value = clampValue(chatSidebarWidth.value, minWidth, maxWidth)
}

function clampVisualPreviewPosition(x: number, y: number, previewEl: HTMLElement): { x: number; y: number } {
  const shell = sessionVideoShellRef.value
  if (!shell) return { x, y }

  const shellRect = shell.getBoundingClientRect()
  const previewRect = previewEl.getBoundingClientRect()
  const maxX = shellRect.width - previewRect.width - VISUAL_PREVIEW_MARGIN
  const maxY = shellRect.height - previewRect.height - VISUAL_PREVIEW_MARGIN

  return {
    x: clampValue(x, VISUAL_PREVIEW_MARGIN, maxX),
    y: clampValue(y, VISUAL_PREVIEW_MARGIN, maxY),
  }
}

function updateVisualPreviewPosition(clientX: number, clientY: number) {
  const drag = visualPreviewDragState
  const shell = sessionVideoShellRef.value
  if (!drag || !shell) return

  const shellRect = shell.getBoundingClientRect()
  visualPreviewPosition.value = clampVisualPreviewPosition(
    clientX - shellRect.left - drag.offsetX,
    clientY - shellRect.top - drag.offsetY,
    drag.previewEl,
  )
}

function handleVisualPreviewPointerMove(event: PointerEvent) {
  if (!visualPreviewDragState || event.pointerId !== visualPreviewDragState.pointerId) return
  updateVisualPreviewPosition(event.clientX, event.clientY)
  event.preventDefault()
}

function stopVisualPreviewDragging(event?: PointerEvent) {
  if (event && visualPreviewDragState?.pointerId !== event.pointerId) return

  if (visualPreviewDragState) {
    try {
      visualPreviewDragState.previewEl.releasePointerCapture(visualPreviewDragState.pointerId)
    } catch {}
  }

  visualPreviewDragState = null
  isVisualPreviewDragging.value = false
  window.removeEventListener('pointermove', handleVisualPreviewPointerMove)
  window.removeEventListener('pointerup', stopVisualPreviewDragging)
  window.removeEventListener('pointercancel', stopVisualPreviewDragging)
}

function handleVisualPreviewPointerDown(event: PointerEvent) {
  if (event.button !== 0) return

  const shell = sessionVideoShellRef.value
  const previewEl = event.currentTarget as HTMLElement | null
  if (!shell || !previewEl) return

  const shellRect = shell.getBoundingClientRect()
  const previewRect = previewEl.getBoundingClientRect()
  visualPreviewDragState = {
    pointerId: event.pointerId,
    offsetX: event.clientX - previewRect.left,
    offsetY: event.clientY - previewRect.top,
    previewEl,
  }
  visualPreviewPosition.value = clampVisualPreviewPosition(
    previewRect.left - shellRect.left,
    previewRect.top - shellRect.top,
    previewEl,
  )
  isVisualPreviewDragging.value = true

  previewEl.setPointerCapture(event.pointerId)
  window.addEventListener('pointermove', handleVisualPreviewPointerMove)
  window.addEventListener('pointerup', stopVisualPreviewDragging)
  window.addEventListener('pointercancel', stopVisualPreviewDragging)
  event.preventDefault()
}

function keepVisualPreviewInBounds() {
  const pos = visualPreviewPosition.value
  const previewEl = visualPreviewShellRef.value
  if (!pos || !previewEl) return

  visualPreviewPosition.value = clampVisualPreviewPosition(pos.x, pos.y, previewEl)
}

watchEffect(() => {
  const el = visualPreviewRef.value
  if (!el) return
  const stream = visualInput.previewStream.value
  if (el.srcObject !== stream) {
    el.srcObject = stream
  }
  if (stream) {
    void el.play().catch(() => {})
  }
})

// Initialize idle video URLs from route query (if already cached at session creation)
const launchIdleUrls = launchState.value?.idle_video_urls
const launchIdleUrl = launchState.value?.idle_video_url || ''
const idleImageUrl = ref(launchState.value?.idle_image_url || '')
const voiceAgentVisualImage = computed(() => idleImageUrl.value.trim())
if (idleStrategy.value === 'cached_video' && launchIdleUrls && launchIdleUrls.length > 0) {
  idleVideoUrls.value = launchIdleUrls
} else if (idleStrategy.value === 'cached_video' && launchIdleUrl) {
  idleVideoUrls.value = [launchIdleUrl]
}

// Standby MP4 failed to decode (404/HTML, corrupt file, etc.) — do not keep black layer over WebRTC.
const standbyDecodeFailed = ref(false)
watch(idleVideoUrls, () => {
  standbyDecodeFailed.value = false
}, { deep: true })

function onStandbyMp4Failed() {
  standbyDecodeFailed.value = true
}

// Switch to webrtc only when fresh frames are actually arriving.
// The backend now delays avatar_status=speaking until the first video frame is
// about to be published, so we no longer need the "frozen last frame" fallback
// that previously showed a stale frame for seconds.
let _prevDisplayMode = ''
const displayMode = computed<'webrtc' | 'standby' | 'placeholder'>(() => {
  const lastFrameAt = debugState.value.lastVideoFrameAtMs
  const hasFreshRealtimeFrame = !!lastFrameAt && clockMs.value - lastFrameAt < 3000
  const hasRealtimeSize = !!videoElement.value?.videoWidth || !!debugState.value.network?.frameWidth
  const hasStandbyVisual = !standbyDecodeFailed.value && (!!idleVideoUrl.value || !!idleImageUrl.value)

  if (idleStrategy.value === 'silent_inference') {
    const result = connectionState.value === 'connected' && (hasFreshRealtimeFrame || hasRealtimeSize)
      ? 'webrtc'
      : 'placeholder'
    if (result !== _prevDisplayMode) {
      const reason = result === 'webrtc' ? 'silent inference realtime stream' : 'silent inference waiting for media'
      console.log(`[switch] ${_prevDisplayMode || 'init'} → ${result} | reason: ${reason}`)
      _prevDisplayMode = result
    }
    return result
  }

  let result: 'webrtc' | 'standby' | 'placeholder'
  let reason = ''
  if (hasStandbyVisual && avatarStatus.value !== 'speaking') {
    result = 'standby'
    reason = `avatarStatus=${avatarStatus.value}`
  } else if (hasFreshRealtimeFrame) {
    result = 'webrtc'
    reason = `fresh frame (${lastFrameAt ? (Date.now() - lastFrameAt) + 'ms ago' : ''})`
  } else if (hasStandbyVisual) {
    result = 'standby'
    reason = `fallback (speaking but no fresh frame yet)`
  } else if (standbyDecodeFailed.value && connectionState.value === 'connected') {
    result = 'webrtc'
    reason = 'standby MP4 decode failed, WebRTC layer'
  } else {
    result = 'placeholder'
    reason = 'no idle video'
  }
  if (result !== _prevDisplayMode) {
    console.log(`[switch] ${_prevDisplayMode || 'init'} → ${result} | reason: ${reason}`)
    _prevDisplayMode = result
  }
  return result
})
const isLocalVoiceAgentVisualActive = computed(() =>
  !isExternalAvatarSession.value
  && (launchState.value?.avatar_enabled === false || displayMode.value === 'placeholder')
)
const shouldShowVoiceAgentVisual = computed(() =>
  !!voiceAgentVisualImage.value && (isLocalVoiceAgentVisualActive.value || externalAvatarFallbackActive.value)
)
const shouldShowAvatarFallbackBadge = computed(() => externalAvatarFallbackActive.value && shouldShowVoiceAgentVisual.value)

watch(shouldShowAvatarFallbackBadge, (visible) => {
  if (!visible) {
    showAvatarFallbackDetails.value = false
  }
})

watchEffect(() => {
  setAVSyncLoggingEnabled(avatarStatus.value === 'speaking' && displayMode.value === 'webrtc')
})

watch(displayMode, (mode, previousMode) => {
  if (!isDirectMode || previousMode !== 'webrtc' || mode !== 'standby') return
  dp.requestMediaResetIfNeeded('standby')
})

function handleAvatarFallbackGlobalPointerDown(event: PointerEvent) {
  if (!showAvatarFallbackDetails.value) return
  const target = event.target
  if (!(target instanceof Node)) {
    showAvatarFallbackDetails.value = false
    return
  }
  if (avatarFallbackBadgeRef.value?.contains(target) || avatarFallbackPopoverRef.value?.contains(target)) {
    return
  }
  showAvatarFallbackDetails.value = false
}

// Auto-connect on mount using session params from query
onMounted(async () => {
  // Parent-flow L3 calls are a paid surface: no minna-core JWT -> /login.
  // Vendor smoke funnels (/minna/baidu, return_path outside /parent) are
  // untouched and keep working without a parent token.
  if (!getParentToken() && (launchState.value?.return_path || '').startsWith('/parent')) {
    router.replace({ path: '/login', query: { redirect: route.fullPath } })
    return
  }
  prepTopic.value = loadPrepTopic()
  showPrepTopic.value = prepTopic.value.length > 0
  if (queryLaunchState && Object.keys(route.query).length > 0) {
    void router.replace({ path: route.path })
  }

  if (isBaiduXilingSession.value) {
    window.addEventListener('storage', handleBaiduActiveSessionChange)
    markBaiduSessionActive()
    armBaiduAvatarReadyTimer()
  }

  if (isAnamSession.value && sessionId.value) {
    try {
      const tokenResp = await createAnamSessionToken(sessionId.value)
      anamSessionToken.value = tokenResp.session_token
    } catch (error) {
      const detail = error instanceof Error ? error.message : String(error)
      anamAvatarError.value = t('session.anamErrorWithDetail', { detail })
    }
  }

  window.addEventListener('resize', keepVisualPreviewInBounds)
  window.addEventListener('resize', keepChatSidebarWidthInBounds)
  window.addEventListener('pointerdown', handleAvatarFallbackGlobalPointerDown)

  if (sessionDisposed) return
  const startedAt = Date.now()

  await chatConnect()

  // Load conversation history for this character
  if (characterId.value) {
    loadHistory(characterId.value)
  }

  if (!shouldUseMediaPeer.value) {
    // Sessions without media peer use chat WS only.
  } else if (isDirectMode) {
    // Direct P2P WebRTC: register signaling handler then connect
    registerSignalingHandler((data: any) => dp.handleSignaling(data))
    await dp.connect(
      (msg: any) => sendSignaling(msg),
      {
        dedicatedAudioOutput: launchState.value?.avatar_enabled === false,
        avCalibration: avCalibrationEnabled,
      },
    )
  } else {
    // LiveKit mode
    const url = launchState.value?.livekit_url || ''
    const token = launchState.value?.livekit_token || ''
    if (url && token) {
      await lk.connect(url, token)
    }
  }

  timer = setInterval(() => {
    const now = Date.now()
    clockMs.value = now
    elapsed.value = Math.floor((now - startedAt) / 1000)
  }, 500)
})

onUnmounted(() => {
  sessionDisposed = true
  if (timer) clearInterval(timer)
  stopLedgerWatchers()
  stopVisualPreviewDragging()
  stopChatSidebarResize()
  clearBaiduSessionActive()
  clearBaiduAvatarReadyTimer()
  resetBaiduVoiceFallbackPlayback(true)
  window.removeEventListener('storage', handleBaiduActiveSessionChange)
  window.removeEventListener('resize', keepVisualPreviewInBounds)
  window.removeEventListener('resize', keepChatSidebarWidthInBounds)
  window.removeEventListener('pointerdown', handleAvatarFallbackGlobalPointerDown)
  visualInput.stop(undefined, true)
})

async function handleDisconnect() {
  await endL3Call(launchState.value?.return_path || '/characters')
}

/** Shared teardown: hangup, dual-tab takeover and the zero-balance choices. */
async function endL3Call(target: string) {
  sessionDisposed = true
  visualInput.stop(undefined, true)
  if (shouldUseMediaPeer.value) {
    webrtcDisconnect()
  }
  chatDisconnect()
  stopLedgerWatchers()
  ledgerDegrade.value = false
  const returnPath = target || '/characters'
  // Spec 12: parent-flow hangups land on the call summary where the parent
  // opts in to saving the action plan (default unticked). The mirrored talk
  // seconds drive the summary duration label; vendor smoke flows unchanged.
  const parentSummary = ledgerMirrorEnabled.value && sessionId.value
    ? {
        path: '/parent/call-summary',
        query: {
          session_id: sessionId.value,
          duration_seconds: String(ledgerElapsedSeconds()),
        },
      }
    : null
  if (sessionId.value) {
    await deleteSession(sessionId.value, false).catch(() => {})
    // Hangup backstop at 0s: engine hook ④ owns the real deduction, this
    // parent call only closes the ledger row so the slot frees even if the
    // engine callback is lost.
    if (ledgerMirrorEnabled.value) {
      await finishL3Call(sessionId.value, 0, 'user_hangup').catch(() => {})
    }
    clearSessionLaunchState(sessionId.value)
  }
  if (parentSummary) {
    router.push(parentSummary)
    return
  }
  router.push(returnPath)
}

function handleLoadMore() {
  if (characterId.value) {
    loadHistory(characterId.value)
  }
}

function toggleChatPanel() {
  isChatCollapsed.value = !isChatCollapsed.value
}

async function handleOutputButtonClick() {
  if (isAnamSession.value) {
    baiduOutputMuted.value = !baiduOutputMuted.value
    anamPlayerRef.value?.setOutputMuted(baiduOutputMuted.value)
    return
  }
  if (isBaiduXilingSession.value) {
    baiduOutputMuted.value = !baiduOutputMuted.value
    applyBaiduVoiceOutputMuted()
    if (!baiduOutputMuted.value && baiduVoiceAudioContext?.state === 'suspended') {
      await baiduVoiceAudioContext.resume().catch(() => {})
    }
    baiduPlayerRef.value?.muteAudio(baiduOutputMuted.value)
    return
  }
  await toggleOutputMute()
}

function handleMicrophoneClick() {
  toggleMute()
}

const microphoneMutedVisual = computed(() => isMuted.value)

function formatTime(s: number): string {
  const m = Math.floor(s / 60)
  const sec = s % 60
  return `${String(m).padStart(2, '0')}:${String(sec).padStart(2, '0')}`
}

function micDockBarHeight(level: number): string {
  if (isMuted.value) return '1px'
  return `${2 + Math.min(1, Math.max(0, level || 0)) * 14}px`
}
</script>

<template>
  <div class="session-page" :class="{ 'chat-collapsed': isChatCollapsed, 'chat-resizing': isChatResizing }">
    <!-- Left: Video area (60%) -->
    <div ref="sessionVideoShellRef" class="session-video-shell">
      <BaiduXilingPlayer
        v-if="isBaiduXilingSession && baiduXilingConfig"
        ref="baiduPlayerRef"
        :config="baiduXilingConfig"
        class="w-full flex-1 min-h-0"
        @state-changed="handleBaiduStateChanged"
        @render-error="handleBaiduRenderError"
      />
      <AnamAvatarPlayer
        v-else-if="isAnamSession && anamSessionToken"
        ref="anamPlayerRef"
        :session-token="anamSessionToken"
        class="w-full flex-1 min-h-0"
        @state-changed="handleAnamStateChanged"
        @error="handleAnamError"
      />
      <VideoPlayer
        v-else
        ref="videoPlayerRef"
        :display-mode="displayMode"
        :standby-src="idleVideoUrl"
        :standby-sources="idleVideoUrls"
        :standby-image-src="idleImageUrl"
        class="w-full flex-1 min-h-0"
        @standby-failed="onStandbyMp4Failed"
      />

      <div
        v-if="shouldShowVoiceAgentVisual"
        class="voice-agent-visual"
        aria-hidden="true"
      >
        <img class="voice-agent-visual-bg" :src="voiceAgentVisualImage" alt="" />
        <div class="voice-agent-portrait">
          <img :src="voiceAgentVisualImage" alt="" />
        </div>
      </div>

      <div v-if="isDirectMode && dp.microphoneError.value" role="alert"
           class="absolute top-20 left-5 right-5 p-4 bg-red-950 text-white rounded-lg z-20">
        未获得麦克风输入。请检查系统输入设备及浏览器麦克风权限，然后点击麦克风按钮重试。
        <br />No microphone input. Check your input device and browser permission, then click the microphone to retry.
      </div>
      <!-- Back button (top-left, glass) -->
      <button @click="handleDisconnect"
              class="absolute top-5 left-5 px-3 py-2 bg-black/70 backdrop-blur-sm rounded-cv-md text-sm text-cv-text hover:bg-black/90 transition-colors cursor-pointer z-10">
        {{ t('session.back') }}
      </button>

      <!-- Wave 8-B: gentle reminder of the topic picked on /parent/call-prep -->
      <div v-if="showPrepTopic && prepTopic" role="status" class="prep-topic-notice">
        <span class="prep-topic-text">{{ t('parent.prompts.sessionTopicNotice', { topic: prepTopic }) }}</span>
        <button type="button" class="prep-topic-close" :aria-label="t('common.cancel')" @click="dismissPrepTopic">×</button>
      </div>

      <!-- FPS indicator (top-right, glass) — click to toggle diagnostics -->
      <button v-if="launchState?.avatar_enabled && !isExternalAvatarSession && connectionState === 'connected'"
              @click="showDiag = !showDiag"
              class="absolute top-5 right-5 px-2.5 py-1.5 bg-black/70 backdrop-blur-sm rounded-cv-md text-xs font-mono text-cv-text z-10 cursor-pointer hover:bg-black/90 transition-colors">
        {{ debugState.fps }} FPS
        <span v-if="debugState.jitter.stutterCount > 0" class="ml-1 text-yellow-400">
          {{ debugState.jitter.stutterCount }} stutters
        </span>
      </button>

      <button
        v-if="shouldShowAvatarFallbackBadge"
        ref="avatarFallbackBadgeRef"
        type="button"
        class="avatar-fallback-badge"
        :title="t('session.avatarFallbackDetail')"
        :aria-label="t('session.avatarFallbackTitle')"
        :aria-expanded="showAvatarFallbackDetails"
        @click="showAvatarFallbackDetails = !showAvatarFallbackDetails"
      >
        <span>Voice Agent</span>
      </button>

      <button
        v-if="isChatCollapsed"
        type="button"
        class="chat-expand-button"
        :title="t('session.expandChat')"
        :aria-label="t('session.expandChat')"
        @click="toggleChatPanel"
      >
        <svg class="w-4 h-4" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.8">
          <path d="M10 3 5 8l5 5" stroke-linecap="round" stroke-linejoin="round" />
        </svg>
      </button>

      <!-- Diagnostics panel -->
      <div v-if="!isExternalAvatarSession && showDiag && connectionState === 'connected'"
           class="absolute top-14 right-5 w-80 max-h-[70vh] overflow-y-auto bg-black/85 backdrop-blur-md rounded-lg border border-white/10 p-3 text-[11px] font-mono text-cv-text z-20 space-y-2">
        <div class="text-xs font-semibold text-cv-accent mb-1">{{ t('session.frameJitter') }}</div>
        <div class="grid grid-cols-2 gap-x-3 gap-y-0.5">
          <span class="text-cv-text-muted">{{ t('session.meanInterval') }}</span>
          <span>{{ debugState.jitter.meanIntervalMs }} ms</span>
          <span class="text-cv-text-muted">{{ t('session.stddev') }}</span>
          <span :class="debugState.jitter.stddevMs > 15 ? 'text-yellow-400' : ''">
            {{ debugState.jitter.stddevMs }} ms
          </span>
          <span class="text-cv-text-muted">{{ t('session.p95') }}</span>
          <span :class="debugState.jitter.p95IntervalMs > 80 ? 'text-red-400' : ''">
            {{ debugState.jitter.p95IntervalMs }} ms
          </span>
          <span class="text-cv-text-muted">{{ t('session.max') }}</span>
          <span :class="debugState.jitter.maxIntervalMs > 100 ? 'text-red-400' : ''">
            {{ debugState.jitter.maxIntervalMs }} ms
          </span>
          <span class="text-cv-text-muted">{{ t('session.stutters') }}</span>
          <span :class="debugState.jitter.stutterCount > 0 ? 'text-yellow-400' : ''">
            {{ debugState.jitter.stutterCount }} / {{ debugState.jitter.windowSize }} frames
          </span>
        </div>

        <div class="text-xs font-semibold text-cv-accent mt-2 mb-1">{{ t('session.playback') }}</div>
        <div class="grid grid-cols-2 gap-x-3 gap-y-0.5">
          <span class="text-cv-text-muted">FPS</span>
          <span>{{ debugState.fps }}</span>
          <span class="text-cv-text-muted">{{ t('session.decoded') }}</span>
          <span>{{ debugState.decodedFrames }}</span>
          <span class="text-cv-text-muted">{{ t('session.dropped') }}</span>
          <span :class="debugState.droppedFrames > 0 ? 'text-red-400' : ''">
            {{ debugState.droppedFrames }}
          </span>
          <span class="text-cv-text-muted">{{ t('session.readyState') }}</span>
          <span>{{ debugState.readyState }}</span>
          <span class="text-cv-text-muted">{{ t('session.displayMode') }}</span>
          <span>{{ displayMode }}</span>
        </div>

        <template v-if="debugState.network">
          <div class="text-xs font-semibold text-cv-accent mt-2 mb-1">{{ t('session.network') }}</div>
          <div class="grid grid-cols-2 gap-x-3 gap-y-0.5">
            <span class="text-cv-text-muted">RTT</span>
            <span>{{ debugState.network.roundTripTimeMs ?? '—' }} ms</span>
            <span class="text-cv-text-muted">{{ t('session.jitterRTP') }}</span>
            <span>{{ debugState.network.jitterMs ?? '—' }} ms</span>
            <span class="text-cv-text-muted">{{ t('session.packetLoss') }}</span>
            <span :class="debugState.network.lossRate > 0.01 ? 'text-red-400' : ''">
              {{ debugState.network.packetsLost }} ({{ (debugState.network.lossRate * 100).toFixed(2) }}%)
            </span>
            <span class="text-cv-text-muted">{{ t('session.nackPliFir') }}</span>
            <span>{{ debugState.network.nackCount }} / {{ debugState.network.pliCount }} / {{ debugState.network.firCount }}</span>
            <span class="text-cv-text-muted">{{ t('session.jitterBuffer') }}</span>
            <span>{{ debugState.network.jitterBufferDelayMs ?? '—' }} ms</span>
            <span class="text-cv-text-muted">{{ t('session.resolution') }}</span>
            <span>{{ debugState.network.frameWidth }}x{{ debugState.network.frameHeight }}</span>
            <span class="text-cv-text-muted">{{ t('session.codec') }}</span>
            <span>{{ debugState.network.codec || '—' }}</span>
          </div>
        </template>

        <div class="text-xs font-semibold text-cv-accent mt-2 mb-1">{{ t('session.notes') }}</div>
        <div class="text-[10px] text-cv-text-muted space-y-0.5 max-h-24 overflow-y-auto">
          <div v-for="(note, i) in debugState.notes" :key="i">{{ note }}</div>
          <div v-if="!debugState.notes.length" class="italic">{{ t('session.noEvents') }}</div>
        </div>
      </div>

      <div
        v-if="baiduAvatarNotice && !shouldShowVoiceAgentVisual"
        class="baidu-avatar-status"
        :class="{ error: !!baiduAvatarError || !!anamAvatarError }"
      >
        {{ baiduAvatarNotice }}
      </div>

      <!-- Wave 3 minute ledger: 2-minute spoken reminder (shown once). -->
      <div v-if="ledgerReminder && !ledgerDegrade" class="ledger-reminder" role="status">
        {{ ledgerReminder }}
      </div>

      <!-- Wave 3 minute ledger: zero balance -> free audio fallback choice. -->
      <div v-if="ledgerDegrade" class="ledger-degrade" role="alertdialog" aria-modal="true">
        <div class="ledger-degrade-card">
          <p class="ledger-degrade-title">{{ zh ? '视频通话时间用完了' : 'Video minutes are used up' }}</p>
          <p class="ledger-degrade-copy">
            {{ zh ? 'Minna 还在听，你可以继续免费的语音聊天。' : 'Minna is still listening; free voice chat continues.' }}
          </p>
          <button type="button" class="ledger-primary" @click="endL3Call('/parent/voice')">
            {{ zh ? '继续语音聊天' : 'Continue with voice chat' }}
          </button>
          <button type="button" class="ledger-ghost" @click="endL3Call('/parent')">
            {{ zh ? '返回首页' : 'Back home' }}
          </button>
        </div>
      </div>

      <div
        v-if="hasVisualInputCapability && visualInput.error.value"
        class="absolute bottom-24 left-1/2 -translate-x-1/2 z-10 max-w-[min(90vw,28rem)] px-3 py-2 bg-black/80 border border-red-400/30 text-red-100 text-xs rounded-cv-md"
      >
        {{ visualInput.error.value }}
      </div>

      <div
        v-if="visualInput.previewStream.value"
        class="visual-preview"
        :class="{ dragging: isVisualPreviewDragging }"
        :style="visualPreviewStyle"
        ref="visualPreviewShellRef"
        @pointerdown="handleVisualPreviewPointerDown"
      >
        <video
          ref="visualPreviewRef"
          class="visual-preview-video"
          :class="{ 'visual-preview-mirror': visualInput.isCameraActive.value }"
          autoplay
          muted
          playsinline
        />
        <button
          type="button"
          class="visual-preview-close"
          :title="t('session.closeVisualInput')"
          :aria-label="t('session.closeVisualInput')"
          @pointerdown.stop
          @click.stop="visualInput.stop()"
        >
          <svg class="w-3.5 h-3.5" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="2">
            <path d="M4 4l8 8M12 4l-8 8" stroke-linecap="round" />
          </svg>
        </button>
      </div>

      <div
        v-if="shouldShowAvatarFallbackBadge && showAvatarFallbackDetails"
        ref="avatarFallbackPopoverRef"
        class="avatar-fallback-popover"
        role="status"
        @click="showAvatarFallbackDetails = false"
      >
        <div class="avatar-fallback-popover-title">{{ t('session.avatarFallbackTitle') }}</div>
        <div class="avatar-fallback-popover-detail">{{ t('session.avatarFallbackDetail') }}</div>
      </div>

      <!-- Control bar (bottom center, floating) -->
      <div class="absolute bottom-6 left-1/2 -translate-x-1/2 flex items-center gap-4 px-6 py-2.5 bg-black/70 backdrop-blur-xl rounded-2xl border border-white/10 shadow-[0_4px_16px_rgba(0,0,0,0.3)] z-10 overflow-hidden">
        <div v-if="hasAudioInputCapability" class="dock-waveform-background" aria-hidden="true">
          <span
            v-for="(level, index) in micBarLevels"
            :key="index"
            class="dock-waveform-bar"
            :style="{ height: micDockBarHeight(level) }"
          />
        </div>

        <!-- User video input (standard and qwen_omni voice sessions) -->
        <button
          v-if="hasVisualInputCapability"
          type="button"
          :disabled="!canUseVisualInput || visualInput.isStarting.value"
          :title="visualInput.isCameraActive.value ? t('session.cameraOff') : t('session.cameraOn')"
          :aria-label="visualInput.isCameraActive.value ? t('session.cameraOff') : t('session.cameraOn')"
          class="relative z-10 w-12 h-12 rounded-full flex items-center justify-center transition-colors cursor-pointer disabled:opacity-40 disabled:cursor-not-allowed"
          :class="visualInput.isCameraActive.value ? 'bg-cv-accent text-white' : 'bg-white/10 text-cv-text hover:bg-white/16'"
          @click="visualInput.toggleCamera()"
        >
          <svg class="w-5 h-5" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.6">
            <path d="M3.5 6.5A2.5 2.5 0 0 1 6 4h5a2.5 2.5 0 0 1 2.5 2.5v7A2.5 2.5 0 0 1 11 16H6a2.5 2.5 0 0 1-2.5-2.5v-7Z" />
            <path d="m13.5 8 3-2v8l-3-2" stroke-linecap="round" stroke-linejoin="round" />
            <path v-if="!visualInput.isCameraActive.value" d="M3 3l14 14" stroke="currentColor" stroke-width="2" stroke-linecap="round" />
          </svg>
        </button>

        <!-- Digital human output mute; also unlocks browser audio when needed. -->
        <button
          type="button"
          :title="outputButtonTitle"
          :aria-label="outputButtonTitle"
          class="relative z-10 w-12 h-12 rounded-full flex items-center justify-center transition-colors cursor-pointer"
          :class="outputMutedVisual ? 'bg-cv-danger text-white' : 'bg-white/10 text-cv-text hover:bg-white/16'"
          @click="handleOutputButtonClick"
        >
          <svg class="w-5 h-5" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.7">
            <path d="M3 8.2v3.6h3l4 3.2V5L6 8.2H3Z" stroke-linejoin="round" />
            <path d="M13 7.2a4 4 0 0 1 0 5.6M15.5 5a7.5 7.5 0 0 1 0 10" stroke-linecap="round" />
            <path v-if="outputMutedVisual" d="M3 3l14 14" stroke="currentColor" stroke-width="2" stroke-linecap="round" />
          </svg>
        </button>

        <!-- Mic button -->
        <button v-if="hasAudioInputCapability"
                @click="handleMicrophoneClick"
                class="relative z-10 w-12 h-12 rounded-full flex items-center justify-center transition-colors cursor-pointer"
                :class="microphoneMutedVisual ? 'bg-cv-danger' : 'bg-cv-accent shadow-[0_2px_8px_rgba(59,130,246,0.3)]'">
          <svg class="w-5 h-5 text-white" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.5">
            <rect x="7" y="2" width="6" height="10" rx="3" />
            <path d="M4 10a6 6 0 0012 0M10 16v2M7 18h6" stroke-linecap="round" />
            <path v-if="microphoneMutedVisual" d="M3 3l14 14" stroke="currentColor" stroke-width="2" stroke-linecap="round" />
          </svg>
        </button>

        <!-- Wave 3: pause/resume the minute ledger during a toolbox demo or
             PDF download. Resuming never re-opens the microphone; the parent
             un-mutes manually when back. -->
        <button
          v-if="ledgerMirrorEnabled"
          type="button"
          :disabled="!ledgerClockStarted || ledgerDegrade"
          :title="ledgerPaused ? (zh ? '继续计时' : 'Resume billing') : (zh ? '暂停计时（看工具箱时）' : 'Pause billing (toolbox)')"
          :aria-label="ledgerPaused ? (zh ? '继续计时' : 'Resume billing') : (zh ? '暂停计时（看工具箱时）' : 'Pause billing (toolbox)')"
          class="relative z-10 w-12 h-12 rounded-full flex items-center justify-center transition-colors cursor-pointer disabled:opacity-40 disabled:cursor-not-allowed"
          :class="ledgerPaused ? 'bg-cv-accent text-white' : 'bg-white/10 text-cv-text hover:bg-white/16'"
          @click="toggleLedgerPause"
        >
          <svg v-if="ledgerPaused" class="w-5 h-5" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.8">
            <path d="M7.5 4.5 15.5 10l-8 5.5V4.5Z" stroke-linejoin="round" />
          </svg>
          <svg v-else class="w-5 h-5" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.8">
            <path d="M7.5 4.5v11M12.5 4.5v11" stroke-linecap="round" />
          </svg>
        </button>

        <!-- Timer -->
        <div class="relative z-10 flex items-center gap-2">
          <span class="w-1.5 h-1.5 rounded-full" :class="mediaConnected ? 'bg-cv-success' : 'bg-cv-danger'" />
          <span class="text-[11px] text-cv-text-muted font-mono">{{ formatTime(elapsed) }}</span>
        </div>

        <!-- Disconnect -->
        <button @click="handleDisconnect"
                :title="t('session.hangUpTitle')"
                :aria-label="t('session.hangUpTitle')"
                class="relative z-10 h-10 px-3 rounded-full bg-cv-danger flex items-center justify-center gap-1.5 text-white hover:bg-red-600 transition-colors cursor-pointer">
          <svg class="w-4 h-4" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="2">
            <path d="M4 4l8 8M12 4l-8 8" stroke-linecap="round" />
          </svg>
          <span class="text-[12px] font-medium">{{ t('session.hangUp') }}</span>
        </button>
      </div>
    </div>

    <!-- Right: Chat panel (40%) -->
    <div
      ref="chatSidebarRef"
      class="session-chat-sidebar"
      :style="chatSidebarStyle"
      :aria-hidden="isChatCollapsed"
      :inert="isChatCollapsed"
    >
      <div
        class="chat-resize-handle"
        role="separator"
        aria-orientation="vertical"
        :title="t('session.resizeChat')"
        :aria-label="t('session.resizeChat')"
        @pointerdown="handleChatSidebarPointerDown"
      />
      <div class="session-chat-inner">
        <!-- Chat header -->
        <div class="h-[52px] shrink-0 flex items-center justify-between px-5 border-b border-cv-border-subtle">
          <div class="flex items-center gap-3 min-w-0">
            <button
              type="button"
              class="chat-toggle-button"
              :title="t('session.collapseChat')"
              :aria-label="t('session.collapseChat')"
              :aria-expanded="!isChatCollapsed"
              @click="toggleChatPanel"
            >
              <svg class="w-4 h-4" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.8">
                <path d="M6 3l5 5-5 5" stroke-linecap="round" stroke-linejoin="round" />
              </svg>
            </button>
            <span class="text-base font-semibold text-cv-text truncate">{{ t('session.chatTitle') }}</span>
          </div>
          <button class="text-[13px] text-cv-text-muted hover:text-cv-text transition-colors cursor-pointer">{{ t('session.clear') }}</button>
        </div>

        <!-- Messages (reuse ChatPanel) -->
        <ChatPanel
          :messages="messages"
          :current-transcript="currentTranscript"
          :current-l-l-m-response="currentLLMResponse"
          :avatar-status="avatarStatus"
          :history-loading="historyLoading"
          :history-has-more="historyHasMore"
          @send-text="sendText"
          @load-more="handleLoadMore"
          class="flex-1"
        />

        <!-- Footer hint -->
        <div class="h-6 flex items-center justify-center shrink-0">
          <span class="text-[11px] text-cv-text-muted">{{ t('session.footerHint') }}</span>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.prep-topic-notice {
  position: absolute;
  top: 4.5rem;
  left: 50%;
  transform: translateX(-50%);
  z-index: 10;
  display: flex;
  align-items: center;
  gap: 10px;
  max-width: min(86%, 480px);
  background: rgba(240, 248, 238, 0.92);
  border: 1px solid rgba(61, 93, 73, 0.35);
  border-radius: 999px;
  padding: 7px 14px;
  box-shadow: 0 6px 18px rgba(27, 67, 50, 0.18);
  backdrop-filter: blur(4px);
}

.prep-topic-text {
  font-size: 12.5px;
  line-height: 1.5;
  color: #2f5243;
}

.prep-topic-close {
  flex: none;
  border: none;
  background: transparent;
  color: #4d5b52;
  font-size: 16px;
  line-height: 1;
  cursor: pointer;
  padding: 2px;
}

.session-page {
  position: relative;
  display: flex;
  width: 100%;
  height: 100vh;
  overflow: hidden;
  background: #000;
}

.session-page.chat-resizing {
  cursor: col-resize;
  user-select: none;
}

.session-video-shell {
  position: relative;
  flex: 1 1 auto;
  min-width: 0;
  min-height: 0;
  display: flex;
  flex-direction: column;
  background: #000;
}

.voice-agent-visual {
  position: absolute;
  inset: 0;
  z-index: 1;
  display: flex;
  align-items: center;
  justify-content: center;
  overflow: hidden;
  padding: 64px clamp(16px, 3vw, 48px) 124px;
  background: #05070a;
  pointer-events: none;
}

.voice-agent-visual::before,
.voice-agent-visual::after {
  content: "";
  position: absolute;
  top: 0;
  bottom: 0;
  z-index: 1;
  width: clamp(76px, 18vw, 260px);
  border-color: rgba(255, 255, 255, 0.12);
  background: linear-gradient(90deg, rgba(255, 255, 255, 0.1), rgba(255, 255, 255, 0.025));
  backdrop-filter: blur(22px) saturate(1.18);
  -webkit-backdrop-filter: blur(22px) saturate(1.18);
}

.voice-agent-visual::before {
  left: 0;
  border-right: 1px solid rgba(255, 255, 255, 0.1);
}

.voice-agent-visual::after {
  right: 0;
  border-left: 1px solid rgba(255, 255, 255, 0.1);
  transform: scaleX(-1);
}

.voice-agent-visual-bg {
  position: absolute;
  inset: -44px;
  width: calc(100% + 88px);
  height: calc(100% + 88px);
  object-fit: cover;
  object-position: center;
  filter: blur(34px) saturate(0.92) brightness(0.48);
  transform: scale(1.06);
  opacity: 0.72;
}

.voice-agent-portrait {
  position: relative;
  z-index: 2;
  width: min(44vw, 58vh, 640px);
  max-width: calc(100% - 32px);
  max-height: 100%;
  aspect-ratio: 3 / 4;
  display: flex;
  align-items: center;
  justify-content: center;
  overflow: hidden;
  border-radius: 8px;
}

.voice-agent-portrait img {
  width: 100%;
  height: 100%;
  object-fit: contain;
  object-position: center;
}

.session-chat-sidebar {
  position: relative;
  flex: 0 0 var(--chat-sidebar-width, clamp(360px, 40vw, 560px));
  width: var(--chat-sidebar-width, clamp(360px, 40vw, 560px));
  min-width: 0;
  display: flex;
  flex-direction: column;
  overflow: hidden;
  background: var(--color-cv-surface);
  border-left: 1px solid var(--color-cv-border-subtle);
  opacity: 1;
  transition:
    flex-basis 220ms ease,
    width 220ms ease,
    opacity 160ms ease,
    border-color 220ms ease;
}

.chat-resizing .session-chat-sidebar {
  transition:
    opacity 160ms ease,
    border-color 220ms ease;
}

.session-chat-inner {
  width: 100%;
  min-width: 0;
  height: 100%;
  display: flex;
  flex-direction: column;
}

.chat-collapsed .session-chat-sidebar {
  flex-basis: 0;
  width: 0;
  border-left-width: 0;
  border-left-color: transparent;
  opacity: 0;
  pointer-events: none;
}

.chat-resize-handle {
  position: absolute;
  top: 0;
  bottom: 0;
  left: -6px;
  z-index: 6;
  width: 12px;
  cursor: col-resize;
  touch-action: none;
}

.chat-resize-handle::before,
.chat-resize-handle::after {
  content: "";
  position: absolute;
  pointer-events: none;
}

.chat-resize-handle::before {
  top: 0;
  bottom: 0;
  left: 0;
  right: 0;
  background: rgba(37, 99, 235, 0);
  transition: background-color 120ms ease;
}

.chat-resize-handle::after {
  top: 0;
  bottom: 0;
  left: 5px;
  width: 2px;
  background: transparent;
  transition: background-color 120ms ease;
}

.chat-resize-handle:hover::before,
.chat-resizing .chat-resize-handle::before {
  background: rgba(37, 99, 235, 0.14);
}

.chat-resize-handle:hover::after,
.chat-resizing .chat-resize-handle::after {
  background: var(--color-cv-accent);
}

.chat-toggle-button,
.chat-expand-button {
  width: 32px;
  height: 32px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex: 0 0 auto;
  border-radius: 8px;
  color: var(--color-cv-text-secondary);
  background: transparent;
  transition:
    color 160ms ease,
    background-color 160ms ease;
  cursor: pointer;
}

.chat-toggle-button:hover,
.chat-expand-button:hover {
  color: var(--color-cv-text);
  background: var(--color-cv-hover);
}

.chat-expand-button {
  position: absolute;
  top: 64px;
  right: 20px;
  z-index: 10;
  color: var(--color-cv-text);
  background: rgba(0, 0, 0, 0.7);
  border: 1px solid rgba(255, 255, 255, 0.1);
  backdrop-filter: blur(10px);
}

.chat-expand-button:hover {
  background: rgba(0, 0, 0, 0.9);
}

.baidu-avatar-status {
  position: absolute;
  top: 50%;
  left: 50%;
  z-index: 11;
  width: min(90vw, 460px);
  transform: translate(-50%, -50%);
  padding: 14px 16px;
  border: 1px solid rgba(96, 165, 250, 0.36);
  border-radius: 8px;
  background: rgba(5, 7, 12, 0.86);
  color: var(--color-cv-text);
  text-align: center;
  line-height: 1.6;
  font-size: 13px;
  box-shadow: 0 18px 48px rgba(0, 0, 0, 0.46);
}

.baidu-avatar-status.error {
  border-color: rgba(248, 113, 113, 0.45);
  color: #fecaca;
}

/* Wave 3 minute ledger: soft reminder banner + zero-balance degrade modal.
   Gentle green on dark glass, matching the parent pages' calm tone. */
.ledger-reminder {
  position: absolute;
  top: 64px;
  left: 50%;
  z-index: 12;
  transform: translateX(-50%);
  width: min(90vw, 420px);
  padding: 10px 16px;
  border: 1px solid rgba(110, 231, 183, 0.32);
  border-radius: 999px;
  background: rgba(6, 20, 15, 0.86);
  color: #d1fae5;
  text-align: center;
  font-size: 13px;
  line-height: 1.6;
  box-shadow: 0 14px 40px rgba(0, 0, 0, 0.42);
}

.ledger-degrade {
  position: absolute;
  inset: 0;
  z-index: 13;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 20px;
  background: rgba(4, 8, 6, 0.72);
  backdrop-filter: blur(6px);
  -webkit-backdrop-filter: blur(6px);
}

.ledger-degrade-card {
  width: min(92vw, 360px);
  padding: 24px 20px;
  border: 1px solid rgba(110, 231, 183, 0.28);
  border-radius: 16px;
  background: #f6f1e7;
  color: #33413a;
  text-align: center;
  box-shadow: 0 24px 64px rgba(0, 0, 0, 0.5);
}

.ledger-degrade-title {
  margin: 0;
  font-size: 17px;
  font-weight: 700;
  color: #2f5243;
}

.ledger-degrade-copy {
  margin: 10px 0 0;
  font-size: 13px;
  line-height: 1.6;
  color: #4d5b52;
}

.ledger-primary,
.ledger-ghost {
  display: block;
  width: 100%;
  min-height: 46px;
  margin-top: 12px;
  border-radius: 999px;
  font-size: 14px;
  font-weight: 600;
  cursor: pointer;
}

.ledger-primary {
  border: none;
  background: #3f7a5e;
  color: #fffdf7;
}

.ledger-ghost {
  border: 1px solid #cfd8cf;
  background: transparent;
  color: #4d5b52;
}

.avatar-fallback-popover {
  position: absolute;
  top: 64px;
  right: 20px;
  z-index: 12;
  width: min(86vw, 360px);
  padding: 12px 14px;
  border: 1px solid rgba(125, 211, 252, 0.24);
  border-radius: 8px;
  background: rgba(7, 13, 20, 0.78);
  color: var(--color-cv-text);
  box-shadow: 0 18px 48px rgba(0, 0, 0, 0.4);
  backdrop-filter: blur(18px);
  -webkit-backdrop-filter: blur(18px);
  cursor: pointer;
}

.avatar-fallback-popover-title {
  margin-bottom: 4px;
  color: #dbeafe;
  font-size: 12px;
  font-weight: 600;
}

.avatar-fallback-popover-detail {
  color: var(--color-cv-text-secondary);
  font-size: 12px;
  line-height: 1.55;
}

.avatar-fallback-badge {
  position: absolute;
  top: 20px;
  right: 20px;
  z-index: 10;
  height: 30px;
  display: inline-flex;
  align-items: center;
  flex: 0 0 auto;
  padding: 0 12px;
  border: 1px solid rgba(125, 211, 252, 0.28);
  border-radius: 999px;
  background: rgba(14, 31, 45, 0.58);
  color: #dbeafe;
  font-size: 11px;
  font-weight: 600;
  line-height: 1;
  cursor: pointer;
  transition:
    border-color 160ms ease,
    background-color 160ms ease,
    color 160ms ease;
}

.avatar-fallback-badge:hover,
.avatar-fallback-badge[aria-expanded="true"] {
  border-color: rgba(125, 211, 252, 0.42);
  background: rgba(23, 47, 68, 0.72);
  color: #eff6ff;
}

.dock-waveform-background {
  position: absolute;
  right: 0;
  bottom: 7px;
  left: 0;
  z-index: 0;
  display: flex;
  height: 18px;
  align-items: flex-end;
  justify-content: center;
  gap: 3px;
  pointer-events: none;
  opacity: 0.28;
  -webkit-mask-image: linear-gradient(90deg, transparent, #000 12%, #000 88%, transparent);
  mask-image: linear-gradient(90deg, transparent, #000 12%, #000 88%, transparent);
}

.dock-waveform-bar {
  width: 3px;
  max-height: 16px;
  border-radius: 999px;
  background: var(--color-cv-success);
  box-shadow: 0 0 8px rgba(34, 197, 94, 0.32);
  transition: height 75ms ease;
}

.visual-preview {
  position: absolute;
  right: 20px;
  bottom: 88px;
  z-index: 12;
  width: clamp(132px, 18vw, 220px);
  aspect-ratio: 16 / 10;
  overflow: hidden;
  border-radius: 8px;
  border: 1px solid rgba(255, 255, 255, 0.16);
  background: #05070a;
  box-shadow: 0 14px 42px rgba(0, 0, 0, 0.46);
  cursor: grab;
  touch-action: none;
  user-select: none;
}

.visual-preview.dragging {
  cursor: grabbing;
}

.visual-preview-video {
  width: 100%;
  height: 100%;
  object-fit: cover;
  display: block;
}

.visual-preview-mirror {
  transform: scaleX(-1);
}

.visual-preview-close {
  position: absolute;
  top: 8px;
  right: 8px;
  width: 26px;
  height: 26px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  color: #fff;
  background: rgba(0, 0, 0, 0.58);
  border: 1px solid rgba(255, 255, 255, 0.16);
  border-radius: 999px;
  cursor: pointer;
  transition: background-color 160ms ease;
}

.visual-preview-close:hover {
  background: rgba(0, 0, 0, 0.82);
}

@media (max-width: 900px) {

  .session-chat-sidebar {
    flex-basis: var(--chat-sidebar-width, min(82vw, 420px));
    width: var(--chat-sidebar-width, min(82vw, 420px));
  }

  .voice-agent-visual {
    padding: 72px 12px 124px;
  }

  .voice-agent-visual::before,
  .voice-agent-visual::after {
    width: clamp(52px, 16vw, 120px);
  }

  .voice-agent-portrait {
    width: min(78vw, 54vh, 420px);
    max-width: calc(100% - 24px);
  }

  .avatar-fallback-popover {
    top: 60px;
    right: 14px;
    width: min(88vw, 340px);
  }

  .visual-preview {
    right: 14px;
    bottom: 94px;
    width: min(42vw, 170px);
  }
}
</style>
