<script setup lang="ts">
import { ref, onBeforeUnmount, onMounted } from 'vue'
import type { CloudAvatar } from 'lm-avatar-chat-sdk/cloud'
import { parseSession } from '../embed/aliyun/session'
import sampleUrl from '../embed/aliyun/synthetic.pcm?url'
const raw = ref('')
const status = ref('尚未连接 / Not connected')
const available = ref(false)
const ready = ref(false)
const busy = ref(false)
const firstFrame = ref(false)
let avatar: CloudAvatar | null = null
let sdk: typeof import('lm-avatar-chat-sdk/cloud') | null = null
let timeout: ReturnType<typeof setTimeout> | undefined
onMounted(async () => {
  try {
    sdk = await import('lm-avatar-chat-sdk/cloud')
    sdk.Logger.setLevel('silent')
    sdk.Logger.disableTracking()
    available.value = typeof sdk.createCloudAvatar === 'function'
  } catch { status.value = 'SDK 加载失败 / SDK failed to load' }
})
function end() {
  if (timeout) clearTimeout(timeout)
  avatar?.exit(); avatar = null; ready.value = false; busy.value = false; firstFrame.value = false; raw.value = ''
  status.value = '已退出本地 SDK；请核对云端会话已释放 / SDK exited; verify cloud session release'
}
async function start() {
  if (!sdk || busy.value || avatar) return
  let params
  try { params = parseSession(raw.value, '#aliyun-avatar-video') }
  catch { status.value = '初始化信息无效或过期，请使用新建会话的真实返回值 / Invalid or expired session'; return }
  busy.value = true
  try {
    avatar = sdk.createCloudAvatar(params)
    avatar.setLogLevel('silent')
    raw.value = ''
    avatar.onFirstFrameReceived(() => { firstFrame.value = true })
    avatar.onReadyToSpeech(() => { ready.value = true; busy.value = false; status.value = '可以测试驱动 / Ready'; if (timeout) clearTimeout(timeout) })
    avatar.onErrorReceived(err => { const code = Number(err.code); if (err.terminate) end(); status.value = `数字人错误 / Avatar error: ${Number.isFinite(code) ? code : 'UNKNOWN'}` })
    timeout = setTimeout(() => { end(); status.value = '连接超时，已退出 SDK / Connection timeout; SDK exited' }, 30000)
    status.value = '正在连接 / Connecting'
    await avatar.start({ mode: sdk.TYVoiceChatMode.tap2talk, outboundSampleRate: 16000, avatarAudioFormat: sdk.IAvatarAudioFormat.s16 })
  } catch { end(); status.value = '连接失败，请检查会话授权 / Connection failed; check session authorization' }
}
async function audioTest() {
  if (!ready.value || !avatar) return
  try {
    const response = await fetch(sampleUrl)
    if (!response.ok) throw new Error('SAMPLE_UNAVAILABLE')
    const bytes = await response.arrayBuffer()
    avatar.pushAudioData(new Int16Array(bytes), true)
    status.value = '已提交测试音频，需实际确认声音与口型 / Audio submitted; verify playback and lip sync'
  } catch { status.value = '测试音频提交失败 / Audio submission failed' }
}
function interrupt() { avatar?.interrupt() }
function textTest() {
  if (ready.value && avatar && sdk) {
    avatar.requestToRespond(sdk.IRequestToRespondType.transcript, '你好，这是数字人连通测试。')
    status.value = '已提交固定测试文本，需确认播报 / Fixed test text submitted; verify playback'
  }
}
onBeforeUnmount(end)
</script>
<template>
  <main class="avatar-test">
    <h1>阿里数字人 · 独立接入测试 / Alibaba avatar test</h1>
    <p>SDK 1.1.4：{{ available ? '已加载 / Loaded' : '加载中 / Loading' }}</p>
    <p>此页面不会创建收费云端会话。请先在服务端创建会话，再填入短期初始化信息；不要填 AccessKey。</p>
    <p>No cloud session is created here. Enter a fresh CreateChatSession response, never an AccessKey.</p>
    <textarea v-if="!avatar" v-model="raw" autocomplete="off" spellcheck="false" aria-label="会话初始化 JSON / Session JSON" placeholder="CreateChatSession JSON" />
    <div class="buttons">
      <button :disabled="!available || busy || !!avatar" @click="start">连接数字人 / Connect</button>
      <button :disabled="!ready" @click="audioTest">测试百炼音频驱动 / Test PCM</button>
      <button :disabled="!ready" @click="textTest">测试固定文本复述 / Test transcript</button>
      <button :disabled="!ready" @click="interrupt">打断 / Interrupt</button>
      <button @click="end">退出 / Exit</button>
    </div>
    <p role="status">{{ status }}</p>
    <p>首帧 / First frame: {{ firstFrame ? '已收到 / Received' : '未收到 / Not received' }}</p>
    <video id="aliyun-avatar-video" autoplay playsinline controls />
    <p>本页不采集麦克风、不持久化会话凭据。音频提交成功不等于云端已接受驱动。</p>
    <a href="/minna">返回语音测试 / Back to voice test</a>
  </main>
</template>
<style scoped>
.avatar-test{max-width:900px;margin:32px auto;padding:24px;background:#f7f3ec;color:#304d3b;border-radius:20px}.avatar-test p{margin:16px 0}.avatar-test textarea{width:100%;height:140px;background:white;border:1px solid #aaa;padding:12px;color:#222}.buttons{display:flex;gap:10px;flex-wrap:wrap;margin-top:16px}button{padding:10px;background:#4f7058;color:white;border-radius:8px}button:disabled{opacity:.45}video{width:100%;height:360px;background:#1c2420;border-radius:12px}
</style>
