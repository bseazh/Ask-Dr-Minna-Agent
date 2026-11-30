<script setup lang="ts">
// L3 digital-human prep page (Spec 05 Step 3, M4). Fixed copy explains what a
// video call costs BEFORE the parent spends any of the monthly 20 minutes:
// lip-sync video, the monthly minute pool, and the "clock starts on your first
// spoken word" rule (the greeting is free).
//
// 开始通话 -> POST /sessions/admit {avatar_video}:
//   ready          -> close the prep admit row at 0s, mint the engine room,
//                     hop to /session/:id (engine hooks own the ledger there)
//   queued         -> /parent/queue (QueuePage polls the same admit)
//   degraded_audio -> free audio fallback options, never a dead end
//   409 DUPLICATE_ACTIVE_SESSION -> gentle "one call at a time" notice
//
// The prep admit row is ended at 0 seconds right after admission so the M9
// one-active-call check cannot reject the engine's own hook admit; the real
// deduction lives on the engine session id only.
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import { getParentToken } from '../../services/parentAuth'
import {
  admitL3Call,
  finishL3Call,
  getMyLedger,
  startEngineL3Call,
  type ParentApiError,
} from '../../services/sessionHooks'

const router = useRouter()
const { locale } = useI18n()
const zh = computed(() => locale.value.startsWith('zh'))

const preparing = ref(false)
const remainingSeconds = ref<number | null>(null)
const duplicateCall = ref(false)
const degraded = ref(false)
const degradedCopy = ref('')
const errorMessage = ref('')

const remainingText = computed(() => {
  if (remainingSeconds.value === null) return ''
  const total = Math.max(0, remainingSeconds.value)
  const minutes = Math.floor(total / 60)
  const seconds = total % 60
  if (minutes > 0) {
    return zh.value ? `本月面对面分钟剩余 ${minutes} 分 ${seconds} 秒` : `${minutes}m ${seconds}s of face-to-face minutes left this month`
  }
  return zh.value ? `本月面对面分钟剩余 ${seconds} 秒` : `${seconds}s of face-to-face minutes left this month`
})

function friendlyError(error: unknown): string {
  const apiError = error as ParentApiError
  if (apiError?.status === 409 || apiError?.code === 'DUPLICATE_ACTIVE_SESSION') {
    duplicateCall.value = true
    return zh.value
      ? '你已有一通视频通话在进行。一次只有一通视频通话，结束后再来就好。'
      : 'A video call is already running. One call at a time — come back after it ends.'
  }
  if (apiError?.status === 401) return zh.value ? '登录状态已过期，请重新登录。' : 'Your session expired. Please sign in again.'
  return zh.value ? '现在连接不上，请稍后再试。' : 'Cannot connect right now. Please try again later.'
}

async function startCall() {
  if (preparing.value) return
  preparing.value = true
  errorMessage.value = ''
  duplicateCall.value = false
  degraded.value = false
  try {
    const admitted = await admitL3Call()
    remainingSeconds.value = admitted.remaining_seconds
    if (admitted.status === 'degraded_audio') {
      degraded.value = true
      degradedCopy.value = admitted.copy_zh || ''
      return
    }
    if (admitted.status === 'queued') {
      router.push('/parent/queue')
      return
    }
    // ready: close the prep row at 0s so the engine hook admit is never
    // rejected as a duplicate, then mint the engine room.
    await finishL3Call(admitted.session_id, 0, 'prep_gate').catch(() => {})
    const call = await startEngineL3Call('/parent')
    router.push(`/session/${call.engine_session_id}`)
  } catch (error) {
    errorMessage.value = friendlyError(error)
  } finally {
    preparing.value = false
  }
}

onMounted(async () => {
  // /parent/call-prep is not covered by the catalog guard (router is owned by
  // the platform track), so the page enforces the parent login itself.
  if (!getParentToken()) {
    router.replace({ path: '/login', query: { redirect: '/parent/call-prep' } })
    return
  }
  try {
    const ledger = await getMyLedger()
    remainingSeconds.value = ledger.remaining_seconds
  } catch {
    // Balance is informational here; the admit re-checks it server-side.
  }
})
</script>

<template>
  <main class="prep-page">
    <div class="prep-shell">
      <header class="prep-header">
        <p class="prep-kicker">Ask Dr Minna · L3</p>
        <h1 class="prep-title">{{ zh ? '和 Minna 视频通话' : 'Video call with Minna' }}</h1>
        <p class="prep-sub">
          {{
            zh
              ? 'Minna 会用嘴型和你说面对面的话。'
              : 'Minna talks with you face to face, lip-synced to her voice.'
          }}
        </p>
        <p v-if="remainingText" class="prep-balance">{{ remainingText }}</p>
      </header>

      <section class="prep-rules" aria-live="polite">
        <div class="rule">
          <span class="rule-index">1</span>
          <p class="rule-text">
            {{ zh ? '每个月有 20 分钟视频通话时间。' : 'You get 20 minutes of video call each month.' }}
          </p>
        </div>
        <div class="rule">
          <span class="rule-index">2</span>
          <p class="rule-text">
            {{
              zh
                ? '从你第一次开口说话才开始计时，Minna 的问候语不算时间。'
                : 'The clock starts on your first spoken word; Minna\'s greeting is free.'
            }}
          </p>
        </div>
        <div class="rule">
          <span class="rule-index">3</span>
          <p class="rule-text">
            {{
              zh
                ? '快用完时会提前提醒你；用完之后还可以继续免费的语音聊天。'
                : 'We remind you before time runs out; free voice chat continues afterwards.'
            }}
          </p>
        </div>
      </section>

      <section v-if="degraded" class="prep-degraded">
        <p class="degraded-copy">{{ degradedCopy }}</p>
        <button type="button" class="primary" @click="router.push('/parent/voice')">
          {{ zh ? '继续语音聊天' : 'Continue with voice chat' }}
        </button>
      </section>

      <button
        v-else
        type="button"
        class="primary"
        :disabled="preparing"
        @click="startCall"
      >
        {{ preparing ? (zh ? '正在准备通话…' : 'Preparing your call…') : zh ? '开始通话' : 'Start the call' }}
      </button>

      <p v-if="duplicateCall" class="prep-notice" role="alert">{{ errorMessage }}</p>
      <p v-else-if="errorMessage" class="prep-error" role="alert">{{ errorMessage }}</p>

      <div class="prep-footer">
        <button type="button" class="ghost" @click="router.push('/parent')">
          {{ zh ? '返回首页' : 'Back home' }}
        </button>
        <p class="prep-hint">
          {{
            zh
              ? '通话免费开始，计时只算你说话的时间。'
              : 'Starting the call is free; only your speaking time is counted.'
          }}
        </p>
      </div>
    </div>
  </main>
</template>

<style scoped>
/* Soft green on cream white, 375px mobile-first (same family as /parent/voice). */
.prep-page {
  min-height: 100vh;
  background: #f6f1e7;
  color: #33413a;
  font-family: 'Inter', system-ui, -apple-system, sans-serif;
}

.prep-shell {
  margin: 0 auto;
  display: flex;
  min-height: 100vh;
  max-width: 375px;
  flex-direction: column;
  padding: 24px 16px 28px;
}

.prep-header {
  border-bottom: 1px solid #e2dbc9;
  padding-bottom: 14px;
}

.prep-kicker {
  font-size: 11px;
  letter-spacing: 0.18em;
  text-transform: uppercase;
  color: #7d8a80;
  margin: 0;
}

.prep-title {
  font-size: 21px;
  font-weight: 700;
  color: #2f5243;
  margin: 6px 0 6px;
}

.prep-sub {
  font-size: 13px;
  line-height: 1.6;
  color: #6b7a70;
  margin: 0;
}

.prep-balance {
  font-size: 12px;
  color: #3f7a5e;
  margin: 10px 0 0;
}

.prep-rules {
  margin-top: 16px;
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.rule {
  display: flex;
  align-items: flex-start;
  gap: 10px;
  border: 1px solid #e2dbc9;
  border-radius: 14px;
  background: #fffdf7;
  padding: 12px 14px;
}

.rule-index {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 20px;
  height: 20px;
  flex: none;
  border-radius: 999px;
  background: #dcebdd;
  color: #2f5243;
  font-size: 11px;
  font-weight: 700;
}

.rule-text {
  margin: 0;
  font-size: 13px;
  line-height: 1.6;
  color: #4d5b52;
}

.primary {
  margin-top: 20px;
  width: 100%;
  min-height: 50px;
  border: none;
  border-radius: 999px;
  background: #3f7a5e;
  color: #fffdf7;
  font-size: 15px;
  font-weight: 600;
  cursor: pointer;
}

.primary:disabled {
  background: #c3cdc5;
  cursor: not-allowed;
}

.prep-degraded {
  margin-top: 20px;
}

.degraded-copy {
  margin: 0 0 12px;
  font-size: 13px;
  line-height: 1.6;
  color: #4d5b52;
  text-align: center;
}

.prep-notice,
.prep-error {
  margin: 12px 0 0;
  font-size: 12px;
  line-height: 1.6;
  text-align: center;
}

.prep-notice {
  color: #8a6d3b;
}

.prep-error {
  color: #a4543f;
}

.prep-footer {
  margin-top: auto;
  padding-top: 20px;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 10px;
}

.ghost {
  border: 1px solid #cfd8cf;
  border-radius: 999px;
  background: transparent;
  color: #4d5b52;
  font-size: 13px;
  padding: 10px 18px;
  cursor: pointer;
}

.prep-hint {
  margin: 0;
  font-size: 11px;
  color: #93a096;
  text-align: center;
}
</style>
