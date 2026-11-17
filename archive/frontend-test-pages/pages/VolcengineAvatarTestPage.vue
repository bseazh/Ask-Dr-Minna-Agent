<script setup lang="ts">
import { ref, onBeforeUnmount } from 'vue'
import RTC, { StreamIndex, type IRTCEngine } from '@volcengine/rtc'
import workletUrl from '../embed/volcengine/pcm-worklet.js?url'

RTC.setLogConfig({ logLevel: 'none' })
const player = ref<HTMLVideoElement | null>(null)
const state = ref('idle')
const message = ref('尚未连接 / Not connected')
const mic = ref(false)
const frame = ref(false)
const audioBlocked = ref(false)
const audioPackets = ref(0)
const seconds = ref(0)
let socket: WebSocket | null = null
let engine: IRTCEngine | null = null
let stream: MediaStream | null = null
let context: AudioContext | null = null
let capture: AudioWorkletNode | null = null
let timer: ReturnType<typeof setInterval> | undefined
let timeout: ReturnType<typeof setTimeout> | undefined
let generation = 0
let stopping: Promise<void> | null = null
let micPending = false

async function stopMic() {
  mic.value = false
  capture?.disconnect(); capture = null
  stream?.getTracks().forEach(t => t.stop()); stream = null
  const old = context; context = null
  await old?.close().catch(() => {})
}
async function end(reason = '已结束 / Ended') {
  if (stopping) return stopping
  generation++
  state.value = 'ending'
  stopping = (async () => {
    if (timeout) clearTimeout(timeout)
    if (timer) clearInterval(timer)
    await stopMic()
    const ws = socket; socket = null
    if (ws?.readyState === WebSocket.OPEN) ws.send('end')
    ws?.close()
    const rtc = engine; engine = null
    if (rtc) {
      await rtc.leaveRoom().catch(() => {})
      RTC.destroyEngine(rtc)
    }
    if (player.value) player.value.srcObject = null
    frame.value = false; state.value = 'idle'; message.value = reason
  })()
  try { await stopping } finally { stopping = null }
}
async function toggleMic() {
  if (micPending || state.value !== 'ready') return
  if (mic.value) { await stopMic(); return }
  micPending = true
  const attempt = generation
  let media: MediaStream | null = null
  try {
    media = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true }, video: false })
    if (attempt !== generation) { media.getTracks().forEach(t => t.stop()); return }
    stream = media
    const audio = new AudioContext({ sampleRate: 16000 }); context = audio
    await audio.audioWorklet.addModule(workletUrl)
    if (attempt !== generation || context !== audio) return
    if (audio.sampleRate !== 16000) throw new Error('SAMPLE_RATE')
    capture = new AudioWorkletNode(audio, 'minna-pcm16')
    capture.port.onmessage = event => {
      if (socket?.readyState === WebSocket.OPEN && mic.value) {
        if (socket.bufferedAmount > 64000) { void end('网络拥堵，已结束 / Network congested'); return }
        socket.send(event.data); audioPackets.value++
      }
    }
    const source = audio.createMediaStreamSource(media)
    const silent = audio.createGain(); silent.gain.value = 0
    source.connect(capture); capture.connect(silent); silent.connect(audio.destination)
    await audio.resume()
    if (attempt !== generation) return
    mic.value = true
    message.value = '正在听，请说一句测试语 / Listening: say a test phrase'
  } catch {
    await stopMic()
    message.value = '无法打开麦克风，请检查权限和设备 / Check microphone permission and device'
  } finally { micPending = false }
}
async function resumeAudio() {
  try { await engine?.play(); audioBlocked.value = false } catch { audioBlocked.value = true }
}
async function start() {
  if (state.value !== 'idle' || stopping) return
  const attempt = ++generation
  state.value = 'connecting'; frame.value = false; seconds.value = 0; audioPackets.value = 0
  message.value = '正在建立火山会话 / Connecting to Volcengine'
  const ws = new WebSocket(`${location.protocol === 'https:' ? 'wss:' : 'ws:'}//${location.host}/volc-test/ws`)
  socket = ws
  timeout = setTimeout(() => { void end('连接超时 / Connection timed out') }, 55000)
  ws.onopen = () => { if (attempt === generation) ws.send('start') }
  ws.onerror = () => { if (attempt === generation) void end('连接失败，请确认测试服务已启动 / Test service unavailable') }
  ws.onclose = () => { if (attempt === generation) void end('会话已关闭 / Session closed') }
  ws.onmessage = async event => {
    if (attempt !== generation) return
    try {
      const data = JSON.parse(event.data)
      if (data.type === 'error' || data.type === 'ended') {
        await end(`会话结束 / Session ended: ${String(data.code)}${typeof data.provider_code === 'number' ? ` (${data.provider_code})` : ''}`)
        return
      }
      if (data.type !== 'ready' || engine) return
      const params = data.rtc
      const rtc = RTC.createEngine(params.app_id); engine = rtc
      rtc.on(RTC.events.onError, () => { if (attempt === generation) void end('RTC 连接失败 / RTC connection failed') })
      rtc.on(RTC.events.onAutoplayFailed, () => { audioBlocked.value = true })
      await rtc.joinRoom(params.user_token, params.room_id, { userId: params.user_id }, { isAutoPublish: false, isAutoSubscribeAudio: true, isAutoSubscribeVideo: true })
      if (attempt !== generation) { await rtc.leaveRoom().catch(() => {}); return }
      if (timeout) clearTimeout(timeout)
      // Follow the demo's RTC lifecycle; use the public track API for native playback.
      const started = Date.now()
      timer = setInterval(() => {
        if (attempt !== generation) return
        seconds.value = Math.floor((Date.now() - started) / 1000)
        if (seconds.value >= data.max_seconds) { void end('测试时限已到 / Test time limit reached'); return }
        const video = rtc.getRemoteStreamTrack(params.avatar_id, StreamIndex.STREAM_INDEX_MAIN, 'video')
        if (video && player.value && !player.value.srcObject) {
          player.value.srcObject = new MediaStream([video])
          player.value.play().catch(() => { audioBlocked.value = true })
        }
        if (player.value && player.value.videoWidth > 0 && player.value.readyState >= 2) {
          frame.value = true
          if (state.value === 'connecting') {
            state.value = 'ready'; message.value = '数字人已就绪，点击开启麦克风 / Avatar ready; enable microphone'
          }
        }
        if (!frame.value && seconds.value > 30) void end('未收到可播放视频 / No playable video received')
      }, 250)
    } catch {
      if (attempt === generation) await end('初始化失败 / Initialization failed')
    }
  }
}
onBeforeUnmount(() => { void end() })
</script>
<template>
  <main class="volc-page">
    <header><h1>火山数字人 · 通话测试</h1><p>Volcengine avatar · Isolated call test</p></header>
    <p>这是供应商独立测试：问答由火山 SDK 提供，尚未接入 Minna 安全检查和知识库。请仅说虚构测试内容。</p>
    <p>This vendor test is separate from Minna guidance. Use fictional test content only.</p>
    <section class="call">
      <video ref="player" autoplay playsinline muted aria-label="数字人实时视频 / Live avatar video" />
      <aside>
        <p role="status">{{ message }}</p>
        <p>视频 / Video: {{ frame ? '已收到 / Receiving' : '等待 / Waiting' }}</p>
        <p>麦克风 / Microphone: {{ mic ? '开启 / On' : '关闭 / Off' }}</p>
        <p>已发送音频包 / Audio packets: {{ audioPackets }}</p>
        <p>时长 / Duration: {{ seconds }} / 180 秒</p>
        <button :disabled="state !== 'idle'" @click="start">连接数字人 / Connect</button>
        <button :disabled="state !== 'ready'" @click="toggleMic">{{ mic ? '关闭麦克风 / Mute' : '开启麦克风 / Enable mic' }}</button>
        <button v-if="audioBlocked" @click="resumeAudio">允许播放声音 / Play audio</button>
        <button :disabled="state === 'idle'" @click="end()">结束 / End</button>
        <p>推荐佩戴耳机。单次最多3分钟，关闭或离开页面即结束。</p>
        <p>Use headphones. Calls end after 3 minutes or when leaving this page.</p>
      </aside>
    </section>
    <a href="/minna">返回百炼语音测试 / Back to voice test</a>
  </main>
</template>
<style scoped>
.volc-page{max-width:1000px;margin:24px auto;padding:24px;background:#f7f3ec;color:#304d3b;border-radius:24px}.volc-page p{margin:12px 0}.call{display:grid;grid-template-columns:minmax(0,1fr) minmax(260px,1fr);gap:24px;margin:24px 0}video{width:100%;height:560px;object-fit:contain;background:#1c2420;border-radius:16px}button{display:block;margin:12px 0;padding:12px 20px;border:0;border-radius:12px;background:#4f7058;color:white}button:disabled{opacity:.45}@media(max-width:700px){.call{grid-template-columns:1fr}video{height:380px}}
</style>
