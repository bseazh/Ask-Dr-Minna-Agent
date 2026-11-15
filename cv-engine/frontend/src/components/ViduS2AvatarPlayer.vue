<script setup lang="ts">
// Vidu S2-Avatar player: subscribes to the managed RTC channel where the
// Vidu render service pushes the talking avatar. Unlike Vidu S1 this player
// is subscribe-only — the backend drives the avatar by pushing TTS audio to
// the component stream WebSocket, and user voice input is captured by the
// regular CyberVerse ASR pipeline.
import { onMounted, onUnmounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import artcSdk from 'aliyun-rtc-sdk'
import type { ViduS2SessionConfig } from '../utils/sessionLaunchState'

type PlayerStatus = 'joining' | 'waiting' | 'ready' | 'error'

interface ViduS2PlayerState {
  rtcReady: boolean
  streamReady: boolean
  audioReady: boolean
  autoplayBlocked: boolean
  remoteSpeechDetected: boolean
}

const props = defineProps<{ config: ViduS2SessionConfig }>()
const emit = defineEmits<{
  stateChanged: [state: ViduS2PlayerState]
  rtcReady: []
  rtcFailed: [payload: { message: string }]
  renderError: [payload: { message: string }]
}>()

const { t } = useI18n()
const artc: any = artcSdk
const containerRef = ref<HTMLDivElement | null>(null)
const status = ref<PlayerStatus>('joining')
const errorMessage = ref('')
const state = ref<ViduS2PlayerState>({
  rtcReady: false,
  streamReady: false,
  audioReady: false,
  autoplayBlocked: false,
  remoteSpeechDetected: false,
})

let engine: any = null
let joining = false
const remoteVideos = new Map<string, HTMLVideoElement>()

function publishState() {
  emit('stateChanged', { ...state.value })
}

function errorText(error: unknown): string {
  return error instanceof Error ? error.message : t('session.viduS2ConnectionError')
}

function attachRemoteVideo(uid: string) {
  if (!engine || remoteVideos.has(uid)) return
  const video = document.createElement('video')
  video.autoplay = true
  video.muted = true
  video.setAttribute('playsinline', 'true')
  video.setAttribute('webkit-playsinline', 'true')
  video.className = 'vidu-s2-video'
  video.dataset.testid = 'vidu-s2-video'
  containerRef.value?.appendChild(video)
  remoteVideos.set(uid, video)
  engine.setRemoteViewConfig(video, uid, 1)
}

function detachRemoteVideo(uid: string) {
  const video = remoteVideos.get(uid)
  if (!video) return
  try { engine?.setRemoteViewConfig(null, uid, 1) } catch {}
  try { video.pause() } catch {}
  video.remove()
  remoteVideos.delete(uid)
}

function cleanup() {
  for (const uid of [...remoteVideos.keys()]) detachRemoteVideo(uid)
  const activeEngine = engine
  engine = null
  joining = false
  if (activeEngine) {
    try { activeEngine.leaveChannel() } catch {}
    try { activeEngine.destroy() } catch {}
  }
  state.value = {
    rtcReady: false,
    streamReady: false,
    audioReady: false,
    autoplayBlocked: false,
    remoteSpeechDetected: false,
  }
  publishState()
}

async function join() {
  if (joining || engine) return
  joining = true
  status.value = 'joining'
  errorMessage.value = ''
  try {
    const { app_id: appID, channel_id: channelID, user_id: userID, token, token_expire_at: tokenExpireAt } = props.config
    if (!appID || !channelID || !userID || !token || !Number.isFinite(tokenExpireAt)) {
      throw new Error(t('session.viduS2CredentialsIncomplete'))
    }
    if (tokenExpireAt <= Math.floor(Date.now() / 1000)) {
      throw new Error(t('session.viduS2CredentialsExpired'))
    }
    const support = await artc.isSupported('recvonly')
    if (!support?.support) throw new Error(t('session.viduS2WebRTCUnsupported'))

    engine = artc.getInstance()
    try { artc.setLogLevel(0) } catch {}
    engine.on('videoSubscribeStateChanged', (uid: string, _oldState: number, newState: number) => {
      if (newState === 3) {
        attachRemoteVideo(uid)
        status.value = 'ready'
        state.value.streamReady = true
      } else if (newState === 1) {
        detachRemoteVideo(uid)
        state.value.streamReady = remoteVideos.size > 0
      }
      publishState()
    })
    engine.on('audioSubscribeStateChanged', (_uid: string, _oldState: number, newState: number) => {
      state.value.audioReady = newState === 3
      publishState()
    })
    const markAutoplayBlocked = () => {
      state.value.autoplayBlocked = true
      publishState()
    }
    engine.on('remoteAudioAutoPlayFail', markAutoplayBlocked)
    engine.on('remoteAudioPlayError', markAutoplayBlocked)
    engine.on('audioVolume', (speakers: Array<{ userId?: string; volume?: number }>) => {
      if (speakers.some(speaker => Boolean(speaker.userId) && Number(speaker.volume) > 0)) {
        state.value.remoteSpeechDetected = true
        publishState()
      }
    })
    engine.on('bye', () => {
      if (!engine) return
      const message = t('session.viduS2Disconnected')
      errorMessage.value = message
      status.value = 'error'
      state.value.rtcReady = false
      publishState()
      emit('renderError', { message })
    })

    engine.setChannelProfile('interactive_live')
    await engine.setClientRole('interactive')
    engine.setDefaultSubscribeAllRemoteAudioStreams(true)
    engine.setDefaultSubscribeAllRemoteVideoStreams(true)
    engine.muteAllRemoteAudioPlaying(false)
    engine.enableAudioVolumeIndication(300)
    // Subscribe-only: the avatar audio is produced by our backend TTS.
    await engine.publishLocalAudioStream(false)
    engine.muteLocalMic(true)
    await engine.publishLocalVideoStream(false)
    await engine.enableLocalVideo(false)
    status.value = 'waiting'
    await engine.joinChannel(token, userID)
    state.value.rtcReady = true
    publishState()
    emit('rtcReady')
  } catch (error) {
    const message = errorText(error)
    cleanup()
    errorMessage.value = message
    status.value = 'error'
    emit('rtcFailed', { message })
  } finally {
    joining = false
  }
}

function muteAudio(muted: boolean) {
  if (!engine) return
  engine.muteAllRemoteAudioPlaying(muted)
  if (!muted) state.value.autoplayBlocked = false
  publishState()
}

function disconnect() {
  cleanup()
}

defineExpose({ muteAudio, disconnect })

onMounted(() => void join())
onUnmounted(cleanup)
</script>

<template>
  <div
    class="vidu-s2-player"
    data-testid="vidu-s2-container"
    :data-rtc-ready="state.rtcReady"
    :data-stream-ready="state.streamReady"
    :data-audio-ready="state.audioReady"
    :data-remote-speech="state.remoteSpeechDetected"
  >
    <div ref="containerRef" class="vidu-s2-media" />
    <div v-if="status !== 'ready'" class="vidu-s2-status" :class="{ error: status === 'error' }" data-testid="vidu-s2-status">
      <span v-if="status === 'joining'">{{ t('session.viduS2Joining') }}</span>
      <span v-else-if="status === 'waiting'">{{ t('session.viduS2Generating') }}</span>
      <span v-else>{{ errorMessage || t('session.viduS2ConnectionError') }}</span>
    </div>
    <button
      v-if="status === 'ready'"
      type="button"
      class="vidu-s2-audio-status"
      :disabled="!state.autoplayBlocked"
      data-testid="vidu-s2-audio-status"
      @click="muteAudio(false)"
    >
      {{ state.autoplayBlocked
        ? t('session.viduEnableAudio')
        : state.remoteSpeechDetected
          ? t('session.viduSpeechReceived')
          : state.audioReady
            ? t('session.viduAudioReady')
            : t('session.viduAudioWaiting') }}
    </button>
  </div>
</template>

<style scoped>
.vidu-s2-player,
.vidu-s2-media {
  position: relative;
  width: 100%;
  height: 100%;
  min-height: 0;
  overflow: hidden;
  background: #000;
}

.vidu-s2-status {
  position: absolute;
  inset: 0;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 24px;
  background: linear-gradient(135deg, #172554, #05070a);
  color: #e5e7eb;
  text-align: center;
}

.vidu-s2-status.error {
  color: #fca5a5;
}

.vidu-s2-audio-status {
  position: absolute;
  top: 20px;
  right: 20px;
  z-index: 5;
  border-radius: 999px;
  background: rgb(0 0 0 / 65%);
  padding: 6px 10px;
  color: #f3f4f6;
  font-size: 12px;
}

.vidu-s2-audio-status:disabled {
  cursor: default;
}

:deep(.vidu-s2-video) {
  width: 100%;
  height: 100%;
  object-fit: contain;
}
</style>
