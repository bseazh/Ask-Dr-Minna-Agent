<script setup lang="ts">
import { onMounted, onUnmounted, ref } from 'vue'
import { createClient } from '@anam-ai/js-sdk'
import type { AnamClient, AgentAudioInputStream } from '@anam-ai/js-sdk'
import type { BaiduXilingAudioEvent } from '../composables/useChat'

// Audio-passthrough render for Anam avatars: the engine relays MiniMax TTS
// PCM over WebSocket (see useChat anam_audio events) and this player feeds
// the chunks to the Anam JS SDK, which renders the lip-synced video stream.
// Mirrors the BaiduXilingPlayer exposed contract (sendAudioEvent/interrupt).
const props = defineProps<{
  sessionToken: string
}>()

const emit = defineEmits<{
  stateChanged: [{ ready: boolean }]
  error: [{ message: string }]
}>()

const ANAM_AUDIO_SAMPLE_RATE = 16000
const videoElementId = `anam-video-${Math.random().toString(36).slice(2)}`

const videoRef = ref<HTMLVideoElement | null>(null)
const ready = ref(false)

let client: AnamClient | null = null
let audioStream: AgentAudioInputStream | null = null
let currentTurnSeq = 0
const pendingAudio: BaiduXilingAudioEvent[] = []

function flushPendingAudio() {
  if (!ready.value || pendingAudio.length === 0) return
  const events = pendingAudio.splice(0)
  for (const event of events) {
    sendAudioEvent(event)
  }
}

function sendAudioEvent(event: BaiduXilingAudioEvent) {
  if (!event.audio) return
  // A newer turn means the previous sequence was cut short (barge-in or a
  // new message); close it so the SDK restarts its chunk numbering cleanly.
  if (currentTurnSeq !== 0 && event.turnSeq > currentTurnSeq) {
    endCurrentSequence()
  }
  if (event.turnSeq > 0) currentTurnSeq = event.turnSeq
  if (!ready.value || !audioStream) {
    pendingAudio.push(event)
    return
  }
  // The relay already base64-encodes PCM, which sendAudioChunk accepts as-is.
  audioStream.sendAudioChunk(event.audio)
  if (event.last) {
    endCurrentSequence()
  }
}

function endCurrentSequence() {
  try {
    audioStream?.endSequence()
  } catch (error) {
    console.warn('[AnamAvatarPlayer] endSequence failed', error)
  }
}

function interrupt() {
  try {
    client?.interruptPersona()
  } catch (error) {
    console.warn('[AnamAvatarPlayer] interruptPersona failed', error)
  }
  endCurrentSequence()
}

// The Anam stream plays out through the <video> element, so output mute is
// just the element's muted flag.
function setOutputMuted(muted: boolean) {
  if (videoRef.value) {
    videoRef.value.muted = muted
  }
}

async function startStreaming() {
  if (!videoRef.value) return
  try {
    client = createClient(props.sessionToken, { disableInputAudio: true })
    // streamToVideoElement resolves once the WebRTC session is live; it looks
    // the element up by id, so the video node must already be in the DOM.
    await client.streamToVideoElement(videoElementId)
    audioStream = client.createAgentAudioInputStream({
      encoding: 'pcm_s16le',
      sampleRate: ANAM_AUDIO_SAMPLE_RATE,
      channels: 1,
    })
    ready.value = true
    emit('stateChanged', { ready: true })
    flushPendingAudio()
  } catch (error) {
    const message = error instanceof Error ? error.message : String(error)
    console.error('[AnamAvatarPlayer] failed to start Anam stream', error)
    emit('error', { message })
  }
}

onMounted(() => {
  void startStreaming()
})

onUnmounted(() => {
  endCurrentSequence()
  const stop = client?.stopStreaming?.()
  if (stop && typeof stop.then === 'function') {
    stop.catch(() => {})
  }
  client = null
  audioStream = null
})

defineExpose({
  sendAudioEvent,
  interrupt,
  setOutputMuted,
  ready,
})
</script>

<template>
  <div class="anam-avatar-player">
    <video
      :id="videoElementId"
      ref="videoRef"
      class="anam-avatar-video"
      autoplay
      playsinline
    />
  </div>
</template>

<style scoped>
.anam-avatar-player {
  width: 100%;
  height: 100%;
  min-height: 0;
  background: #000;
  overflow: hidden;
}

.anam-avatar-video {
  width: 100%;
  height: 100%;
  object-fit: cover;
  display: block;
  background: #000;
}
</style>
