<script setup lang="ts">
import { ref } from 'vue'
import { useRouter } from 'vue-router'
import { createSession, deleteSession, getCharacters } from '../../services/api'
import { buildSessionLaunchState, saveSessionLaunchState } from '../../utils/sessionLaunchState'
const router = useRouter()
const busy = ref(false)
const error = ref('')
const language = ref<'auto' | 'zh' | 'yue' | 'en'>('auto')
const languageOptions = [
  { value: 'auto', label: '自动 / Auto' },
  { value: 'zh', label: '普通话 / Mandarin' },
  { value: 'yue', label: '粤语 / Cantonese' },
  { value: 'en', label: '英语 / English' },
] as const

// Same voice pipeline as the Baidu page: MiniMax cloned voice answers, and
// the synthesized PCM is relayed to the Anam browser SDK for lip-sync.
const emotionStyle = ref('happy:50')
const speechRate = ref<'1.0' | '1.1' | '1.2' | undefined>(undefined)

async function start(avatar: boolean) {
  if (busy.value) return
  busy.value = true
  error.value = ''
  let id = ''
  try {
    let character = ''
    if (avatar) {
      const characters = await getCharacters()
      const match = characters.find(c => c.avatar_backend === 'anam')
      if (!match) throw new Error('Anam character missing')
      character = match.id
    }
    const session = await createSession(
      character,
      'standard',
      language.value === 'auto' ? undefined : language.value,
      emotionStyle.value,
      speechRate.value,
    )
    id = session.session_id
    if (avatar && !session.anam) throw new Error('Avatar unavailable')
    saveSessionLaunchState(buildSessionLaunchState(session, character, 'standard', '/minna/anam'))
    await router.push(`/session/${id}`)
  } catch {
    if (id) await deleteSession(id).catch(() => {})
    error.value = '暂时无法连接：请确认 anam 角色已配置 avatar_id，且服务端已注入 ANAM_API_KEY。 / Unable to connect: configure the anam character avatar_id and make sure ANAM_API_KEY is set on the server.'
  } finally { busy.value = false }
}
</script>
<template>
  <main class="anam-page">
    <a href="/minna">← 返回 / Back</a>
    <p class="eyebrow">ASK DR MINNA · ANAM</p>
    <h1>与 Minna 面对面聊聊</h1>
    <p>Face-to-face with Minna</p>
    <section>
      <h2>Anam 音频透传 · 浏览器渲染</h2>
      <p>保留 Minna 的回答与 MiniMax 克隆音色，回答音频实时推给 Anam 驱动口型，画面经 WebRTC 渲染。</p>
      <p>Minna’s responses and MiniMax cloned voice stream into Anam for lip-sync; video renders over WebRTC.</p>
      <label class="lang-row">
        <span>TTS 语言 / Voice language</span>
        <select v-model="language" :disabled="busy">
          <option v-for="opt in languageOptions" :key="opt.value" :value="opt.value">{{ opt.label }}</option>
        </select>
      </label>
      <p>回答音频由 Anam 播放；画面就绪前请稍候。Anam 按会话分钟计费，结束请点挂断。</p>
      <p>Audio plays via Anam. Anam bills per session minute; hang up when done.</p>
      <button :disabled="busy" @click="start(true)">{{ busy ? '正在连接，请稍候 / Connecting…' : '开始 Anam 数字人通话 / Start Anam call' }}</button>
      <button class="secondary" :disabled="busy" @click="start(false)">仅语音 / Voice only</button>
      <p v-if="busy" role="status">正在申请数字人连接，请勿重复打开通话。 / Preparing your avatar connection.</p>
      <p v-if="error" role="alert">{{ error }}</p>
    </section>
    <small>技术测试 · 请使用虚构内容，不提供医疗诊断。Anam 引擎位于欧美区，首次加载可能较慢。<br>Technical preview · Use fictional scenarios. No medical diagnosis. Anam engines run in EU/US; first connect may be slow.</small>
  </main>
</template>
<style scoped>
.anam-page{max-width:760px;margin:5vh auto;padding:28px;color:#1e3a5f}.eyebrow{margin-top:40px;font-size:13px;letter-spacing:2px}h1{font-size:clamp(28px,5vw,42px)}section{background:#eef4fb;border-radius:24px;padding:28px;margin:28px 0}p{line-height:1.7}button{display:block;width:100%;padding:16px;margin-top:14px;border:0;border-radius:14px;background:#29528a;color:white;font-size:16px;cursor:pointer}button:disabled{opacity:.6;cursor:wait}.secondary{background:white;color:#29528a;border:1px solid #29528a}.lang-row{display:flex;align-items:center;gap:12px;margin-top:14px}.lang-row span{font-size:14px;font-weight:600}.lang-row select{flex:1;padding:10px 12px;border:1px solid #29528a;border-radius:10px;background:white;color:#1e3a5f;font-size:14px}small{line-height:1.8}a{color:inherit}
</style>
