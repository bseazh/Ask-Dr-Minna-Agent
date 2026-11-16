<script setup lang="ts">
import { ref } from 'vue'
import { useRouter } from 'vue-router'
import { createSession, deleteSession } from '../services/api'
import { buildSessionLaunchState, saveSessionLaunchState } from '../utils/sessionLaunchState'
const router = useRouter()
const busy = ref(false)
const error = ref('')
async function start(withAvatar = false) {
  if (busy.value) return
  busy.value = true
  error.value = ''
  let id = ''
  try {
    const session = await createSession('', 'standard')
    id = session.session_id
    saveSessionLaunchState(buildSessionLaunchState(session, '', 'standard', '/minna'))
    await router.push({path: `/session/${id}`, query: withAvatar ? {flowact: '1'} : {}})
  } catch {
    if (id) await deleteSession(id).catch(() => {})
    error.value = '连接失败，请稍后重试 / Connection failed. Please retry.'
  } finally { busy.value = false }
}
</script>
<template>
  <main style="max-width:640px;margin:10vh auto;padding:32px;background:#f7f3ec;border-radius:24px;color:#304d3b">
    <h1>Ask Dr Minna · AI 语音测试</h1>
    <p>真实百炼语音识别、问答与声音播放。当前为技术测试；可选火山数字人输出，尚未接入正式知识库。</p>
    <p>Cloud speech connectivity test. Optional FlowAct avatar output; no approved knowledge corpus loaded.</p>
    <p>请只使用虚构测试内容；允许麦克风后自然说话。可以打断，也可以通过文字测试回答。</p>
    <button :disabled="busy" @click="start()" style="padding:14px 24px;border:0;border-radius:18px;background:#4f7058;color:white;font-size:18px">{{ busy ? '连接中 / Connecting…' : '开始语音测试 / Start voice test' }}</button>
    <button :disabled="busy" @click="start(true)" style="padding:14px 24px;margin:12px 0;border-radius:18px;background:#304d3b;color:white">开始数字人通话 / Start avatar call</button>
    <p><a href="/minna/volcengine">火山数字人独立测试 / Volcengine avatar test</a></p>
    <p><a href="/minna/tencent" target="_blank" rel="noopener">腾讯数字人接入检查（新页面）/ Tencent connection check</a></p>
    <p><a href="/minna/aliyun" target="_blank" rel="noopener">阿里数字人独立通道（新页面）/ Alibaba channel (new tab)</a></p>
    <p><a href="/minna/xunfei" target="_blank" rel="noopener">讯飞数字人独立通话 / iFLYTEK avatar call</a></p>
    <p><a href="/minna/vidu" target="_blank" rel="noopener">Vidu 数字人独立通话 / Vidu avatar call</a></p>
    <p><a href="/minna/baidu" target="_blank" rel="noopener">百度曦灵独立通话（需组件凭据）/ Baidu Xiling call (needs component creds)</a></p>
    <p><a href="/minna/duix" target="_blank" rel="noopener">硅基智能 DUIX 独立通话（需 duix.com 凭据）/ GUIJI DUIX call (needs duix.com creds)</a></p>
    <p role="alert">{{ error }}</p>
  </main>
</template>
