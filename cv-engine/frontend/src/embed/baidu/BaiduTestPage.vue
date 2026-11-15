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
      const match = characters.find(c => c.avatar_backend === 'baidu_xiling')
      if (!match) throw new Error('Baidu character missing')
      character = match.id
    }
    const session = await createSession(character, 'standard')
    id = session.session_id
    if (avatar && !session.baidu_xiling) throw new Error('Avatar unavailable')
    saveSessionLaunchState(buildSessionLaunchState(session, character, 'standard', '/minna/baidu'))
    await router.push(`/session/${id}`)
  } catch {
    if (id) await deleteSession(id).catch(() => {})
    error.value = '暂时无法连接：请确认百度曦灵组件已购买、appId/appKey/figureId 已配置，并结束其他通话。 / Unable to connect: check the Baidu Xiling component, appId/appKey/figureId, and end other calls.'
  } finally { busy.value = false }
}
</script>
<template>
  <main class="bd-page">
    <a href="/minna">← 返回 / Back</a>
    <p class="eyebrow">ASK DR MINNA · 百度曦灵</p>
    <h1>与 Minna 面对面聊聊</h1>
    <p>Face-to-face with Minna</p>
    <section>
      <h2>曦灵 2D 小样本 · 直播推流</h2>
      <p>保留 Minna 的回答与千问合成音色，回答音频经 AUDIO_STREAM 推给曦灵驱动口型，画面走 BRTC。</p>
      <p>Minna’s responses and Qwen TTS voice stream into Xiling via AUDIO_STREAM; video arrives over BRTC.</p>
      <p>画面就绪后开启麦克风。建议戴耳机，可随时停止播报或结束通话。</p>
      <p>Your microphone starts after video is ready. Use headphones; stop speech or end the call at any time.</p>
      <button :disabled="busy" @click="start(true)">{{ busy ? '正在连接，请稍候 / Connecting…' : '开始曦灵数字人通话 / Start Xiling call' }}</button>
      <button class="secondary" :disabled="busy" @click="start(false)">仅语音 / Voice only</button>
      <p v-if="busy" role="status">正在申请数字人连接，请勿重复打开通话。 / Preparing your avatar connection.</p>
      <p v-if="error" role="alert">{{ error }}</p>
    </section>
    <small>技术测试 · 请使用虚构内容，不提供医疗诊断。曦灵按并发计费，结束请点挂断。<br>Technical preview · Use fictional scenarios. No medical diagnosis. Xiling bills per concurrent room; hang up when done.</small>
  </main>
</template>
<style scoped>
.bd-page{max-width:760px;margin:5vh auto;padding:28px;color:#1e3a5f}.eyebrow{margin-top:40px;font-size:13px;letter-spacing:2px}h1{font-size:clamp(28px,5vw,42px)}section{background:#eef4fb;border-radius:24px;padding:28px;margin:28px 0}p{line-height:1.7}button{display:block;width:100%;padding:16px;margin-top:14px;border:0;border-radius:14px;background:#29528a;color:white;font-size:16px;cursor:pointer}button:disabled{opacity:.6;cursor:wait}.secondary{background:white;color:#29528a;border:1px solid #29528a}small{line-height:1.8}a{color:inherit}
</style>
