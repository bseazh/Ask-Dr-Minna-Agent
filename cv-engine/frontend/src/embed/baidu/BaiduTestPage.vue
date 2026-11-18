<script setup lang="ts">
import { ref, computed } from 'vue'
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

// Emotion presets tuned for a child-counseling persona. "Auto" (default)
// sends no emotion pin: the MiniMax bidi transport lets speech-2.8 pick the
// most natural emotion per sentence from the text itself. The slider tunes
// intensity (0-100) for the pinned presets.
const emotionPresets = [
  { value: '', label: '自动（按内容）/ Auto', intensity: null, base: '' },
  { value: 'happy:30', label: '温柔关怀 / Gentle', intensity: 30, base: 'happy' },
  { value: 'happy:65', label: '活泼开朗 / Lively', intensity: 65, base: 'happy' },
  { value: 'neutral', label: '平静沉稳 / Calm', intensity: null, base: 'neutral' },
  { value: 'sad:20', label: '柔和共情 / Soft empathy', intensity: 20, base: 'sad' },
] as const
const emotionPreset = ref(0)
const emotionIntensity = ref(30)
const emotionCustom = ref(false)
function pickPreset(index: number) {
  emotionPreset.value = index
  const preset = emotionPresets[index]
  emotionIntensity.value = preset.intensity ?? 0
  emotionCustom.value = false
}
function onIntensityInput() {
  emotionCustom.value = true
}
const emotionStyle = computed(() => {
  const preset = emotionPresets[emotionPreset.value]
  if (preset.intensity === null) return preset.value
  return `${preset.base}:${emotionIntensity.value}`
})
const emotionLabel = computed(() => {
  if (!emotionStyle.value) return '模型按内容自动 / auto by model'
  return emotionCustom.value ? `自定义 / Custom · ${emotionStyle.value}` : emotionStyle.value
})

// Speech rate is pinned to 1.0 as the production default (2026-11-18 call).
// "auto" tracks whatever the character config says; the selector opens on 1.0.
const speechRate = ref<'auto' | '1.0' | '1.1' | '1.2'>('1.0')
const speechRateOptions = [
  { value: '1.0', label: '1.0×（默认）/ 1.0× (default)' },
  { value: '1.1', label: '1.1×' },
  { value: '1.2', label: '1.2×' },
  { value: 'auto', label: '跟随角色默认 / Follow character default' },
] as const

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
    const session = await createSession(
      character,
      'standard',
      language.value === 'auto' ? undefined : language.value,
      emotionStyle.value,
      speechRate.value === 'auto' ? undefined : speechRate.value,
    )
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
      <p>保留 Minna 的回答与 MiniMax 克隆音色，回答音频经 AUDIO_STREAM 推给曦灵驱动口型，画面走 BRTC。</p>
      <p>Minna’s responses and MiniMax cloned voice stream into Xiling via AUDIO_STREAM; video arrives over BRTC.</p>
      <label class="lang-row">
        <span>TTS 语言 / Voice language</span>
        <select v-model="language" :disabled="busy">
          <option v-for="opt in languageOptions" :key="opt.value" :value="opt.value">{{ opt.label }}</option>
        </select>
      </label>
      <div class="emotion-block">
        <p class="lang-row"><span>语音情感 / Voice emotion</span><code class="emotion-tag">{{ emotionLabel }}</code></p>
        <div class="emotion-presets">
          <button
            v-for="(preset, index) in emotionPresets"
            :key="preset.value"
            type="button"
            class="preset"
            :class="{ active: emotionPreset === index && !emotionCustom }"
            :disabled="busy"
            @click="pickPreset(index)"
          >{{ preset.label }}</button>
        </div>
        <label v-if="emotionPresets[emotionPreset].intensity !== null" class="lang-row slider-row">
          <span>情感强度 / Intensity</span>
          <input type="range" min="0" max="100" step="5" v-model.number="emotionIntensity" :disabled="busy" @input="onIntensityInput" />
          <span class="intensity-value">{{ emotionIntensity }}</span>
        </label>
      </div>
      <label class="lang-row">
        <span>语速 / Speech rate</span>
        <select v-model="speechRate" :disabled="busy">
          <option v-for="opt in speechRateOptions" :key="opt.value" :value="opt.value">{{ opt.label }}</option>
        </select>
      </label>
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
.bd-page{max-width:760px;margin:5vh auto;padding:28px;color:#1e3a5f}.eyebrow{margin-top:40px;font-size:13px;letter-spacing:2px}h1{font-size:clamp(28px,5vw,42px)}section{background:#eef4fb;border-radius:24px;padding:28px;margin:28px 0}p{line-height:1.7}button{display:block;width:100%;padding:16px;margin-top:14px;border:0;border-radius:14px;background:#29528a;color:white;font-size:16px;cursor:pointer}button:disabled{opacity:.6;cursor:wait}.secondary{background:white;color:#29528a;border:1px solid #29528a}.lang-row{display:flex;align-items:center;gap:12px;margin-top:14px}.lang-row span{font-size:14px;font-weight:600}.lang-row select{flex:1;padding:10px 12px;border:1px solid #29528a;border-radius:10px;background:white;color:#1e3a5f;font-size:14px}.emotion-block{margin-top:6px}.emotion-tag{margin-left:auto;font-size:12px;background:#dce9f8;border-radius:8px;padding:4px 10px;color:#29528a}.emotion-presets{display:flex;gap:8px;margin-top:10px;flex-wrap:wrap}.emotion-presets .preset{width:auto;flex:1;min-width:120px;padding:10px 8px;margin-top:0;font-size:13px;border-radius:10px;background:white;color:#29528a;border:1px solid #b9cfe8}.emotion-presets .preset.active{background:#29528a;color:white;border-color:#29528a}.slider-row input[type=range]{flex:1;accent-color:#29528a}.intensity-value{min-width:32px;text-align:right;font-variant-numeric:tabular-nums}small{line-height:1.8}a{color:inherit}
</style>
