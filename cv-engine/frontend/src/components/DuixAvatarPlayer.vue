<script setup lang="ts">
import { onMounted, onUnmounted, ref } from 'vue'
import DUIX from 'duix-guiji-light'
import type { DuixSpeakOptions } from 'duix-guiji-light'
import type { DuixSessionConfig } from '../utils/sessionLaunchState'

// Duix (duix.com) H5 SDK player. The SDK renders the avatar and establishes
// its own WebRTC connection inside the container element; this component only
// manages the lifecycle and drives speech with audio URLs produced by the
// backend TTS pipeline (vendor limitation: no PCM streaming input).

const props = defineProps<{
  config: DuixSessionConfig
}>()

const emit = defineEmits<{
  stateChanged: [{ ready: boolean }]
  speakStarted: []
  speakEnded: []
  sessionUuid: [{ uuid: string }]
  duixError: [{ code?: string | number; message?: string }]
}>()

type DuixInstance = InstanceType<typeof DUIX>

// Keep the SDK instance outside Vue reactivity (vendor requirement).
let duix: DuixInstance | null = null

const containerLabel = '.duix-remote-container'
const ready = ref(false)
const loadProgress = ref(0)
const errorMessage = ref('')
const needsUserGesture = ref(false)
const starting = ref(false)

function normalizeErrorPayload(data: unknown): { code?: string | number; message?: string } {
  if (data && typeof data === 'object') {
    const payload = data as Record<string, unknown>
    return {
      code: (payload.code as string | number | undefined) ?? undefined,
      message: typeof payload.message === 'string' ? payload.message : undefined,
    }
  }
  return {}
}

function describeError(code?: string | number, message?: string): string {
  const detail = message ? `: ${message}` : ''
  return `duix error ${code ?? 'unknown'}${detail}`
}

function handleSdkError(data: unknown) {
  const { code, message } = normalizeErrorPayload(data)
  // 4009 = browser blocked autoplay; recoverable with a user gesture.
  if (String(code) === '4009') {
    needsUserGesture.value = true
    return
  }
  errorMessage.value = describeError(code, message)
  emit('duixError', { code, message })
}

async function startSession() {
  if (!duix || starting.value || ready.value) return
  starting.value = true
  needsUserGesture.value = false
  try {
    const result = await duix.start({ muted: true, openAsr: false, enableLLM: 0, wipeGreen: false })
    if (result && typeof result === 'object') {
      const uuid = (result.data?.uuid ?? result.data?.sessionId ?? result.data?.session_id) as unknown
      if (typeof uuid === 'string' && uuid) {
        emit('sessionUuid', { uuid })
      }
    }
  } catch (err) {
    errorMessage.value = describeError('4001', err instanceof Error ? err.message : String(err))
    emit('duixError', { code: '4001' })
  } finally {
    starting.value = false
  }
}

function handleResume() {
  needsUserGesture.value = false
  duix?.resume()
  duix?.setVideoMuted(false)
}

function handleSpeakEvent(data: unknown, started: boolean) {
  if (started) {
    emit('speakStarted')
  } else {
    emit('speakEnded')
  }
  void data
}

onMounted(() => {
  duix = new DUIX() as DuixInstance
  duix.on('initialSuccess', () => {
    void startSession()
  })
  duix.on('progress', (value: unknown) => {
    if (typeof value === 'number') loadProgress.value = value
  })
  duix.on('show', () => {
    ready.value = true
    loadProgress.value = 100
    emit('stateChanged', { ready: true })
    duix?.setVideoMuted(false)
  })
  duix.on('speakStart', (data: unknown) => handleSpeakEvent(data, true))
  duix.on('speakEnd', (data: unknown) => handleSpeakEvent(data, false))
  duix.on('error', (data: unknown) => handleSdkError(data))
  duix.on('bye', () => {
    ready.value = false
    emit('stateChanged', { ready: false })
  })

  void duix
    .init({
      sign: props.config.sign,
      containerLable: containerLabel,
      conversationId: props.config.conversation_id,
      platform: props.config.platform || 'duix.com',
    })
    .catch((err: unknown) => {
      errorMessage.value = describeError('init', err instanceof Error ? err.message : String(err))
      emit('duixError', { code: 'init' })
    })
})

onUnmounted(() => {
  try {
    duix?.stop()
  } catch {
    // SDK may already be torn down during page unload.
  }
  duix = null
})

async function speak(event: { audioUrl?: string; content?: string; interrupt?: boolean }) {
  if (!duix) return
  const options: DuixSpeakOptions = {
    content: event.content ?? '',
    interrupt: event.interrupt ?? true,
  }
  if (event.audioUrl) {
    options.audio = event.audioUrl
  }
  try {
    await duix.speak(options)
  } catch (err) {
    errorMessage.value = describeError('speak', err instanceof Error ? err.message : String(err))
  }
}

function speakText(content: string, interrupt = true) {
  void speak({ content, interrupt })
}

function breakSpeech() {
  duix?.break()
}

function stopSession() {
  try {
    duix?.stop()
  } catch {
    // best-effort
  }
}

defineExpose({ speak, speakText, breakSpeech, stopSession })
</script>

<template>
  <div class="duix-player">
    <div class="duix-remote-container" />

    <div v-if="!ready && !errorMessage" class="duix-overlay">
      <template v-if="needsUserGesture">
        <button class="duix-gesture-btn" type="button" @click="handleResume">
          ▶ {{ $t('session.duixTapToStart') }}
        </button>
      </template>
      <template v-else>
        <div class="duix-spinner" />
        <div class="duix-status">{{ $t('session.duixJoining') }} {{ loadProgress > 0 ? `${loadProgress}%` : '' }}</div>
      </template>
    </div>

    <div v-if="errorMessage" class="duix-overlay duix-error">
      <div class="duix-status">{{ $t('session.duixConnectionError') }}</div>
      <div class="duix-error-detail">{{ errorMessage }}</div>
    </div>
  </div>
</template>

<style scoped>
.duix-player {
  position: relative;
  width: 100%;
  height: 100%;
  min-height: 0;
  background: #000;
  overflow: hidden;
}

.duix-remote-container {
  width: 100%;
  height: 100%;
}

.duix-remote-container :deep(video) {
  width: 100%;
  height: 100%;
  object-fit: contain;
}

.duix-overlay {
  position: absolute;
  inset: 0;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 12px;
  background: rgba(0, 0, 0, 0.55);
  color: #fff;
}

.duix-spinner {
  width: 34px;
  height: 34px;
  border: 3px solid rgba(255, 255, 255, 0.25);
  border-top-color: #fff;
  border-radius: 50%;
  animation: duix-spin 0.9s linear infinite;
}

@keyframes duix-spin {
  to {
    transform: rotate(360deg);
  }
}

.duix-status {
  font-size: 14px;
}

.duix-gesture-btn {
  padding: 10px 22px;
  font-size: 15px;
  border-radius: 999px;
  border: 0;
  background: #2f7bf6;
  color: #fff;
  cursor: pointer;
}

.duix-error .duix-error-detail {
  font-size: 12px;
  color: #ffb4b4;
  max-width: 80%;
  word-break: break-all;
}
</style>
