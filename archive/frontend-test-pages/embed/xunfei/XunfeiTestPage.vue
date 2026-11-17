<script setup lang="ts">
import { ref } from 'vue'
import { useRouter } from 'vue-router'
import { createSession, deleteSession } from '../../services/api'
import { buildSessionLaunchState, saveSessionLaunchState } from '../../utils/sessionLaunchState'
const router = useRouter()
const busy = ref(false)
const error = ref('')
async function start(avatar: boolean) {
  if (busy.value) return
  busy.value = true
  error.value = ''
  let id = ''
  try {
    const character = avatar ? 'minna-xunfei' : ''
    const session = await createSession(character, 'standard')
    id = session.session_id
    if (avatar && !session.xunfei) throw new Error('Avatar unavailable')
    saveSessionLaunchState(buildSessionLaunchState(session, character, 'standard', '/minna/xunfei'))
    await router.push(`/session/${id}`)
  } catch {
    if (id) await deleteSession(id).catch(() => {})
    error.value = '暂时无法连接，请结束其他通话后重试。 / Unable to connect. End other calls and retry.'
  } finally { busy.value = false }
}
</script>
<template>
  <main class="xf-page">
    <a href="/minna">← 返回 / Back</a>
    <p class="eyebrow">ASK DR MINNA · 科大讯飞</p>
    <h1>与 Minna 面对面聊聊</h1>
    <p>Face-to-face with Minna</p>
    <section>
      <h2>官方形象 · 昭昭 · 上半身</h2>
      <p>保留 Minna 的回答与 Maia 女声，由讯飞呈现数字人画面。</p>
      <p>Minna’s responses and Maia’s voice, with an upper-body iFLYTEK avatar.</p>
      <p>画面就绪后开启麦克风。建议戴耳机，可随时停止播报或结束通话。</p>
      <p>Your microphone starts after video is ready. Use headphones; stop speech or end the call at any time.</p>
      <button :disabled="busy" @click="start(true)">{{ busy ? '正在连接，请稍候 / Connecting…' : '开始讯飞数字人通话 / Start iFLYTEK call' }}</button>
      <button class="secondary" :disabled="busy" @click="start(false)">仅语音 / Voice only</button>
      <p v-if="busy" role="status">正在申请数字人连接，请勿重复打开通话。 / Preparing your avatar connection.</p>
      <p v-if="error" role="alert">{{ error }}</p>
    </section>
    <small>技术测试 · 请使用虚构内容，不提供医疗诊断。当前为单路并发。<br>Technical preview · Use fictional scenarios. No medical diagnosis. One concurrent call.</small>
  </main>
</template>
<style scoped>
.xf-page{max-width:760px;margin:5vh auto;padding:28px;color:#304d3b}.eyebrow{margin-top:40px;font-size:13px;letter-spacing:2px}h1{font-size:clamp(28px,5vw,42px)}section{background:#f4f0e7;border-radius:24px;padding:28px;margin:28px 0}p{line-height:1.7}button{display:block;width:100%;padding:16px;margin-top:14px;border:0;border-radius:14px;background:#385b45;color:white;font-size:16px;cursor:pointer}button:disabled{opacity:.6;cursor:wait}.secondary{background:white;color:#385b45;border:1px solid #385b45}small{line-height:1.8}a{color:inherit}
</style>
