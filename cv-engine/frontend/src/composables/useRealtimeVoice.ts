import { computed, ref } from 'vue'
import { createSession, deleteSession, getCharacters } from '../services/api'
import { voiceSessionTurn } from '../services/voiceTurn'

/**
 * Real-time full-duplex voice engine for the free L2 voice page (Spec 15 T2.1).
 *
 * Two engines, best first — both free (the engine session is created WITHOUT
 * the parent identity so the minna-core minute-ledger hooks stay silent):
 *
 *  1. "realtime" - a cv-engine pure-audio session (`local_image` character,
 *     `avatar_enabled: false`, never a Baidu digital-human room) driven over
 *     `GET /ws/chat/:id` + WebRTC. The server broadcasts `transcript` events
 *     (live ASR text, user + assistant) and `avatar_status` (processing /
 *     speaking / idle); the MiniMax `minna_cn_clone02` clone voice streams
 *     back through the remote audio track. Opening the mouth while the doctor
 *     speaks barges in (`interrupt` message + local playback stop).
 *
 *  2. "vad" - WeChat / restricted-environment fallback: a Web Audio volume
 *     threshold loop detects speech, MediaRecorder captures the utterance,
 *     1.3 s of silence auto-stops, the blob goes to the minna-core
 *     `/voice/session/turn` (Bailian ASR -> brain -> MiniMax clone audio) and
 *     the reply plays; listening resumes automatically.
 *
 * The caller decides what to do on state changes; this composable never
 * touches the router or the ledger.
 */

export type RealtimeEngine = 'realtime' | 'vad'

export type RealtimePhase =
  | 'idle' // not talking yet
  | 'connecting' // WS/WebRTC handshake in flight
  | 'listening' // mic live, waiting for the parent
  | 'thinking' // server is transcribing / reasoning
  | 'speaking' // the clone voice is playing (barging in is allowed)

export interface RealtimeTurn {
  id: number
  role: 'parent' | 'doctor'
  text: string
  final: boolean
}

export interface RealtimeVoiceOptions {
  /** minna-core session id (from admitSession) so VAD turns land on it. */
  initialSessionId?: string
  /** Volume threshold (0-1 RMS) that counts as "the parent started talking". */
  vadStartThreshold?: number
  /** Volume threshold below which the parent counts as silent. */
  vadStopThreshold?: number
  /** Silence (ms) after which a VAD utterance is auto-sent. */
  vadSilenceMs?: number
  /** WebRTC/WebSocket handshake timeout (ms) before falling back to VAD. */
  connectTimeoutMs?: number
  /** Called when a doctor reply finished (text + optional audio already played). */
  onDoctorReply?: (text: string) => void
  /** Called when a parent turn was persisted by the server pipeline. */
  onParentUtterance?: (text: string) => void
}

const DEFAULTS: Required<Omit<RealtimeVoiceOptions, 'onDoctorReply' | 'onParentUtterance' | 'initialSessionId'>> = {
  vadStartThreshold: 0.045,
  vadStopThreshold: 0.022,
  vadSilenceMs: 1300,
  connectTimeoutMs: 12_000,
}

/** Barge-in: mic RMS above this while speaking interrupts playback. */
const BARGE_IN_THRESHOLD = 0.075
const BARGE_IN_CONFIRM_FRAMES = 4

/** Remote-track RMS above this counts as a real TTS audio frame. */
const REMOTE_AUDIO_ENERGY_THRESHOLD = 0.012

/**
 * Wave 11 media watchdog: MiniMax sometimes reports `avatar_status: speaking`
 * while its TTS pipeline stalls, so the parent would stare at a "speaking"
 * orb forever. While the realtime engine claims to be speaking we watch the
 * remote audio frames; no frame for this long means the status is fake and
 * the call hands over to the VAD engine instead of dead-waiting.
 */
const SPEAKING_WATCHDOG_MS = 9_000

export function useRealtimeVoice(options: RealtimeVoiceOptions = {}) {
  const opts = { ...DEFAULTS, ...options }

  const engine = ref<RealtimeEngine>('realtime')
  const phase = ref<RealtimePhase>('idle')
  const active = computed(() => phase.value !== 'idle')
  const connectError = ref('')
  const degradedNotice = ref('')
  /** Non-empty for a few seconds after a reply fell back to on-device TTS. */
  const ttsNotice = ref('')
  let ttsNoticeTimer: ReturnType<typeof setTimeout> | null = null
  /** Live (draft) ASR text straight from the realtime transcript stream. */
  const draft = ref('')
  /** Mic RMS 0-1 for the animated voice orb. */
  const micLevel = ref(0)
  const micDenied = ref(false)

  const turns = ref<RealtimeTurn[]>([])
  let turnId = 0

  // --- connection handles -----------------------------------------------------
  let ws: WebSocket | null = null
  let pc: RTCPeerConnection | null = null
  let engineSessionId = ''
  let localStream: MediaStream | null = null
  let remoteAudio: HTMLAudioElement | null = null
  let connectTimer: ReturnType<typeof setTimeout> | null = null
  let iceServers: RTCIceServer[] | null = null
  let disposed = false

  // --- mic metering (voice orb + barge-in + VAD) ------------------------------
  let audioCtx: AudioContext | null = null
  let analyser: AnalyserNode | null = null
  let meterRaf = 0
  let levelBuf: Uint8Array<ArrayBuffer> | null = null

  // --- fake-speaking watchdog (remote TTS frame metering) ----------------------
  let remoteAudioCtx: AudioContext | null = null
  let remoteAnalyser: AnalyserNode | null = null
  let remoteLevelBuf: Uint8Array<ArrayBuffer> | null = null
  let remoteWatchRaf = 0
  let speakingWatchdog: ReturnType<typeof setTimeout> | null = null
  /** False when the browser cannot meter the remote stream: fail open, never
      downgrade on a guess. */
  let remoteWatchable = false

  // --- VAD fallback loop ------------------------------------------------------
  let vadRecorder: MediaRecorder | null = null
  let vadChunks: Blob[] = []
  let vadSilenceTimer: ReturnType<typeof setTimeout> | null = null
  let vadSpeaking = false
  let vadBusy = false
  let vadSessionId = opts.initialSessionId ?? ''

  function setStatus(next: RealtimePhase): void {
    phase.value = next
    // Wave 11: while the realtime engine claims "speaking", watch for actually
    // flowing TTS audio; every other phase stops the stall countdown.
    if (next === 'speaking' && engine.value === 'realtime') {
      armSpeakingWatchdog()
    } else {
      clearSpeakingWatchdog()
    }
  }

  function pushTurn(role: 'parent' | 'doctor', text: string, final: boolean): number {
    turnId += 1
    turns.value.push({ id: turnId, role, text, final })
    return turnId
  }

  // --- on-device speech fallback (client_tts_fallback / failed playback) ------

  /** Read a reply aloud with the browser synthesiser; false when unusable. */
  function speakViaSpeechSynthesis(text: string): Promise<boolean> {
    return new Promise(resolve => {
      if (!text || typeof window === 'undefined' || !('speechSynthesis' in window)) {
        resolve(false)
        return
      }
      // Safety net: engines without voices (headless browsers, some WebViews)
      // can leave onend/onerror unfired forever; release the turn anyway.
      let settled = false
      const done = (value: boolean) => {
        if (settled) return
        settled = true
        clearTimeout(guard)
        resolve(value)
      }
      const guard = setTimeout(() => done(false), 6000)
      try {
        window.speechSynthesis.cancel()
        const utterance = new SpeechSynthesisUtterance(text)
        utterance.lang = 'zh-CN'
        utterance.rate = 1
        utterance.onend = () => done(true)
        utterance.onerror = () => done(false)
        window.speechSynthesis.speak(utterance)
      } catch {
        done(false)
      }
    })
  }

  function stopSpeechSynthesis(): void {
    if (typeof window !== 'undefined' && 'speechSynthesis' in window) {
      window.speechSynthesis.cancel()
    }
  }

  /** Soft one-line "read by your device" notice, auto-cleared. */
  function showTtsNotice(): void {
    ttsNotice.value = 'tts_fallback'
    if (ttsNoticeTimer) clearTimeout(ttsNoticeTimer)
    ttsNoticeTimer = setTimeout(() => {
      ttsNotice.value = ''
    }, 6000)
  }

  function clearTtsNotice(): void {
    if (ttsNoticeTimer) {
      clearTimeout(ttsNoticeTimer)
      ttsNoticeTimer = null
    }
    ttsNotice.value = ''
  }

  // --- mic metering -----------------------------------------------------------

  function startMeter(stream: MediaStream): void {
    stopMeter()
    const Ctor = window.AudioContext ?? (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext
    if (!Ctor) return
    try {
      audioCtx = new Ctor()
      const source = audioCtx.createMediaStreamSource(stream)
      analyser = audioCtx.createAnalyser()
      analyser.fftSize = 512
      analyser.smoothingTimeConstant = 0.55
      source.connect(analyser)
      levelBuf = new Uint8Array(analyser.fftSize)
      const tick = () => {
        if (!analyser || !levelBuf) return
        analyser.getByteTimeDomainData(levelBuf)
        let sum = 0
        for (let i = 0; i < levelBuf.length; i += 1) {
          const v = (levelBuf[i] - 128) / 128
          sum += v * v
        }
        micLevel.value = Math.min(1, Math.sqrt(sum / levelBuf.length) * 4)
        onLevel(micLevel.value)
        meterRaf = requestAnimationFrame(tick)
      }
      meterRaf = requestAnimationFrame(tick)
    } catch {
      // Metering is cosmetic; the conversation keeps working without it.
      stopMeter()
    }
  }

  function stopMeter(): void {
    if (meterRaf) cancelAnimationFrame(meterRaf)
    meterRaf = 0
    analyser?.disconnect()
    analyser = null
    if (audioCtx && audioCtx.state !== 'closed') void audioCtx.close()
    audioCtx = null
    levelBuf = null
    micLevel.value = 0
  }

  // --- fake-speaking watchdog ---------------------------------------------------

  /** Meter the remote TTS track so a stalled "speaking" status can be detected.
      Metering failure flips `remoteWatchable` off: the watchdog stays disarmed
      (fail open) rather than risking a downgrade during real speech. */
  function watchRemoteAudio(stream: MediaStream): void {
    stopRemoteWatch()
    const Ctor = window.AudioContext ?? (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext
    if (!Ctor) return
    try {
      remoteAudioCtx = new Ctor()
      const source = remoteAudioCtx.createMediaStreamSource(stream)
      remoteAnalyser = remoteAudioCtx.createAnalyser()
      remoteAnalyser.fftSize = 512
      remoteAnalyser.smoothingTimeConstant = 0.4
      source.connect(remoteAnalyser)
      remoteLevelBuf = new Uint8Array(remoteAnalyser.fftSize)
      remoteWatchable = true
      const tick = () => {
        if (!remoteAnalyser || !remoteLevelBuf) return
        remoteAnalyser.getByteTimeDomainData(remoteLevelBuf)
        let sum = 0
        for (let i = 0; i < remoteLevelBuf.length; i += 1) {
          const v = (remoteLevelBuf[i] - 128) / 128
          sum += v * v
        }
        const rms = Math.sqrt(sum / remoteLevelBuf.length)
        if (rms > REMOTE_AUDIO_ENERGY_THRESHOLD && phase.value === 'speaking') {
          // Real TTS audio is flowing: keep pushing the deadline forward.
          armSpeakingWatchdog()
        }
        remoteWatchRaf = requestAnimationFrame(tick)
      }
      remoteWatchRaf = requestAnimationFrame(tick)
    } catch {
      stopRemoteWatch()
    }
  }

  function armSpeakingWatchdog(): void {
    if (!remoteWatchable) return
    if (speakingWatchdog) clearTimeout(speakingWatchdog)
    speakingWatchdog = setTimeout(() => {
      speakingWatchdog = null
      if (phase.value === 'speaking' && engine.value === 'realtime') {
        // No audio frame within the window while "speaking": the status is
        // fake — hand the call to the VAD engine instead of dead-waiting.
        downgradeToVad('stale_speaking')
      }
    }, SPEAKING_WATCHDOG_MS)
  }

  function clearSpeakingWatchdog(): void {
    if (speakingWatchdog) {
      clearTimeout(speakingWatchdog)
      speakingWatchdog = null
    }
  }

  function stopRemoteWatch(): void {
    if (remoteWatchRaf) cancelAnimationFrame(remoteWatchRaf)
    remoteWatchRaf = 0
    remoteAnalyser?.disconnect()
    remoteAnalyser = null
    if (remoteAudioCtx && remoteAudioCtx.state !== 'closed') void remoteAudioCtx.close()
    remoteAudioCtx = null
    remoteLevelBuf = null
    clearSpeakingWatchdog()
    remoteWatchable = false
  }

  /** Level-driven behaviours: barge-in (realtime) and VAD windows (fallback). */
  let loudFrames = 0
  function onLevel(level: number): void {
    if (phase.value === 'speaking' && engine.value === 'realtime' && level > BARGE_IN_THRESHOLD) {
      loudFrames += 1
      if (loudFrames >= BARGE_IN_CONFIRM_FRAMES) {
        loudFrames = 0
        bargeIn()
      }
    } else {
      loudFrames = 0
    }
    if (engine.value === 'vad') feedVad(level)
  }

  function stopRemotePlayback(): void {
    if (remoteAudio) {
      remoteAudio.pause()
      remoteAudio.srcObject = null
    }
  }

  function bargeIn(): void {
    // The parent interrupted: drop the spoken answer and listen again.
    stopRemotePlayback()
    if (ws && ws.readyState === WebSocket.OPEN) {
      try {
        ws.send(JSON.stringify({ type: 'interrupt' }))
      } catch {
        // The socket died mid-send; the reconnect/fallback path handles it.
      }
    }
    setStatus('listening')
    draft.value = ''
  }

  // --- engine 1: realtime WebRTC + /ws/chat ----------------------------------

  async function findPureVoiceCharacterId(): Promise<string> {
    try {
      const characters = await getCharacters()
      const pureVoice =
        characters.find(c => c.avatar_backend === 'local_image') ??
        characters.find(c => c.avatar_backend !== 'baidu_xiling' && c.avatar_backend !== 'anam')
      return pureVoice?.id ?? ''
    } catch {
      return ''
    }
  }

  function wsUrl(sessionId: string): string {
    const proto = window.location.protocol === 'https:' ? 'wss' : 'ws'
    return `${proto}://${window.location.host}/ws/chat/${sessionId}`
  }

  function handleServerEvent(data: Record<string, unknown>): void {
    const type = data.type as string | undefined
    if (type === 'webrtc_config') {
      iceServers = (data.ice_servers as RTCIceServer[] | undefined) ?? null
      return
    }
    if (type === 'webrtc_offer') {
      void answerOffer(data.sdp as string)
      return
    }
    if (type === 'ice_candidate' && data.candidate) {
      void pc
        ?.addIceCandidate(
          new RTCIceCandidate({
            candidate: data.candidate as string,
            sdpMid: (data.sdp_mid as string | null | undefined) ?? undefined,
            sdpMLineIndex: (data.sdp_mline_index as number | null | undefined) ?? undefined,
          }),
        )
        .catch(() => {})
      return
    }
    if (type === 'transcript') {
      const text = String(data.text ?? '').trim()
      if (!text) return
      const isFinal = Boolean(data.is_final)
      const speaker = data.speaker === 'assistant' ? 'doctor' : 'parent'
      if (speaker === 'parent') {
        if (isFinal) {
          draft.value = ''
          pushTurn('parent', text, true)
          opts.onParentUtterance?.(text)
        } else {
          draft.value = text
        }
      } else {
        // Assistant text streams per sentence; keep one bubble per final turn.
        const last = turns.value[turns.value.length - 1]
        if (isFinal && (!last || last.role !== 'doctor' || last.final)) {
          pushTurn('doctor', text, true)
        } else if (last && last.role === 'doctor' && !last.final) {
          last.text = text
          last.final = isFinal
        } else {
          pushTurn('doctor', text, true)
        }
      }
      return
    }
    if (type === 'avatar_status') {
      const status = String(data.status ?? '')
      if (status === 'processing') setStatus('thinking')
      else if (status === 'speaking') setStatus('speaking')
      else if (status === 'idle') setStatus('listening')
      return
    }
    if (type === 'error') {
      connectError.value = String(data.message ?? '')
    }
  }

  async function answerOffer(sdp: string): Promise<void> {
    if (!ws || ws.readyState !== WebSocket.OPEN) return
    const nextPc = new RTCPeerConnection({ iceServers: iceServers ?? [{ urls: 'stun:stun.l.google.com:19302' }] })
    pc = nextPc

    if (localStream) {
      for (const track of localStream.getAudioTracks()) nextPc.addTrack(track, localStream)
    }

    nextPc.onicecandidate = event => {
      if (nextPc !== pc || !event.candidate || !ws) return
      try {
        ws.send(
          JSON.stringify({
            type: 'ice_candidate',
            candidate: event.candidate.candidate,
            sdp_mid: event.candidate.sdpMid,
            sdp_mline_index: event.candidate.sdpMLineIndex,
          }),
        )
      } catch {
        // ignore: the connection state watcher handles a dead socket
      }
    }

    nextPc.ontrack = event => {
      if (event.track.kind !== 'audio') return
      if (!remoteAudio) {
        remoteAudio = new Audio()
        remoteAudio.autoplay = true
      }
      const remoteStream = new MediaStream([event.track])
      remoteAudio.srcObject = remoteStream
      // Wave 11: meter this same stream so a stalled fake "speaking" status
      // can be detected and the call downgraded instead of hanging.
      watchRemoteAudio(remoteStream)
      // Autoplay policy or decode failure: surface it instead of swallowing.
      remoteAudio.play().catch(() => {
        if (!disposed) degradedNotice.value = 'playback_blocked'
      })
    }

    nextPc.onconnectionstatechange = () => {
      if (nextPc !== pc) return
      if (nextPc.connectionState === 'connected') {
        clearConnectTimer()
        setStatus('listening')
        connectError.value = ''
      } else if (nextPc.connectionState === 'failed' || nextPc.connectionState === 'disconnected') {
        if (!disposed && engine.value === 'realtime') downgradeToVad('rtc_lost')
      }
    }

    await nextPc.setRemoteDescription({ type: 'offer', sdp })
    const answer = await nextPc.createAnswer()
    await nextPc.setLocalDescription(answer)
    ws.send(JSON.stringify({ type: 'webrtc_answer', sdp: answer.sdp }))
  }

  function clearConnectTimer(): void {
    if (connectTimer) {
      clearTimeout(connectTimer)
      connectTimer = null
    }
  }

  async function startRealtime(): Promise<boolean> {
    setStatus('connecting')
    connectError.value = ''
    degradedNotice.value = ''

    // Mic first: a refused permission must surface the guidance block instead
    // of a half-open socket.
    if (!navigator.mediaDevices?.getUserMedia) {
      micDenied.value = true
      setStatus('idle')
      return false
    }
    try {
      localStream = await navigator.mediaDevices.getUserMedia({ audio: true })
    } catch {
      localStream = null
      micDenied.value = true
      setStatus('idle')
      return false
    }
    startMeter(localStream)

    let characterId = ''
    try {
      characterId = await findPureVoiceCharacterId()
    } catch {
      characterId = ''
    }

    // Pure-audio session: no parent identity on purpose (the minna-core
    // minute-ledger hooks then stay silent and the call stays free).
    let session
    try {
      session = await createSession(characterId, 'standard')
    } catch (error) {
      connectError.value = error instanceof Error ? error.message : String(error)
      cleanupRealtimeHandles()
      setStatus('idle')
      return false
    }
    engineSessionId = session.session_id

    if (typeof WebSocket === 'undefined') {
      cleanupRealtimeHandles()
      setStatus('idle')
      return false
    }

    ws = new WebSocket(wsUrl(engineSessionId))
    ws.onmessage = event => {
      try {
        handleServerEvent(JSON.parse(event.data as string) as Record<string, unknown>)
      } catch {
        // Non-JSON frame: ignore.
      }
    }
    ws.onerror = () => {
      if (!disposed && engine.value === 'realtime' && phase.value !== 'listening') {
        downgradeToVad('ws_error')
      }
    }
    ws.onclose = () => {
      if (!disposed && engine.value === 'realtime' && phase.value === 'connecting') {
        downgradeToVad('ws_closed')
      }
    }

    // Handshake watchdog: WeChat in-app browsers often stall here.
    connectTimer = setTimeout(() => {
      if (phase.value === 'connecting') downgradeToVad('timeout')
    }, opts.connectTimeoutMs)

    const sendReady = () => {
      try {
        ws?.send(JSON.stringify({ type: 'webrtc_ready' }))
      } catch {
        downgradeToVad('ws_send_failed')
      }
    }
    if (ws.readyState === WebSocket.OPEN) sendReady()
    else ws.onopen = sendReady

    return true
  }

  function cleanupRealtimeHandles(): void {
    clearConnectTimer()
    // Wave 11: the remote-track watchdog belongs to the realtime engine only.
    stopRemoteWatch()
    if (ws) {
      ws.onclose = null
      ws.onerror = null
      ws.onmessage = null
      try {
        ws.close()
      } catch {
        // already closed
      }
      ws = null
    }
    if (pc) {
      pc.onicecandidate = null
      pc.ontrack = null
      pc.onconnectionstatechange = null
      try {
        pc.close()
      } catch {
        // already closed
      }
      pc = null
    }
    stopRemotePlayback()
    remoteAudio = null
    // The engine session is a pure-audio cv-engine room; drop it so the
    // orchestrator's idle reaper does not hold the slot.
    if (engineSessionId) {
      void deleteSession(engineSessionId).catch(() => {})
      engineSessionId = ''
    }
  }

  // --- engine 2: Web Audio VAD fallback ---------------------------------------

  function downgradeToVad(reason: string): void {
    if (disposed) return
    clearConnectTimer()
    cleanupRealtimeHandles()
    engine.value = 'vad'
    degradedNotice.value = reason
    // Seamless handover: the VAD loop keeps the conversation going without a
    // second button press (WeChat / weak-network requirement).
    void startVad()
  }

  function feedVad(level: number): void {
    if (vadBusy) return
    if (!vadSpeaking && level > opts.vadStartThreshold) {
      startVadCapture()
      return
    }
    if (vadSpeaking) {
      // Arm the auto-stop once when the frame goes quiet and let it run; the
      // meter feeds ~60fps, so re-arming clearTimeout/setTimeout every frame
      // would push the deadline out forever and the turn would never submit.
      if (level < opts.vadStopThreshold) {
        if (!vadSilenceTimer) {
          vadSilenceTimer = setTimeout(() => stopVadCapture(), opts.vadSilenceMs)
        }
      } else if (vadSilenceTimer) {
        clearTimeout(vadSilenceTimer)
        vadSilenceTimer = null
      }
    }
  }

  function startVadCapture(): void {
    if (!localStream || typeof MediaRecorder === 'undefined') return
    if (phase.value === 'speaking') stopReplyAudio()
    vadSpeaking = true
    vadChunks = []
    const mimeType = MediaRecorder.isTypeSupported('audio/webm')
      ? 'audio/webm'
      : MediaRecorder.isTypeSupported('audio/mp4')
        ? 'audio/mp4'
        : ''
    try {
      vadRecorder = new MediaRecorder(localStream, mimeType ? { mimeType } : undefined)
    } catch {
      vadRecorder = null
      vadSpeaking = false
      return
    }
    const activeRecorder = vadRecorder
    activeRecorder.ondataavailable = event => {
      if (event.data.size > 0) vadChunks.push(event.data)
    }
    activeRecorder.onstop = () => {
      vadRecorder = null
      vadSpeaking = false
      const blob = new Blob(vadChunks, { type: activeRecorder.mimeType || mimeType || 'audio/webm' })
      vadChunks = []
      if (blob.size > 0) void submitVadTurn(blob)
    }
    vadRecorder.start()
    setStatus('listening')
    draft.value = ''
  }

  function stopVadCapture(): void {
    if (vadSilenceTimer) {
      clearTimeout(vadSilenceTimer)
      vadSilenceTimer = null
    }
    if (vadRecorder && vadRecorder.state === 'recording') vadRecorder.stop()
    vadSpeaking = false
  }

  async function submitVadTurn(blob: Blob): Promise<void> {
    // The parent hung up (or the page unmounted) before the auto-stop fired.
    if (disposed) return
    vadBusy = true
    setStatus('thinking')
    const parentTurnId = pushTurn('parent', '', true)
    try {
      const result = await voiceSessionTurn(blob, vadSessionId || undefined)
      if (result.sessionId) vadSessionId = result.sessionId
      const parentTurn = turns.value.find(turn => turn.id === parentTurnId)
      if (parentTurn) parentTurn.text = result.parentText
      if (result.parentText) opts.onParentUtterance?.(result.parentText)

      setStatus('speaking')
      const replyTurnId = pushTurn('doctor', result.replyText, true)
      // Play the server audio when the contract carries one (inline base64,
      // a blob stream, or the legacy URL). Every no-audio shape — most notably
      // tts_backend='client_tts_fallback' — and every failed playback falls
      // back to on-device speech. A turn is never silent without a notice.
      const hadServerAudio = !!(result.replyAudioBlob || result.replyAudioB64 || result.replyAudioUrl)
      // The voice source is switching to the device: say so right away
      // instead of waiting for the synthesiser to finish (or to hang).
      if (!hadServerAudio) showTtsNotice()
      let played = false
      if (result.replyAudioBlob) {
        played = await playReplyBlob(result.replyAudioBlob)
      } else if (result.replyAudioB64) {
        played = await playReplyB64(result.replyAudioB64)
      } else if (result.replyAudioUrl) {
        played = await playReplyUrl(result.replyAudioUrl)
      }
      if (!played && result.replyText) {
        played = await speakViaSpeechSynthesis(result.replyText)
      }
      // Notice whenever the voice came from the device — or when nothing
      // played at all, so even a failed fallback is never swallowed.
      if (!hadServerAudio || !played) showTtsNotice()
      if (replyTurnId >= 0) opts.onDoctorReply?.(result.replyText)
      setStatus('listening')
    } catch {
      turns.value = turns.value.filter(turn => turn.id !== parentTurnId)
      connectError.value = 'vad_turn_failed'
      setStatus('listening')
    } finally {
      vadBusy = false
    }
  }

  function playReplyBlob(blob: Blob): Promise<boolean> {
    const url = URL.createObjectURL(blob)
    return playReplyUrl(url, true)
  }

  /** New-contract inline MP3: data URL straight into the audio element path. */
  function playReplyB64(b64: string): Promise<boolean> {
    const trimmed = b64.trim()
    if (!trimmed) return Promise.resolve(false)
    const src = trimmed.startsWith('data:') ? trimmed : `data:audio/mpeg;base64,${trimmed}`
    return playReplyUrl(src)
  }

  function playReplyUrl(url: string, revoke = false): Promise<boolean> {
    return new Promise(resolve => {
      stopReplyAudio()
      const audio = new Audio(url)
      audio.dataset.minnaReply = '1'
      audio.onended = () => {
        if (revoke) URL.revokeObjectURL(url)
        resolve(true)
      }
      audio.onerror = () => {
        if (revoke) URL.revokeObjectURL(url)
        resolve(false)
      }
      audio.play().catch(() => {
        if (revoke) URL.revokeObjectURL(url)
        resolve(false)
      })
    })
  }

  function stopReplyAudio(): void {
    stopRemotePlayback()
    stopSpeechSynthesis()
    // VAD replies go through detached <audio> elements; stop them all.
    document.querySelectorAll('audio[data-minna-reply]').forEach(el => el.remove())
  }

  // --- public controls --------------------------------------------------------

  /** Start the realtime call; returns false when the mic permission is denied. */
  async function start(): Promise<boolean> {
    if (disposed || phase.value !== 'idle') return true
    micDenied.value = false
    const realtimeCapable =
      typeof RTCPeerConnection !== 'undefined' && typeof WebSocket !== 'undefined'
    engine.value = realtimeCapable ? 'realtime' : 'vad'
    if (engine.value === 'vad') return startVad()
    return startRealtime()
  }

  /** Start the VAD loop directly (used after an explicit realtime failure). */
  async function startVad(): Promise<boolean> {
    engine.value = 'vad'
    setStatus('connecting')
    if (!navigator.mediaDevices?.getUserMedia || typeof MediaRecorder === 'undefined') {
      micDenied.value = true
      setStatus('idle')
      return false
    }
    try {
      localStream = await navigator.mediaDevices.getUserMedia({ audio: true })
    } catch {
      localStream = null
      micDenied.value = true
      setStatus('idle')
      return false
    }
    startMeter(localStream)
    setStatus('listening')
    return true
  }

  /** Stop everything and return to the idle stage. */
  function stop(): void {
    disposed = true
    stopVadCapture()
    stopReplyAudio()
    stopMeter()
    cleanupRealtimeHandles()
    clearTtsNotice()
    if (localStream) {
      localStream.getTracks().forEach(track => track.stop())
      localStream = null
    }
    vadSessionId = ''
    vadBusy = false
    vadSpeaking = false
    draft.value = ''
    phase.value = 'idle'
  }

  /** Re-arm after a stop() so the same composable can start again. */
  function rearm(): void {
    disposed = false
    connectError.value = ''
    degradedNotice.value = ''
    draft.value = ''
    // Finalised turns stay on screen: stopping the call is not "clear the
    // transcript" — the page owns the visible history.
  }

  return {
    engine,
    phase,
    active,
    micDenied,
    micLevel,
    draft,
    turns,
    connectError,
    degradedNotice,
    ttsNotice,
    start,
    startVad,
    stop,
    rearm,
    bargeIn,
  }
}
