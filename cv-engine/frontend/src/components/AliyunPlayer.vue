<script setup lang="ts">
import { onMounted, onBeforeUnmount, ref } from 'vue'
import type { CloudAvatar } from 'lm-avatar-chat-sdk/cloud'
import { AliyunAudioForwarder } from '../embed/aliyun/audio'
import { parseSession } from '../embed/aliyun/session'
import { takeAliyunHandoff } from '../embed/aliyun/handoff'
import type { MinnaAudioEvent } from '../composables/useChat'
const props = defineProps<{ sessionId: string }>()
const emit = defineEmits<{ ready: [value: boolean]; voice: []; cancel: [] }>()
const status = ref('等待阿里数字人首帧；麦克风关闭 / Waiting for first frame; microphone off')
const connected = ref(false)
const video = ref<HTMLVideoElement | null>(null)
const events = ref<string[]>([])
let avatar: CloudAvatar | null = null
let disposed = false
let frame = false
let speechReady = false
let turn = -1
const forwarder = new AliyunAudioForwarder((audio, final) => avatar?.pushAudioData(audio, final))
let timer: ReturnType<typeof setTimeout> | undefined
let lifetime: ReturnType<typeof setTimeout> | undefined
function log(event: string) {
  // Only fixed event names and relative time; no SDK errors, tokens or audio.
  events.value = [...events.value.slice(-9), `${Math.round(performance.now())}ms ${event}`]
}
function stop() {
  if (disposed) return
  disposed = true
  clearTimeout(timer); clearTimeout(lifetime)
  const active = avatar; avatar = null
  try { active?.exit() } catch { log('sdk_exit_failed') }
  connected.value = false
  emit('ready', false)
  log('sdk_exit_requested')
}
function fail(reason: string) {
  stop()
  status.value = `${reason}；可继续纯语音 / You can continue with voice`
}
function checkReady() {
  if (disposed || !frame || !speechReady || connected.value) return
  connected.value = true
  clearTimeout(timer)
  status.value = '阿里音频驱动通道已就绪 / Alibaba audio channel ready'
  log('avatar_ready')
  emit('ready', true)
  lifetime = setTimeout(() => fail('测试连接到时 / Test time limit reached'), 180000)
}
async function start() {
  timer = setTimeout(() => fail('等待首帧超时 / First frame timeout'), 45000)
  try {
    const params = parseSession(takeAliyunHandoff(props.sessionId), '#minna-aliyun-video')
    const sdk = await import('lm-avatar-chat-sdk/cloud')
    if (disposed) return
    sdk.Logger.setLevel('silent'); sdk.Logger.disableTracking()
    avatar = sdk.createCloudAvatar(params)
    avatar.setLogLevel('silent')
    avatar.onFirstFrameReceived(() => { if (!disposed) { frame = true; log('first_frame'); checkReady() } })
    avatar.onReadyToSpeech(() => { if (!disposed) { speechReady = true; checkReady() } })
    avatar.onErrorReceived(error => {
      if (!disposed) fail(Number(error.code) === 1103
        ? '浏览器拒绝麦克风权限，请在站点设置中允许后重试 / Allow microphone permission in site settings and retry'
        : '供应商连接异常 / Provider connection error')
    })
    log('avatar_connecting')
    await avatar.start({ mode: sdk.TYVoiceChatMode.tap2talk, outboundSampleRate: 16000, avatarAudioFormat: sdk.IAvatarAudioFormat.s16 })
  } catch { if (!disposed) fail('初始化失败或凭据已失效，请返回重建会话 / Invalid or expired session; return to create a fresh session') }
}
function pushAudio(event: MinnaAudioEvent) {
  if (!avatar || !connected.value || event.turn_seq < turn) return
  try {
    forwarder.accept(event)
    turn = event.turn_seq
    if (event.chunk_seq === 0) log('tts_first_chunk_received')
    if (event.final) log('tts_final_submitted')
  } catch { fail('音频中断或格式异常，恢复语音 / Audio interrupted or invalid; voice restored') }
}
function interrupt() {
  if (connected.value && turn >= 0) fail('用户打断，恢复语音 / User interruption; voice restored')
}
function muteAudio(muted: boolean) { if (video.value) video.value.muted = muted }
function voice() { stop(); emit('voice') }
onMounted(() => { window.addEventListener('pagehide', stop); void start() })
onBeforeUnmount(() => { window.removeEventListener('pagehide', stop); stop() })
defineExpose({ stop, pushAudio, interrupt, muteAudio })
</script>
<template>
  <section class="aliyun-player">
    <video ref="video" id="minna-aliyun-video" autoplay playsinline controls />
    <p role="status">{{ status }}</p>
    <button @click="voice">继续纯语音 / Continue with voice</button>
    <button @click="emit('cancel')">结束 / End</button>
    <details><summary>连接日志 / Connection log</summary><pre>{{ events.join('\n') }}</pre></details>
    <small>技术测试，最长3分钟；退出已请求 SDK 释放，云端释放需核实。 / 3-minute prototype; cloud release needs verification.</small>
  </section>
</template>
<style scoped>
.aliyun-player{width:100%;padding:64px 20px 20px;background:#18291f;color:white;z-index:1}video{width:100%;height:55vh;object-fit:contain}p{margin:14px 0}button{padding:12px;margin-right:12px;background:#45634d;border-radius:10px}pre,small{font-size:12px;white-space:pre-wrap}
</style>
