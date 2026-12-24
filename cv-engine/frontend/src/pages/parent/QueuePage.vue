<script setup lang="ts">
// L3 queue page (Spec 05 Step 3, M9), restyled B10 (2026-12-24) to the
// client-approved 「连接中断与排队」 card language (07_WEBSITE d17): hourglass
// icon + big wait line 「等 N 分钟 · 前面还有 N 位」 + outline 「先看看育儿视频」
// → /parent/library + outline 「返回首页」. NEW offline state (window
// online/offline listeners): while offline the card swaps to the reference
// offline card (icon-wifi-off + 「不好意思，网络断了一下…」 + solid 「重新连接」);
// coming back online restores the queue view (listeners removed on unmount).
//
// When every avatar room is busy the first admit enqueues the parent;
// afterwards the page polls /sessions/queue/me every 5s — a hangup elsewhere
// promotes our row to ready and hands us the same session id (a re-admit would
// bounce off the M9 duplicate check). Leaving the queue is one tap and
// explicitly cancels the slot (PR #20 increment). All of that behaviour is
// preserved untouched — this was a reskin + the offline state only.
import { computed, onMounted, onUnmounted, ref } from 'vue'
import ParentHeader from '../../components/parent/ParentHeader.vue'
import { useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
// 参考资产（A1 拷入 src/assets/ref，保留参考原名）：d17 沙漏 + 断网图标。
import hourglassUrl from '../../assets/ref/icon-hourglass.png'
import wifiOffUrl from '../../assets/ref/icon-wifi-off.png'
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

// B10：离线态（window online/offline 事件，参考稿 d17 左卡）。恢复联网即回到
// 排队视图；卸载时移除监听。
const isOffline = ref(false)

function onOffline(): void {
  isOffline.value = true
}

function onOnline(): void {
  isOffline.value = false
}

let pollTimer: ReturnType<typeof setInterval> | null = null

const peopleAhead = computed(() => (queuePosition.value && queuePosition.value > 0 ? queuePosition.value - 1 : 0))

// d17.r 口径：等候分钟按排队位估算（参考稿样例=第 3 位约等 3 分钟）；
// 没排上（null）时显示「正在确认你的位置…」，快轮到（0 位在前）时显示「马上就到你了」。
const waitLine = computed(() => {
  if (queuePosition.value === null) return t('parent.queue.finding')
  if (peopleAhead.value === 0) return t('parent.queue.next')
  return t('parent.queue.waitLine', { min: queuePosition.value, ahead: peopleAhead.value })
})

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

/** B10：离线卡的「重新连接」——立即再试一次轮询（在线后 5s 轮询也会自动恢复）。 */
function reconnect(): void {
  if (!waiting.value || starting.value) return
  void pollQueueStatus()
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
  // B10 offline listeners: the offline card swaps in instantly on the event,
  // the queue view returns as soon as connectivity is back.
  isOffline.value = !window.navigator.onLine
  window.addEventListener('offline', onOffline)
  window.addEventListener('online', onOnline)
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

onUnmounted(() => {
  window.removeEventListener('offline', onOffline)
  window.removeEventListener('online', onOnline)
  stopPolling()
})
</script>

<template>
  <main class="queue-page">
    <ParentHeader />

    <div class="queue-body">
      <!-- B10 离线态（d17 左卡）：断网时整卡换入，联网即回到排队视图 -->
      <section v-if="isOffline" class="offline-card" role="alert">
        <img class="state-icon" :src="wifiOffUrl" alt="" aria-hidden="true" />
        <p class="offline-msg">{{ t('parent.queue.offlineMsg') }}</p>
        <p class="state-small">{{ t('parent.queue.reconnecting') }}</p>
        <button type="button" class="solid-button" @click="reconnect">
          {{ t('parent.queue.reconnect') }}
        </button>
        <button type="button" class="outline-button" @click="leaveQueue">
          {{ t('parent.prep.backHome') }}
        </button>
      </section>

      <!-- 排队态（d17 右卡）：沙漏 + 大字等位行 + 描边「先看看育儿视频」 -->
      <section v-else-if="waiting" class="queue-card" aria-live="polite">
        <img class="state-icon" :src="hourglassUrl" alt="" aria-hidden="true" />
        <p class="queue-waitline">{{ waitLine }}</p>
        <p v-if="queuePosition !== null && peopleAhead > 0" class="queue-position">
          {{ positionLine }}
        </p>
        <p class="queue-hint">{{ t('parent.queue.hint') }}</p>
        <button
          type="button"
          class="outline-button browse-videos"
          @click="router.push('/parent/library')"
        >
          {{ t('parent.queue.browseVideos') }}
        </button>
        <button type="button" class="outline-button" @click="leaveQueue">
          {{ t('parent.prep.backHome') }}
        </button>
        <p class="queue-footnote">{{ t('parent.queue.footnote') }}</p>
      </section>

      <section v-if="degraded" class="queue-degraded">
        <p class="degraded-copy">{{ degradedCopy }}</p>
        <button type="button" class="solid-button" @click="router.push('/parent/voice')">
          {{ t('parent.prep.continueVoice') }}
        </button>
      </section>

      <p v-if="duplicateCall && !isOffline" class="queue-notice" role="alert">{{ errorMessage }}</p>
      <p v-else-if="errorMessage && !isOffline" class="queue-error" role="alert">{{ errorMessage }}</p>
    </div>
  </main>
</template>

<style scoped>
/* 手机版式在前（参考稿 d17 仅桌面稿；移动按同一卡片语言堆叠）；≥1280 切 d17
   桌面版式（1440×810：单卡居中 646 宽，双稿并排里的右卡=排队、左卡=离线）。 */
.queue-page {
  min-height: 100vh;
  background: radial-gradient(ellipse at 50% 40%, var(--color-queue-page-hero) 0%, var(--color-queue-page) 100%);
  color: var(--color-heading);
  font-family: var(--font-sans);
}

.queue-body {
  max-width: 390px;
  margin: 0 auto;
  box-sizing: border-box;
  padding: 32px 16px 40px;
}

/* ---- 排队卡 / 离线卡（d17 CARD：#fbf9f6 r40 柔阴影） ---- */
.queue-card,
.offline-card {
  box-sizing: border-box;
  border-radius: 24px;
  background: var(--color-queue-card);
  box-shadow: var(--shadow-queue-card);
  padding: 32px 24px 28px;
  text-align: center;
}

.state-icon {
  display: block;
  width: 64px;
  height: auto;
  margin: 0 auto;
  object-fit: contain;
}

.queue-waitline {
  margin: 20px 0 0;
  font-size: 24px;
  line-height: 1.5;
  font-weight: 600;
  color: var(--color-heading);
  overflow-wrap: anywhere;
}

.queue-position {
  margin: 8px 0 0;
  font-size: 14px;
  line-height: 1.6;
  color: var(--color-queue-small);
}

.queue-hint {
  margin: 12px 0 0;
  font-size: 14px;
  line-height: 1.7;
  color: var(--color-secondary);
}

.queue-footnote {
  margin: 16px 0 0;
  font-size: 12px;
  line-height: 1.6;
  color: var(--color-queue-small);
}

/* ---- 按钮（d17：实心鼠尾草 r38 / 描边 r38，纵向堆叠间距 24px） ---- */
.solid-button,
.outline-button {
  display: block;
  width: 100%;
  height: 54px;
  margin: 20px auto 0;
  border-radius: 27px;
  font-family: inherit;
  font-size: 17px;
  cursor: pointer;
}

.solid-button {
  border: none;
  background: var(--color-queue-btn);
  color: var(--color-on-sage);
}

.solid-button:active {
  background: var(--color-primary-active);
}

.outline-button {
  border: 1.5px solid var(--color-queue-outline);
  background: transparent;
  color: var(--color-queue-outline-text);
}

/* ---- 离线卡文字（d17.l-msg 33/50、l-small 27/34） ---- */
.offline-msg {
  margin: 20px 0 0;
  font-size: 19px;
  line-height: 1.55;
  color: var(--color-heading);
}

.state-small {
  margin: 12px 0 0;
  font-size: 14px;
  line-height: 1.6;
  color: var(--color-queue-small);
}

/* ---- 降级态（保留既有行为：换语音继续） ---- */
.queue-degraded {
  margin-top: 20px;
}

.degraded-copy {
  margin: 0 0 12px;
  font-size: 14px;
  line-height: 1.7;
  color: var(--color-secondary);
  text-align: center;
}

/* ---- 重复通话提醒 / 错误（离线时交给离线卡，不再重复喊话） ---- */
.queue-notice,
.queue-error {
  margin: 16px 0 0;
  font-size: 13px;
  line-height: 1.6;
  text-align: center;
}

.queue-notice {
  color: var(--color-warn);
}

.queue-error {
  color: var(--color-urgent);
}

/* ============================== 桌面 d17（≥1280） ============================== */
@media (min-width: 1280px) {
  .queue-body {
    max-width: 646px;
    padding: 86px 0 72px;
  }

  /* d17.card-r 646×646 r40 */
  .queue-card,
  .offline-card {
    border-radius: 40px;
    padding: 63px 106px 64px;
    min-height: 646px;
    box-sizing: border-box;
  }

  /* d17.icon-hourglass 86×119 / icon-wifi-off 130×102 */
  .queue-card .state-icon {
    width: 86px;
    height: 119px;
  }

  .offline-card .state-icon {
    width: 130px;
    height: 102px;
  }

  /* d17.r-msg 30/45.5 / l-msg 33/50 */
  .queue-waitline {
    margin-top: 40px;
    font-size: 30px;
    line-height: 1.5;
    font-weight: 400;
  }

  .offline-msg {
    margin-top: 40px;
    font-size: 33px;
    line-height: 50px;
  }

  .queue-position {
    margin-top: 10px;
    font-size: 18px;
  }

  .queue-hint {
    margin-top: 17px;
    font-size: 19px;
    line-height: 1.7;
  }

  /* d17.r-small 27.5/36 / l-small 27/34 */
  .state-small {
    margin-top: 17px;
    font-size: 27px;
    line-height: 34px;
  }

  .queue-footnote {
    margin-top: 18px;
    font-size: 14px;
  }

  /* d17.r-btn1 434×76 r38 / r-btn2 434×77 r38，纵向间距 24px */
  .solid-button,
  .outline-button {
    width: 434px;
    max-width: 100%;
    height: 76px;
    margin-top: 24px;
    border-radius: 38px;
    font-size: 26px;
  }

  .outline-button {
    border: 2px solid var(--color-queue-outline);
  }

  .browse-videos {
    margin-top: 44px;
  }

  .degraded-copy {
    font-size: 18px;
  }

  .queue-notice,
  .queue-error {
    font-size: 16px;
  }
}

@media (prefers-reduced-motion: reduce) {
  .solid-button:active {
    transition: none;
  }
}
</style>
