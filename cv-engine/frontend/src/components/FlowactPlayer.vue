<script setup lang="ts">
import { ref, onMounted, onBeforeUnmount } from 'vue'
import RTC, { StreamIndex, type IRTCEngine } from '@volcengine/rtc'
const props = defineProps<{ sessionId: string }>()
const emit = defineEmits<{ ready: [value: boolean] }>()
RTC.setLogConfig({ logLevel: 'none' })
const video = ref<HTMLVideoElement | null>(null)
const status = ref('连接数字人中 / Connecting avatar')
const ready = ref(false)
const busy = ref(false)
const packets = ref(0)
const remaining = ref<number | null>(null)
const reasons: Record<string, string> = {
  TIME_LIMIT_VOICE_FALLBACK: '本次数字人测试时限已到，可重新连接 / Avatar time limit reached; reconnect available',
  INTERRUPTED_VOICE_FALLBACK: '检测到打断，已关闭数字人并恢复纯语音 / Interrupted; voice restored',
  PROVIDER_ERROR: '火山服务异常，已恢复纯语音 / Provider error; voice restored',
  AUDIO_QUEUE_LIMIT: '音频积压，已恢复纯语音 / Audio backlog; voice restored',
  BUSY: '已有数字人连接，请稍后重试 / Avatar busy; retry shortly',
}
let ws: WebSocket | null = null
let engine: IRTCEngine | null = null
let avatarId = ''
let generation = 0
let timer: ReturnType<typeof setInterval> | undefined
let deadline: ReturnType<typeof setTimeout> | undefined
let closing: Promise<void> | null = null
let outputMuted = false
function muteAudio(muted: boolean) {
  outputMuted = muted
  if (engine && avatarId) engine.setPlaybackVolume(avatarId, StreamIndex.STREAM_INDEX_MAIN, muted ? 0 : 100)
}
async function close(reason: string) {
  if (closing) return closing
  generation++; ready.value = false; emit('ready', false)
  closing = (async () => {
    if (timer) clearInterval(timer)
    if (deadline) clearTimeout(deadline)
    const socket = ws; ws = null
    if (socket?.readyState === WebSocket.OPEN) socket.send('end')
    socket?.close()
    const rtc = engine; engine = null
    if (rtc) {
      if (avatarId) rtc.setPlaybackVolume(avatarId, StreamIndex.STREAM_INDEX_MAIN, 0)
      await Promise.race([rtc.leaveRoom().catch(() => {}), new Promise(r => setTimeout(r, 3000))])
      RTC.destroyEngine(rtc)
    }
    if (video.value) video.value.srcObject = null
    busy.value = false; status.value = reason
  })()
  try { await closing } finally { closing = null }
}
async function start() {
  if (busy.value || ws || closing) return
  const attempt = ++generation
  busy.value = true; packets.value = 0; remaining.value = null
  status.value = '连接数字人中 / Connecting avatar'
  const socket = new WebSocket(`${location.protocol === 'https:' ? 'wss:' : 'ws:'}//${location.host}/volc-test/standard`)
  ws = socket
  deadline = setTimeout(() => { void close('数字人超时，继续纯语音 / Avatar timeout; voice continues') }, 60000)
  socket.onopen = () => { if (attempt === generation) socket.send(props.sessionId) }
  socket.onerror = () => { if (attempt === generation) void close('数字人不可用，继续纯语音 / Avatar unavailable; voice continues') }
  socket.onclose = () => { if (attempt === generation) void close('数字人已断开，继续纯语音 / Avatar disconnected; voice continues') }
  socket.onmessage = async event => {
    if (attempt !== generation) return
    try {
      const data = JSON.parse(event.data)
      if (data.type === 'remaining') { remaining.value = data.seconds; return }
      if (data.type === 'audio_progress') { packets.value = data.packets; return }
      if (data.type === 'error') {
        await close(reasons[data.code] || '数字人连接异常，已恢复纯语音 / Avatar connection failed; voice restored'); return
      }
      if (data.type !== 'ready' || engine) return
      const rtc = RTC.createEngine(data.rtc.app_id); engine = rtc; avatarId = data.rtc.avatar_id
      rtc.on(RTC.events.onError, () => { if (attempt === generation) void close('RTC失败，继续纯语音 / RTC failed; voice continues') })
      await rtc.joinRoom(data.rtc.user_token, data.rtc.room_id, { userId: data.rtc.user_id }, { isAutoPublish: false, isAutoSubscribeVideo: true, isAutoSubscribeAudio: true })
      if (attempt !== generation) return
      muteAudio(outputMuted)
      timer = setInterval(() => {
        const track = rtc.getRemoteStreamTrack(avatarId, StreamIndex.STREAM_INDEX_MAIN, 'video')
        if (track && video.value && !video.value.srcObject) {
          video.value.srcObject = new MediaStream([track]); void video.value.play().catch(() => {})
        }
        if (video.value && video.value.videoWidth > 0 && video.value.readyState >= 2 && !ready.value) {
          ready.value = true; busy.value = false; emit('ready', true)
          if (deadline) clearTimeout(deadline)
          status.value = '数字人已连接 · 百炼 ASR → brain → TTS / Standard pipeline connected'
        }
      }, 250)
    } catch { if (attempt === generation) await close('数字人初始化失败，继续纯语音 / Avatar failed; voice continues') }
  }
}
onMounted(start)
onBeforeUnmount(() => { void close('Ended') })
defineExpose({ muteAudio })
</script>
<template>
  <section class="flowact-player">
    <video ref="video" autoplay muted playsinline />
    <div class="notice" role="status">
      <p>{{ status }}</p><p>已发送 TTS 音频包 / TTS packets: {{ packets }}</p>
      <p v-if="ready && remaining !== null">本次数字人剩余 / Avatar time remaining: {{ remaining }} 秒 / s</p>
      <p>试验接入：到时、打断或异常时恢复纯语音，可手动重连。</p>
      <p>Prototype: timeout, interruption or failure restores voice; reconnect manually.</p>
      <button v-if="!ready && !busy" @click="start">重新连接数字人 / Reconnect avatar</button>
    </div>
  </section>
</template>
<style scoped>
.flowact-player{position:relative;flex:1;min-height:0;width:100%;background:#17211e;display:flex;flex-direction:column}.flowact-player video{width:100%;flex:1;min-height:0;object-fit:contain}.notice{padding:12px;color:#eee;font-size:12px;background:#20382e}.notice button{margin-top:6px;padding:8px;background:#476650;border-radius:8px}
</style>
