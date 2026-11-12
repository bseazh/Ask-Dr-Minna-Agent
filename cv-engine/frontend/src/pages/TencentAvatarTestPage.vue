<script setup lang="ts">
import { onMounted, ref } from 'vue'
type Check = { checked_at: string; create_code: number; project_list_code: number; project_sessions: number; account_list_code: number; account_sessions: number }
const check = ref<Check | null>(null)
const error = ref(false)
const busy = ref(false)
async function refresh() {
  if (busy.value) return
  busy.value = true
  error.value = false
  try {
    const response = await fetch('/tencent-check/latest.json', { cache: 'no-store' })
    if (!response.ok) throw new Error('CHECK_UNAVAILABLE')
    const data = await response.json()
    if (typeof data.create_code !== 'number' || typeof data.checked_at !== 'string') throw new Error('INVALID_CHECK')
    check.value = data
  } catch { error.value = true }
  finally { busy.value = false }
}
onMounted(refresh)
</script>
<template>
  <main class="tencent-check">
    <nav><a href="/minna" target="_blank" rel="noopener">打开火山通话页 / Open FlowAct</a><span>独立接入检查 · Connection check</span></nav>
    <header><p class="eyebrow">ASK DR MINNA · TENCENT</p><h1>腾讯数字人</h1><p>云渲染 · 外部音频驱动 / Cloud rendering · External audio</p></header>
    <section class="status" aria-live="polite">
      <h2>尚未接通实时通话 / Live call not connected</h2>
      <template v-if="check">
        <p v-if="check.create_code === 100014"><strong>腾讯返回 100014：并发配额不足。</strong><br>Concurrency quota unavailable. Check its allocation and validity.</p>
        <p v-else>最近建流返回码 / Latest creation code: {{ check.create_code }}</p>
        <p>项目会话查询 / Project sessions: {{ check.project_list_code === 0 ? check.project_sessions : '查询失败 / Failed' }}<br>账号会话查询 / Account sessions: {{ check.account_list_code === 0 ? check.account_sessions : '查询失败 / Failed' }}</p>
        <p class="muted">服务端检查时间 / Checked at: {{ check.checked_at }}</p>
      </template>
      <p v-else-if="!error">正在读取检查记录 / Loading check result…</p>
      <p v-if="error" role="alert">检查记录暂时不可用 / Check result unavailable.</p>
      <button :disabled="busy" @click="refresh">{{ busy ? '读取中 / Loading' : '刷新检查记录 / Refresh record' }}</button>
      <p class="muted">此页展示已执行的测试记录，不会自动创建付费会话或开启麦克风。刷新只读取记录，不会重新建流。<br>This page displays a recorded test. Refresh does not create a session or activate your microphone.</p>
    </section>
    <section><h2>接入方式 / Integration</h2><p>百炼 ASR → Minna 问答与安全检查 → Maia TTS → 腾讯数字人视频</p><p>这是待接通的目标链路，尚未完成腾讯画面、口型和对话验收。<br>Planned pipeline; Tencent video, lip sync and conversation are not yet verified.</p>
      <dl><dt>SDK</dt><dd>TXIVHSDK Web Cloud 5.5.0</dd><dt>驱动 / Input</dt><dd>PCM16 · 16kHz · 单声道 / Mono · 160ms 分包</dd><dt>形象 / Avatar</dt><dd>使用腾讯项目配置的形象 / Avatar configured in your Tencent project</dd></dl>
    </section>
    <section><h2>为什么选云渲染？ / Why cloud rendering?</h2><p>腾讯服务器生成视频，网页负责播放；适合当前网页原型。端渲染需要用户设备加载模型、渲染人物并适配设备性能。<br>Tencent renders video in the cloud. Client rendering loads and renders the avatar on the user's device.</p>
      <a href="https://cloud.tencent.com/document/product/1240/105569" target="_blank" rel="noopener">腾讯官方 SDK 接口说明 / SDK documentation ↗</a>
    </section>
  </main>
</template>
<style scoped>
.tencent-check{background:#eff6f4;min-height:100vh;max-width:900px;margin:0 auto;padding:32px 20px 64px;color:#263e40;font-family:system-ui,sans-serif}nav{display:flex;justify-content:space-between;gap:16px;flex-wrap:wrap;font-size:14px}a{color:#006f80}header{padding:46px 0 16px}h1{font-size:40px;margin:6px 0}h2{font-size:20px}p{line-height:1.7}.eyebrow{letter-spacing:.12em;font-size:12px}section{padding:22px 26px;margin:18px 0;border:1px solid #d8e6e7;border-radius:20px;background:#f8fbfb}.status{background:#fff7e7;border-color:#ead7ad}.muted{font-size:13px;color:#5f666b}button{padding:12px 20px;border:0;border-radius:10px;background:#006f80;color:white;cursor:pointer}button:disabled{opacity:.55}dl{display:grid;grid-template-columns:130px 1fr;gap:12px}dd{margin:0}@media(max-width:520px){h1{font-size:32px}section{padding:18px}dl{grid-template-columns:1fr;gap:6px}dd{margin-bottom:12px}}
</style>
