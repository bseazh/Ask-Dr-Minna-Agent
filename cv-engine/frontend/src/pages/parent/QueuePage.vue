<script setup lang="ts">
// L3 queue page (Spec 05 Step 3, M9). When every avatar room is busy the first
// admit enqueues the parent; afterwards the page polls /sessions/queue/me every
// 5s — a hangup elsewhere promotes our row to ready and hands us the same
// session id (a re-admit would bounce off the M9 duplicate check). Leaving the
// queue is one tap and explicitly cancels the slot (PR #20 increment).
import { computed, onMounted, onUnmounted, ref } from 'vue'
import ParentHeader from '../../components/parent/ParentHeader.vue'
import { useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import { getParentToken } from '../../services/parentAuth'
import {
  admitL3Call,
  cancelMyQueueEntry,
  getMyQueueStatus,
  startEngineL3Call,
  type ParentApiError,
} from '../../services/sessionHooks'

const router = useRouter()
const { locale, t } = useI18n()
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
  if (queuePosition.value === null) return t('parent.queue.finding')
  if (peopleAhead.value === 0) return t('parent.queue.next')
  return t('parent.queue.position', { n: queuePosition.value, ahead: peopleAhead.value })
})

function friendlyError(error: unknown): string {
  const apiError = error as ParentApiError
  if (apiError?.status === 0) return t('u.netOffline')
  if (apiError?.status === 409 || apiError?.code === 'DUPLICATE_ACTIVE_SESSION') {
    duplicateCall.value = true
    return t('parent.prep.errDuplicate')
  }
  return t('parent.prep.errConnect')
}

async function handOff(sessionId: string) {
  // Wave 10 M-E2: hand off to the cream parent call stage.
  // Phase 6 (FR-026/FR-027): the session-center row stays ACTIVE and rides
  // the LiveKit room as conversation_id — the voice-agent reports the ledger
  // lifecycle against it (first utterance / pause / tick / finish). Finishing
  // it here would leave the call with no ledger target.
  stopPolling()
  starting.value = true
  const call = await startEngineL3Call('/parent', sessionId)
  router.push(`/parent/avatar-call/${call.engine_session_id}`)
}

async function pollAdmit() {
  if (starting.value || !waiting.value) return
  try {
    const admitted = await admitL3Call()
    errorMessage.value = ''
    if (admitted.status === 'degraded_audio') {
      stopPolling()
      degraded.value = true
      degradedCopy.value = zh.value ? admitted.copy_zh || t('parent.prep.degradedFallback') : t('parent.prep.degradedFallback')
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
      errorMessage.value = t('parent.prep.errDuplicate')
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
  <ParentHeader />
  <main class="queue-page">
    <div class="queue-shell">
      <header class="queue-header">
        <p class="queue-kicker">Ask Dr Minna · L3</p>
        <h1 class="queue-title">{{ t('parent.queue.title') }}</h1>
        <p class="queue-sub">{{ t('parent.queue.sub') }}</p>
      </header>

      <section v-if="waiting" class="queue-card" aria-live="polite">
        <div class="wave" :class="{ 'wave-live': waiting }">
          <span v-for="bar in 5" :key="bar" class="wave-bar" />
        </div>
        <p class="queue-position">{{ positionLine }}</p>
        <p class="queue-hint">{{ t('parent.queue.hint') }}</p>
        <button type="button" class="browse-videos" @click="router.push('/parent/library')">
          {{ t('parent.queue.browseVideos') }}
        </button>
      </section>

      <section v-if="degraded" class="queue-degraded">
        <p class="degraded-copy">{{ degradedCopy }}</p>
        <button type="button" class="primary" @click="router.push('/parent/voice')">
          {{ t('parent.prep.continueVoice') }}
        </button>
      </section>

      <p v-if="duplicateCall" class="queue-notice" role="alert">{{ errorMessage }}</p>
      <p v-else-if="errorMessage" class="queue-error" role="alert">{{ errorMessage }}</p>

      <div class="queue-footer">
        <button type="button" class="ghost" @click="leaveQueue">
          {{ t('parent.prep.backHome') }}
        </button>
        <p class="queue-footnote">{{ t('parent.queue.footnote') }}</p>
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

.browse-videos {
  margin: 12px auto 0;
  display: block;
  border: 1px solid #3d5d49;
  border-radius: 999px;
  background: #fffdf5;
  padding: 10px 18px;
  font-size: 13px;
  font-family: inherit;
  color: #3d5d49;
  cursor: pointer;
}

.queue-footnote {
  margin: 0;
  font-size: 11px;
  color: #93a096;
  text-align: center;
}
</style>
