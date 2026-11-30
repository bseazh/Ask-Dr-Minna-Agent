<script setup lang="ts">
// L3 queue page (Spec 05 Step 3, M9). When every avatar room is busy the first
// admit enqueues the parent; afterwards the page polls /sessions/queue/me every
// 5s — a hangup elsewhere promotes our row to ready and hands us the same
// session id (a re-admit would bounce off the M9 duplicate check). Leaving the
// queue is one tap and explicitly cancels the slot (PR #20 increment).
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import { getParentToken } from '../../services/parentAuth'
import {
  admitL3Call,
  cancelMyQueueEntry,
  finishL3Call,
  getMyQueueStatus,
  startEngineL3Call,
  type ParentApiError,
} from '../../services/sessionHooks'

const router = useRouter()
const { locale } = useI18n()
const zh = computed(() => locale.value.startsWith('zh'))

const POLL_INTERVAL_MS = 5000

const queuePosition = ref<number | null>(null)
const starting = ref(false)
const duplicateCall = ref(false)
const degraded = ref(false)
const degradedCopy = ref('')
const errorMessage = ref('')
const waiting = ref(true)

let pollTimer: ReturnType<typeof setInterval> | null = null

const peopleAhead = computed(() => (queuePosition.value && queuePosition.value > 0 ? queuePosition.value - 1 : 0))

const positionLine = computed(() => {
  if (queuePosition.value === null) {
    return zh.value ? '正在确认你的位置…' : 'Finding your place in line…'
  }
  if (peopleAhead.value === 0) {
    return zh.value ? '马上就到你了。' : 'You are next.'
  }
  return zh.value
    ? `你排在第 ${queuePosition.value} 位，前面还有 ${peopleAhead.value} 位家长。`
    : `You are number ${queuePosition.value} in line, ${peopleAhead.value} parent(s) ahead of you.`
})

function friendlyError(error: unknown): string {
  const apiError = error as ParentApiError
  if (apiError?.status === 409 || apiError?.code === 'DUPLICATE_ACTIVE_SESSION') {
    duplicateCall.value = true
    return zh.value
      ? '你已有一通视频通话在进行。一次只有一通视频通话，结束后再来就好。'
      : 'A video call is already running. One call at a time — come back after it ends.'
  }
  return zh.value ? '现在连接不上，请稍后再试。' : 'Cannot connect right now. Please try again later.'
}

async function handOff(sessionId: string) {
  // Same handoff as the prep page: release the prep row at 0 seconds so the
  // engine's own admit clears the M9 check, then mint the engine room.
  stopPolling()
  starting.value = true
  await finishL3Call(sessionId, 0, 'prep_gate').catch(() => {})
  const call = await startEngineL3Call('/parent')
  router.push(`/session/${call.engine_session_id}`)
}

async function pollAdmit() {
  if (starting.value || !waiting.value) return
  try {
    const admitted = await admitL3Call()
    errorMessage.value = ''
    if (admitted.status === 'degraded_audio') {
      stopPolling()
      degraded.value = true
      degradedCopy.value = admitted.copy_zh || ''
      return
    }
    if (admitted.status === 'queued') {
      queuePosition.value = admitted.queue_position ?? queuePosition.value
      return
    }
    await handOff(admitted.session_id)
  } catch (error) {
    errorMessage.value = friendlyError(error)
  } finally {
    starting.value = false
  }
}

/**
 * PR #20 increment: after the initial admit enqueued us, poll queue/me instead
 * of re-issuing admit — once the hangup hook promotes our row it is READY, and
 * a re-admit would bounce off the M9 duplicate check with a confusing error.
 */
async function pollQueueStatus() {
  if (starting.value || !waiting.value) return
  try {
    const status = await getMyQueueStatus()
    errorMessage.value = ''
    if (status.status === 'queued') {
      queuePosition.value = status.queue_position ?? queuePosition.value
      return
    }
    if (status.status === 'ready' && status.session_id) {
      await handOff(status.session_id)
      return
    }
    if (status.status === 'active') {
      // A live call already exists (e.g. opened in another tab).
      duplicateCall.value = true
      errorMessage.value = zh.value
        ? '你已有一通视频通话在进行。一次只有一通视频通话，结束后再来就好。'
        : 'A video call is already running. One call at a time — come back after it ends.'
      return
    }
    // 'none': our queued row vanished (server restart / purge) — re-enqueue.
    await pollAdmit()
  } catch (error) {
    errorMessage.value = friendlyError(error)
  }
}

function stopPolling() {
  waiting.value = false
  if (pollTimer) {
    clearInterval(pollTimer)
    pollTimer = null
  }
}

function leaveQueue() {
  stopPolling()
  // Explicitly drop the queue slot; fire-and-forget — navigation must win.
  void cancelMyQueueEntry().catch(() => {})
  router.push('/parent')
}

onMounted(() => {
  // Not covered by the catalog guard (router is platform-owned): enforce login.
  if (!getParentToken()) {
    router.replace({ path: '/login', query: { redirect: '/parent/queue' } })
    return
  }
  // The first admit enqueues us (or hands off / degrades right away); from
  // then on the lightweight queue/me poll tracks position and promotion.
  void pollAdmit()
  pollTimer = setInterval(pollQueueStatus, POLL_INTERVAL_MS)
})

onUnmounted(stopPolling)
</script>

<template>
  <main class="queue-page">
    <div class="queue-shell">
      <header class="queue-header">
        <p class="queue-kicker">Ask Dr Minna · L3</p>
        <h1 class="queue-title">{{ zh ? '排队等候' : 'Waiting in line' }}</h1>
        <p class="queue-sub">
          {{
            zh
              ? '现在通话的家长比较多，等一小会儿就好。'
              : 'A few parents are on a call right now; it will be your turn shortly.'
          }}
        </p>
      </header>

      <section v-if="waiting" class="queue-card" aria-live="polite">
        <div class="wave" :class="{ 'wave-live': waiting }">
          <span v-for="bar in 5" :key="bar" class="wave-bar" />
        </div>
        <p class="queue-position">{{ positionLine }}</p>
        <p class="queue-hint">
          {{
            zh
              ? '排到你的位置时，会自动进入通话，不需要一直盯着屏幕。'
              : 'When your turn comes the call starts by itself; you do not have to watch the screen.'
          }}
        </p>
      </section>

      <section v-if="degraded" class="queue-degraded">
        <p class="degraded-copy">{{ degradedCopy }}</p>
        <button type="button" class="primary" @click="router.push('/parent/voice')">
          {{ zh ? '继续语音聊天' : 'Continue with voice chat' }}
        </button>
      </section>

      <p v-if="duplicateCall" class="queue-notice" role="alert">{{ errorMessage }}</p>
      <p v-else-if="errorMessage" class="queue-error" role="alert">{{ errorMessage }}</p>

      <div class="queue-footer">
        <button type="button" class="ghost" @click="leaveQueue">
          {{ zh ? '返回首页' : 'Back home' }}
        </button>
        <p class="queue-footnote">
          {{ zh ? '排队不扣时间，计时从你开口说话开始。' : 'Waiting costs nothing; the clock starts when you speak.' }}
        </p>
      </div>
    </div>
  </main>
</template>

<style scoped>
/* Soft green on cream white, 375px mobile-first (same family as /parent/voice). */
.queue-page {
  min-height: 100vh;
  background: #f6f1e7;
  color: #33413a;
  font-family: 'Inter', system-ui, -apple-system, sans-serif;
}

.queue-shell {
  margin: 0 auto;
  display: flex;
  min-height: 100vh;
  max-width: 375px;
  flex-direction: column;
  padding: 24px 16px 28px;
}

.queue-header {
  border-bottom: 1px solid #e2dbc9;
  padding-bottom: 14px;
}

.queue-kicker {
  font-size: 11px;
  letter-spacing: 0.18em;
  text-transform: uppercase;
  color: #7d8a80;
  margin: 0;
}

.queue-title {
  font-size: 21px;
  font-weight: 700;
  color: #2f5243;
  margin: 6px 0 6px;
}

.queue-sub {
  font-size: 13px;
  line-height: 1.6;
  color: #6b7a70;
  margin: 0;
}

.queue-card {
  margin-top: 20px;
  border: 1px solid #e2dbc9;
  border-radius: 16px;
  background: #fffdf7;
  padding: 22px 16px;
  text-align: center;
}

.wave {
  display: flex;
  align-items: flex-end;
  justify-content: center;
  gap: 5px;
  height: 30px;
}

.wave-bar {
  width: 5px;
  height: 8px;
  border-radius: 3px;
  background: #9db8a6;
}

.wave-live .wave-bar {
  animation: wave-bounce 900ms ease-in-out infinite;
  background: #4d8168;
}

.wave-live .wave-bar:nth-child(2) {
  animation-delay: 120ms;
}
.wave-live .wave-bar:nth-child(3) {
  animation-delay: 240ms;
}
.wave-live .wave-bar:nth-child(4) {
  animation-delay: 360ms;
}
.wave-live .wave-bar:nth-child(5) {
  animation-delay: 480ms;
}

@keyframes wave-bounce {
  0%,
  100% {
    height: 8px;
  }
  50% {
    height: 28px;
  }
}

.queue-position {
  margin: 14px 0 0;
  font-size: 14px;
  color: #2f5243;
  font-weight: 600;
}

.queue-hint {
  margin: 10px 0 0;
  font-size: 12px;
  line-height: 1.6;
  color: #93a096;
}

.queue-degraded {
  margin-top: 20px;
}

.degraded-copy {
  margin: 0 0 12px;
  font-size: 13px;
  line-height: 1.6;
  color: #4d5b52;
  text-align: center;
}

.primary {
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

.queue-notice,
.queue-error {
  margin: 14px 0 0;
  font-size: 12px;
  line-height: 1.6;
  text-align: center;
}

.queue-notice {
  color: #8a6d3b;
}

.queue-error {
  color: #a4543f;
}

.queue-footer {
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

.queue-footnote {
  margin: 0;
  font-size: 11px;
  color: #93a096;
  text-align: center;
}
</style>
