import { computed, ref } from 'vue'
import {
  ConnectionState,
  Room,
  RoomEvent,
  Track,
  type RemoteAudioTrack,
  type RemoteVideoTrack,
} from 'livekit-client'
import { createSession, deleteSession, getCharacters } from '../services/api'
import { parseEngineKnowledgeEvent, type ChatKnowledgeCitation } from '../services/knowledge'
import type { VoiceLanguage } from '../constants/voiceLanguages'

/**
 * Wave 12 (Spec 17 FE-1): the ONLY voice engine on the free L2 page.
 *
 * A cv-engine pure-audio session (`avatar_enabled: false`, created without the
 * parent identity so the minute-ledger hooks stay silent) is minted with
 * `audio_only: true` + `streaming_mode: 'livekit'`. The browser joins the
 * LiveKit room through `livekit-client` with the returned `livekit_url` +
 * `livekit_token`, publishes the parent's microphone (echo cancellation,
 * noise suppression and auto gain control all on) and plays the Dr Minna
 * MiniMax clone voice back through a subscribed remote audio track attached
 * to an `<audio autoplay playsinline>` element.
 *
 * Subtitles and the conversation state still ride the engine WebSocket
 * (`/ws/chat/{sessionId}`): `transcript` events stream the ASR draft and the
 * doctor reply, `avatar_status` maps to listening/thinking/speaking, and an
 * `interrupt` message (plus the room's full-duplex server VAD) barges in.
 *
 * There is deliberately NO fallback: a refused microphone, an unreachable
 * LiveKit room or a dropped network surfaces a typed failure the page renders
 * as a gentle retry card — never a silent downgrade to browser speech.
 */

export type LiveKitVoicePhase =
  | 'idle' // not talking yet
  | 'connecting' // mic + session + room handshake in flight
  | 'listening' // mic live, waiting for the parent
  | 'thinking' // server is transcribing / reasoning
  | 'speaking' // the clone voice is playing (barging in is allowed)
  | 'error' // the call failed; the page shows the retry card

export type LiveKitVoiceFailure =
  | 'mic_denied' // getUserMedia refused or no capture device
  | 'session_unavailable' // engine session / LiveKit room not provisioned
  | 'room_connect_failed' // the LiveKit room handshake failed or timed out
  | 'network_lost' // the room dropped mid-call
  | 'internal' // unexpected engine error event

export interface LiveKitTurn {
  id: number
  role: 'parent' | 'doctor'
  text: string
  final: boolean
  /** Wave 14 (Spec 18): knowledge references behind this reply, if any. */
  citations?: ChatKnowledgeCitation[]
}

export interface LiveKitVoiceOptions {
  /** Fired when the server pipeline finalised a parent utterance. */
  onParentUtterance?: (text: string) => void
  /** Fired for each finalised doctor reply sentence. */
  onDoctorReply?: (text: string) => void
  /** Room handshake timeout (ms) before the failure card. */
  connectTimeoutMs?: number
}

const DEFAULT_CONNECT_TIMEOUT_MS = 15_000

export function useLiveKitVoice(options: LiveKitVoiceOptions = {}) {
  const phase = ref<LiveKitVoicePhase>('idle')
  const failure = ref<LiveKitVoiceFailure | ''>('')
  const active = computed(() => phase.value !== 'idle' && phase.value !== 'error')
  /** Live (draft) ASR text straight from the transcript stream. */
  const draft = ref('')
  const turns = ref<LiveKitTurn[]>([])
  /** Mic RMS 0-1 for the animated voice orb. */
  const micLevel = ref(0)
  /** True while the parent muted their own mic in the room. */
  const micMuted = ref(false)
  /**
   * The agent's remote audio track, exposed raw so the avatar stage can tap
   * it (WebAudio) and feed the digital-human renderer instead of — or on top
   * of — plain playback (FR-026: 声音由浏览器喂给百度数字人).
   */
  /** True while the room is reconnecting after a network hiccup. */
  const reconnecting = ref(false)
  /** Autoplay policy blocked the remote audio; one tap resumes playback. */
  const playbackBlocked = ref(false)
  /** True once a server-side avatar (e.g. Anam SFU) publishes a video track. */
  const remoteVideoActive = ref(false)
  const softError = ref('')
  /**
   * Wave 14 (Spec 18): true while the pipeline reports the knowledge-base
   * search stage (`kb_status` searching) — the page shows the calm
   * "正在查阅周博士资料" line in the transcript area, never a technical log.
   */
  const kbSearching = ref(false)

  let turnId = 0
  let room: Room | null = null
  let ws: WebSocket | null = null
  let engineSessionId = ''
  let localStream: MediaStream | null = null
  let localMicTrack: MediaStreamTrack | null = null
  let remoteAudioEl: HTMLAudioElement | null = null
  let remoteVideoEl: HTMLVideoElement | null = null
  let remoteVideoTrack: RemoteVideoTrack | null = null
  let connectTimer: ReturnType<typeof setTimeout> | null = null
  let disposed = false
  let ownsEngineSession = true
  /** Deliberate stop: a room disconnect is then expected, not a network loss. */
  let stopping = false
  /** The current spoken reply accumulates into ONE bubble until silence. */
  let doctorReplyOpen = false
  /**
   * Wave 14: `citations` events arrive BEFORE the first reply transcript, so
   * they park here until the doctor bubble opens (or land on the bubble that
   * is already open).
   */
  let pendingCitations: ChatKnowledgeCitation[] | null = null

  // --- mic metering (voice orb only; barge-in is the server's full-duplex VAD)
  let audioCtx: AudioContext | null = null
  let analyser: AnalyserNode | null = null
  let meterRaf = 0
  let levelBuf: Uint8Array<ArrayBuffer> | null = null

  function setStatus(next: LiveKitVoicePhase): void {
    phase.value = next
  }

  function pushTurn(role: 'parent' | 'doctor', text: string, final: boolean): LiveKitTurn {
    turnId += 1
    const turn: LiveKitTurn = { id: turnId, role, text, final }
    if (role === 'doctor') attachPendingCitations(turn)
    turns.value.push(turn)
    return turn
  }

  /** Hand parked citations to this doctor turn (once, never overwritten). */
  function attachPendingCitations(turn: LiveKitTurn): void {
    if (pendingCitations?.length && !turn.citations) {
      turn.citations = pendingCitations
    }
    pendingCitations = null
  }

  /** Silence after a reply: seal the accumulated doctor bubble. */
  function closeDoctorReply(): void {
    doctorReplyOpen = false
    const last = turns.value[turns.value.length - 1]
    if (last && last.role === 'doctor') last.final = true
  }

  // --- remote audio element ----------------------------------------------------

  function setRemoteAudioElement(el: HTMLAudioElement | null): void {
    remoteAudioEl = el
  }

  function setRemoteVideoElement(el: HTMLVideoElement | null): void {
    if (remoteVideoTrack && remoteVideoEl && remoteVideoEl !== el) {
      try {
        remoteVideoTrack.detach(remoteVideoEl)
      } catch {
        // already detached
      }
    }
    remoteVideoEl = el
    if (remoteVideoTrack && remoteVideoEl) {
      remoteVideoTrack.attach(remoteVideoEl)
      void remoteVideoEl.play().catch(() => {})
    }
  }

  function attachRemoteVideoTrack(track: RemoteVideoTrack): void {
    remoteVideoTrack = track
    if (remoteVideoEl) {
      track.attach(remoteVideoEl)
      void remoteVideoEl.play().catch(() => {})
    }
    remoteVideoActive.value = true
  }

  function detachRemoteVideoTrack(track?: RemoteVideoTrack): void {
    const target = track ?? remoteVideoTrack
    if (target) {
      try {
        if (remoteVideoEl) target.detach(remoteVideoEl)
        else target.detach()
      } catch {
        // already detached
      }
    }
    if (!track || track === remoteVideoTrack) {
      remoteVideoTrack = null
      remoteVideoActive.value = false
    }
  }

  function attachRemoteTrack(track: RemoteAudioTrack): void {
    if (!remoteAudioEl) {
      remoteAudioEl = document.createElement('audio')
      remoteAudioEl.autoplay = true
      // playsinline keeps iOS Safari from hijacking the page into fullscreen.
      remoteAudioEl.setAttribute('playsinline', '')
    }
    const keepSilent = remoteAudioEl.dataset.silent === '1'
    // attach() wires srcObject and starts playback; Safari / iOS allow it
    // because the call itself started from a tap (sticky user activation).
    // livekit-client's track.attach() may reset muted/volume on the element,
    // so re-assert silence whenever the avatar stage owns audible playback.
    playbackBlocked.value = false
    track.attach(remoteAudioEl)
    if (keepSilent) {
      remoteAudioEl.muted = true
      remoteAudioEl.volume = 0
    }
    remoteAudioEl.play().catch(() => {
      // Autoplay policy refused: surface the tap-to-resume hint, the call
      // itself stays alive.
      playbackBlocked.value = true
    })
  }

  /** One-tap resume for a blocked autoplay (Safari / mobile). */
  function resumePlayback(): void {
    playbackBlocked.value = false
    void remoteAudioEl?.play().catch(() => {
      playbackBlocked.value = true
    })
  }

  function pauseRemotePlayback(): void {
    if (remoteAudioEl && !remoteAudioEl.paused) remoteAudioEl.pause()
  }

  // --- mic meter ---------------------------------------------------------------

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

  // --- engine WebSocket (subtitles / status / interrupt) ------------------------

  function wsUrl(sessionId: string): string {
    const proto = window.location.protocol === 'https:' ? 'wss' : 'ws'
    return `${proto}://${window.location.host}/ws/chat/${sessionId}`
  }

  function wsSend(payload: Record<string, unknown>): void {
    if (ws && ws.readyState === WebSocket.OPEN) {
      try {
        ws.send(JSON.stringify(payload))
      } catch {
        // The socket died mid-send; the connection watcher handles the rest.
      }
    }
  }

  function handleServerEvent(data: Record<string, unknown>): void {
    const type = data.type as string | undefined
    // Wave 14 (Spec 18 BE-3): knowledge metadata rides dedicated kb_status /
    // citations events. It is parsed through the shared defensive pass and
    // NEVER reaches the transcript text.
    if (type === 'kb_status' || type === 'citations') {
      const event = parseEngineKnowledgeEvent(data)
      if (!event) return
      if (event.stage === 'searching') {
        kbSearching.value = true
        pendingCitations = null
        return
      }
      kbSearching.value = false
      pendingCitations = event.citations.length ? event.citations : null
      const last = turns.value[turns.value.length - 1]
      if (last && last.role === 'doctor') attachPendingCitations(last)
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
          options.onParentUtterance?.(text)
        } else {
          draft.value = text
        }
      } else {
        // One spoken reply = one bubble: consecutive final sentences append to
        // the open doctor bubble until the room goes quiet again.
        const last = turns.value[turns.value.length - 1]
        if (doctorReplyOpen && last && last.role === 'doctor') {
          last.text += text
        } else {
          pushTurn('doctor', text, false)
          doctorReplyOpen = true
        }
        if (isFinal) options.onDoctorReply?.(text)
      }
      return
    }
    if (type === 'avatar_status') {
      const status = String(data.status ?? '')
      if (status === 'processing') {
        setStatus('thinking')
      } else if (status === 'speaking') {
        // Speaking means the knowledge stage is long done; drop the hint.
        kbSearching.value = false
        setStatus('speaking')
        // Resume the element if a previous barge-in paused it.
        if (remoteAudioEl && remoteAudioEl.paused && !playbackBlocked.value) {
          void remoteAudioEl.play().catch(() => {})
        }
      } else if (status === 'idle') {
        closeDoctorReply()
        kbSearching.value = false
        setStatus('listening')
      }
      return
    }
    if (type === 'error') {
      // Pipeline-level failures (brain warming up, TTS hiccup) keep the call
      // alive: a soft notice, never a silent failure.
      softError.value = String(data.message ?? 'engine_error')
    }
  }

  function connectWs(sessionId: string): Promise<void> {
    return new Promise(resolve => {
      if (typeof WebSocket === 'undefined') {
        resolve()
        return
      }
      const socket = new WebSocket(wsUrl(sessionId))
      const openFallback = setTimeout(resolve, 3_000)
      socket.onopen = () => {
        clearTimeout(openFallback)
        resolve()
      }
      socket.onmessage = event => {
        try {
          handleServerEvent(JSON.parse(event.data as string) as Record<string, unknown>)
        } catch {
          // Non-JSON frame: ignore.
        }
      }
      socket.onerror = () => {
        // Subtitles only; audio rides LiveKit, so this never kills the call.
      }
      socket.onclose = () => {
        // The room owns the conversation lifetime; a closed subtitle socket
        // while the room is still up stays silent.
      }
      ws = socket
    })
  }

  // --- room wiring ---------------------------------------------------------------

  function wireRoom(nextRoom: Room): void {
    nextRoom.on(RoomEvent.TrackSubscribed, track => {
      if (track.kind === Track.Kind.Audio) {
        attachRemoteTrack(track as RemoteAudioTrack)
      } else if (track.kind === Track.Kind.Video) {
        attachRemoteVideoTrack(track as RemoteVideoTrack)
      }
    })
    nextRoom.on(RoomEvent.TrackUnsubscribed, track => {
      if (track.kind === Track.Kind.Video) {
        detachRemoteVideoTrack(track as RemoteVideoTrack)
      }
    })
    nextRoom.on(RoomEvent.ConnectionStateChanged, state => {
      if (state === ConnectionState.Reconnecting || state === ConnectionState.SignalReconnecting) {
        reconnecting.value = true
      } else if (state === ConnectionState.Connected) {
        reconnecting.value = false
        clearConnectTimer()
      } else if (state === ConnectionState.Disconnected) {
        reconnecting.value = false
        if (!stopping && !disposed && phase.value !== 'idle') {
          failWith('network_lost')
        }
      }
    })
    nextRoom.on(RoomEvent.MediaDevicesError, () => {
      if (!stopping && !disposed) failWith('mic_denied')
    })
  }

  function clearConnectTimer(): void {
    if (connectTimer) {
      clearTimeout(connectTimer)
      connectTimer = null
    }
  }

  function failWith(kind: LiveKitVoiceFailure): void {
    if (disposed || stopping) return
    clearConnectTimer()
    failure.value = kind
    setStatus('error')
    teardownHandles()
  }

  // --- character lookup (pure-voice session, no avatar room) ---------------------

  async function findPureVoiceCharacterId(): Promise<string> {
    try {
      const characters = await getCharacters()
      const pureVoice =
        characters.find(c => c.avatar_backend === 'local_image') ??
        characters.find(c => c.avatar_backend !== 'baidu_xiling')
      return pureVoice?.id ?? ''
    } catch {
      return ''
    }
  }

  // --- public controls -------------------------------------------------------------

  /**
   * Start the LiveKit voice call. Returns false when the call could not be
   * established; `failure` then says which retry card to render. There is no
   * fallback engine by design (Spec 17: never a silent downgrade).
   */
  async function start(
    language: VoiceLanguage,
    conversationId?: string,
    existing?: { sessionId: string; livekitUrl: string; livekitToken: string; skipWs?: boolean },
  ): Promise<boolean> {
    if (disposed) rearm()
    if (phase.value !== 'idle' && phase.value !== 'error') return true
    disposed = false
    stopping = false
    failure.value = ''
    softError.value = ''
    draft.value = ''
    reconnecting.value = false
    playbackBlocked.value = false
    setStatus('connecting')

    // Mic first: a refused permission must surface the guidance card instead
    // of a half-open room. Echo cancellation + noise suppression + AGC all on
    // (Spec 17 FE-1).
    if (!navigator.mediaDevices?.getUserMedia) {
      failWith('mic_denied')
      return false
    }
    try {
      localStream = await navigator.mediaDevices.getUserMedia({
        audio: {
          echoCancellation: true,
          noiseSuppression: true,
          autoGainControl: true,
        },
      })
    } catch {
      localStream = null
      failWith('mic_denied')
      return false
    }
    startMeter(localStream)

    let livekitUrl = ''
    let livekitToken = ''
    if (existing?.sessionId && existing.livekitUrl && existing.livekitToken) {
      ownsEngineSession = false
      engineSessionId = existing.sessionId
      livekitUrl = existing.livekitUrl
      livekitToken = existing.livekitToken
    } else {
      ownsEngineSession = true
      const characterId = await findPureVoiceCharacterId()
      try {
        // Pure-audio LiveKit session, no parent identity on purpose: the
        // minna-core minute-ledger hooks stay silent and the call stays free.
        const session = await createSession(
          characterId,
          'standard',
          language,
          undefined,
          undefined,
          undefined,
          { audioOnly: true, streamingMode: 'livekit', conversationId },
        )
        engineSessionId = session.session_id
        livekitUrl = session.livekit_url ?? ''
        livekitToken = session.livekit_token ?? ''
      } catch {
        failWith('session_unavailable')
        return false
      }
    }
    if (!livekitUrl || !livekitToken) {
      // The engine answered without a room: treat it as "LiveKit not ready".
      failWith('session_unavailable')
      return false
    }

    const nextRoom = new Room()
    room = nextRoom
    wireRoom(nextRoom)
    clearConnectTimer()
    connectTimer = setTimeout(() => {
      if (phase.value === 'connecting') failWith('room_connect_failed')
    }, options.connectTimeoutMs ?? DEFAULT_CONNECT_TIMEOUT_MS)

    try {
      await nextRoom.connect(livekitUrl, livekitToken)
    } catch {
      failWith('room_connect_failed')
      return false
    }

    // Publish the captured mic track into the room with explicit Microphone
    // source: livekit-agents RoomIO ignores audio tracks whose source is UNKNOWN.
    try {
      for (const track of localStream.getAudioTracks()) {
        await nextRoom.localParticipant.publishTrack(track, {
          source: Track.Source.Microphone,
        })
        localMicTrack = track
        micMuted.value = false
      }
    } catch {
      failWith('room_connect_failed')
      return false
    }

    clearConnectTimer()
    setStatus('listening')
    if (!existing?.skipWs) {
      await connectWs(engineSessionId)
      // Ask the engine to start the proactive greeting now that audio is up.
      wsSend({ type: 'client_media_ready' })
    }
    return true
  }

  /** Toggle the parent's own mic without leaving the room. */
  function toggleMicMuted(): void {
    if (!localMicTrack) return
    localMicTrack.enabled = !localMicTrack.enabled
    micMuted.value = !localMicTrack.enabled
  }

  /** Manual barge-in: stop the doctor mid-sentence and listen again. */
  function bargeIn(): void {
    pauseRemotePlayback()
    wsSend({ type: 'interrupt' })
    closeDoctorReply()
    if (active.value) setStatus('listening')
  }

  /** Typed input rides the same engine session over the subtitle socket. */
  function sendTextInput(text: string): void {
    wsSend({ type: 'text_input', text })
  }

  /** Drop every accumulated subtitle turn + draft (post-report restart). */
  function clearTranscript(): void {
    turns.value = []
    draft.value = ''
    kbSearching.value = false
    pendingCitations = null
  }

  function teardownHandles(): void {
    clearConnectTimer()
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
    if (room) {
      try {
        room.disconnect()
      } catch {
        // already disconnected
      }
      room = null
    }
    if (remoteAudioEl) {
      remoteAudioEl.pause()
      remoteAudioEl.srcObject = null
    }
    detachRemoteVideoTrack()
    if (remoteVideoEl) {
      remoteVideoEl.pause()
      remoteVideoEl.srcObject = null
    }
    stopMeter()
    if (localStream) {
      localStream.getTracks().forEach(track => track.stop())
      localStream = null
    }
    // The engine session is a pure-audio cv-engine room; drop it so the
    // orchestrator's idle reaper does not hold the slot.
    if (engineSessionId) {
      const stale = engineSessionId
      engineSessionId = ''
      if (ownsEngineSession) {
        void deleteSession(stale).catch(() => {})
      }
      ownsEngineSession = true
    }
  }

  /** Deliberate stop: the page still owns finishSession() for the ledger row. */
  function stop(): void {
    stopping = true
    draft.value = ''
    doctorReplyOpen = false
    reconnecting.value = false
    playbackBlocked.value = false
    softError.value = ''
    kbSearching.value = false
    pendingCitations = null
    teardownHandles()
    phase.value = 'idle'
    stopping = false
  }

  /** Re-arm after an error so the same composable can start again. */
  function rearm(): void {
    disposed = false
    stopping = false
    failure.value = ''
    softError.value = ''
    reconnecting.value = false
    playbackBlocked.value = false
    phase.value = 'idle'
  }

  return {
    phase,
    active,
    failure,
    micLevel,
    draft,
    turns,
    reconnecting,
    playbackBlocked,
    softError,
    kbSearching,
    start,
    stop,
    rearm,
    bargeIn,
    sendTextInput,
    clearTranscript,
    setRemoteAudioElement,
    setRemoteVideoElement,
    remoteVideoActive,
    micMuted,
    toggleMicMuted,
    resumePlayback,
  }
}
