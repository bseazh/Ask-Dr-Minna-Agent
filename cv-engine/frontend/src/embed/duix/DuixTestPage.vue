<script setup lang="ts">
import { ref } from 'vue'
import { useRouter } from 'vue-router'
import { createSession, deleteSession, getCharacters } from '../../services/api'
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
    let character = ''
    if (avatar) {
      const characters = await getCharacters()
      const match = characters.find(c => c.avatar_backend === 'duix')
      if (!match) throw new Error('Duix character missing')
      character = match.id
    }
    const session = await createSession(character, 'standard')
    id = session.session_id
    if (avatar && !session.duix) throw new Error('Avatar unavailable')
    saveSessionLaunchState(buildSessionLaunchState(session, character, 'standard', '/minna/duix'))
    await router.push(`/session/${id}`)
  } catch {
    if (id) await deleteSession(id).catch(() => {})
    error.value = '暂时无法连接：请确认 DUIX_APP_ID/DUIX_APP_KEY 已配置、角色的 conversationId 有效，并结束其他通话。 / Unable to connect: check DUIX_APP_ID/DUIX_APP_KEY, the character conversationId, and end other calls.'
  } finally { busy.value = false }
}
</script>
<template>
  <main class="dx-page">
    <a href="/minna">← 返回 / Back</a>
    <p class="eyebrow">ASK DR MINNA · 硅基智能 DUIX</p>
    <h1>与 Minna 面对面聊聊</h1>
    <p>Face-to-face with Minna</p>
    <section>
      <h2>Duix H5 SDK · 实时交互</h2>
      <p>保留 Minna 的回答与千问合成音色：回答经 TTS 合成后整句交给 Duix SDK 驱动口型，画面由 SDK 在浏览器直连渲染（WebRTC）。</p>
      <p>Minna’s responses keep our Qwen TTS voice; each turn’s audio is handed to the Duix SDK to drive lip sync, rendered in-browser over WebRTC.</p>
      <p>画面就绪后开启麦克风。首次加载需要下载模型，可能需要十几秒，请耐心等待。</p>
      <p>Your microphone starts after video is ready. The first load downloads models and may take a while.</p>
      <button :disabled="busy" @click="start(true)">{{ busy ? '正在连接，请稍候 / Connecting…' : '开始 DUIX 数字人通话 / Start DUIX call' }}</button>
      <button class="secondary" :disabled="busy" @click="start(false)">仅语音 / Voice only</button>
      <p v-if="busy" role="status">正在申请数字人连接，请勿重复打开通话。 / Preparing your avatar connection.</p>
      <p v-if="error" role="alert">{{ error }}</p>
    </section>
    <small>技术测试 · 请使用虚构内容，不提供医疗诊断。DUIX 按会话分钟计费，结束请点挂断。WebRTC 需要 HTTPS 或 localhost。<br>Technical preview · Use fictional scenarios. No medical diagnosis. DUIX bills per session minute; hang up when done. WebRTC requires HTTPS or localhost.</small>
  </main>
</template>
<style scoped>
.dx-page{max-width:760px;margin:5vh auto;padding:28px;color:#3a2a5f}.eyebrow{margin-top:40px;font-size:13px;letter-spacing:2px}h1{font-size:clamp(28px,5vw,42px)}section{background:#f1eefb;border-radius:24px;padding:28px;margin:28px 0}p{line-height:1.7}button{display:block;width:100%;padding:16px;margin-top:14px;border:0;border-radius:14px;background:#5a3ea6;color:white;font-size:16px;cursor:pointer}button:disabled{opacity:.6;cursor:wait}.secondary{background:white;color:#5a3ea6;border:1px solid #5a3ea6}small{line-height:1.8}a{color:inherit}
</style>
