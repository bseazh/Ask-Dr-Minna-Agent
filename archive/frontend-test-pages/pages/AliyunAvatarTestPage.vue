<script setup lang="ts">
import { computed, ref, onBeforeUnmount } from 'vue'
import { useRouter } from 'vue-router'
import { createSession, deleteSession } from '../services/api'
import { buildSessionLaunchState, saveSessionLaunchState } from '../utils/sessionLaunchState'
import { setAliyunHandoff } from '../embed/aliyun/handoff'
import { parseSession } from '../embed/aliyun/session'
const router = useRouter()
const english = ref(false)
const raw = ref('')
const audioProject = ref(false)
const busy = ref(false)
const error = ref('')
const configured = ref(false)
const words = computed(() => english.value ? {
  title: 'Talk with Minna', eyebrow: 'ALIBABA AVATAR · PREVIEW',
  intro: 'An independent avatar channel, with the same Minna voice and conversation.',
  state: configured.value ? 'Session prepared' : 'Avatar setup pending',
  explanation: configured.value ? 'The microphone starts only after the avatar is visible.' : 'Alibaba trial access is active, but this app has no usable avatar session yet.',
  action: 'Start avatar call', voice: 'Try voice now', back: 'Other channels',
  details: 'Developer settings', hint: 'Enter a fresh audio-driving session response. Never enter an AccessKey. Credentials stay in this tab only.',
  confirm: 'This session belongs to an audio-driving project', verify: 'Check session',
  prepared: 'Session format verified. Cloud playback still needs testing.',
  invalid: 'Invalid or expired session. Create a fresh session first.',
  failed: 'Unable to start. Check the service connection and retry.',
  note: 'AI prototype · Use fictional test content · Headphones recommended',
  missing: 'Official avatar project created. SDK instance entitlement and a fresh app session are still required.',
} : {
  title: '与 Minna 面对面', eyebrow: '阿里数字人 · 独立通道',
  intro: '沿用现有的 Minna 语音与对话，新增阿里数字人画面。',
  state: configured.value ? '会话信息已准备' : '数字人暂未就绪',
  explanation: configured.value ? '画面连接成功后才开启麦克风。' : '阿里控制台试用已开通，但本页面还没有可用的数字人会话。',
  action: '开始数字人通话', voice: '先体验语音通话', back: '其他通道',
  details: '开发者设置', hint: '填写新建的音频驱动会话返回值，不要填写 AccessKey。凭据只在当前页面内存中使用。',
  confirm: '确认这是音频驱动项目的会话', verify: '检查会话信息',
  prepared: '会话格式检查通过，实际画面仍需连接验证。',
  invalid: '会话信息无效或已过期，请重新创建。',
  failed: '启动失败，请检查服务连接后重试。',
  note: 'AI 技术测试 · 请使用虚构内容 · 建议戴耳机',
  missing: '官方形象项目已创建；还需 SDK 调用实例权益和可供本页面使用的新会话。',
})
function verify() {
  configured.value = false
  try {
    if (!audioProject.value) throw new Error('PROJECT_REQUIRED')
    parseSession(raw.value, '#minna-aliyun-video')
    configured.value = true; error.value = ''
  } catch { error.value = words.value.invalid }
}
async function start(withAvatar: boolean) {
  if (busy.value) return
  if (withAvatar) { verify(); if (!configured.value) return }
  busy.value = true; error.value = ''
  let id = ''
  try {
    const session = await createSession('', 'standard')
    id = session.session_id
    saveSessionLaunchState(buildSessionLaunchState(session, '', 'standard', '/minna/aliyun'))
    if (withAvatar) setAliyunHandoff(id, raw.value)
    raw.value = ''
    await router.push({ path: `/session/${id}`, query: withAvatar ? { aliyun: '1' } : {} })
  } catch {
    if (id) { setAliyunHandoff('', ''); await deleteSession(id).catch(() => {}) }
    error.value = words.value.failed
  } finally { busy.value = false }
}
onBeforeUnmount(() => { raw.value = '' })
</script>
<template>
  <main class="entry">
    <nav><a href="/minna">← {{ words.back }}</a><button class="language" @click="english = !english">{{ english ? '中文' : 'English' }}</button></nav>
    <header><p class="eyebrow">{{ words.eyebrow }}</p><h1>{{ words.title }}</h1><p class="intro">{{ words.intro }}</p></header>
    <section class="connection" aria-label="连接状态 / Connection status">
      <div class="state"><span class="dot" :class="{ prepared: configured }" /><h2>{{ words.state }}</h2></div>
      <p>{{ words.explanation }}</p><p v-if="!configured" class="missing">{{ words.missing }}</p>
      <div class="actions"><button class="primary" :disabled="busy || !configured" @click="start(true)">{{ busy ? (english ? 'Connecting…' : '正在连接…') : words.action }}</button><button class="secondary" :disabled="busy" @click="start(false)">{{ words.voice }} →</button></div>
      <p v-if="error" class="error" role="alert">{{ error }}</p>
    </section>
    <p class="footnote">{{ words.note }}</p>
    <details class="developer"><summary>{{ words.details }}</summary><p>{{ words.hint }}</p>
      <textarea v-model="raw" @input="configured = false" autocomplete="off" spellcheck="false" aria-label="会话初始化 JSON / Session JSON" placeholder="CreateChatSession JSON" />
      <label><input v-model="audioProject" type="checkbox" @change="configured = false" /> {{ words.confirm }}</label>
      <button class="secondary" :disabled="busy || !raw || !audioProject" @click="verify">{{ words.verify }}</button>
      <p v-if="configured" role="status">{{ words.prepared }}</p>
    </details>
  </main>
</template>
<style scoped>
.entry{max-width:820px;margin:0 auto;padding:32px 28px 60px;color:#294637;min-height:100dvh;background:#faf9f5;font-family:system-ui,sans-serif}nav{display:flex;justify-content:space-between;align-items:center;font-size:14px}nav a{color:#52695b;text-decoration:none}button{cursor:pointer;font:inherit;border-radius:12px;padding:13px 20px;transition:background .2s}button:disabled{cursor:not-allowed;opacity:.48}.language{border:1px solid #d5ddd4;background:transparent;padding:7px 13px}header{margin:66px 0 32px}.eyebrow{font-size:12px;letter-spacing:2px;color:#6b816f;margin-bottom:16px}h1{font-size:clamp(30px,5vw,42px);font-weight:550;letter-spacing:-1px;margin:0 0 18px}.intro{font-size:16px;line-height:1.8;color:#69756c;max-width:550px}.connection{background:#fff;border:1px solid #e2e6df;border-radius:20px;padding:30px;box-shadow:0 12px 35px #293a2910}.state{display:flex;align-items:center;gap:10px}h2{font-size:18px;font-weight:600;margin:0}.dot{width:9px;height:9px;border-radius:50%;background:#c59a48}.dot.prepared{background:#4f7b5d}.connection p{color:#647267;line-height:1.8;font-size:14px;margin:16px 0}.connection .missing{color:#8b785a;font-size:13px}.actions{display:flex;flex-wrap:wrap;gap:12px;margin-top:26px}.primary{background:#335c45;color:#fff;border:1px solid #335c45}.secondary{background:#f5f7f2;border:1px solid #dce3d6;color:#38563f}.connection .error{color:#a33d37}.footnote{font-size:12px;color:#899287;text-align:center;margin:24px 0 40px}.developer{border-top:1px solid #e0e5db;padding-top:18px;font-size:13px;color:#7b867a}.developer summary{cursor:pointer}.developer p{line-height:1.8;margin:16px 0}.developer textarea{display:block;width:100%;min-height:125px;padding:12px;margin:15px 0;background:white;border:1px solid #d6dfd2;border-radius:10px;color:#334b38;font-family:monospace}.developer label{display:block;margin:16px 0}@media(max-width:500px){.entry{padding:22px 18px}header{margin-top:44px}.connection{padding:23px}.actions{flex-direction:column}.actions button{width:100%}}
</style>
