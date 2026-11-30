<script setup lang="ts">
// QueuePage (M9): real-concurrency waiting room for L3 digital-human sessions.
//
// Polls `GET /api/v1/sessions/queue/me` on the minna-core business API
// (:18110, configurable via VITE_MINNA_API_BASE). When the backend is
// unreachable it degrades to a local countdown demo so the promotion flow
// stays observable offline (dual-mode adapter rule).
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'

type QueueStatus = 'queued' | 'ready' | 'not_queued'

interface QueueStatusResponse {
  session_id: string | null
  status: QueueStatus
  queue_position: number | null
  ahead_count: number
}

const MINNA_API_BASE: string =
  (import.meta as unknown as { env: Record<string, string | undefined> }).env.VITE_MINNA_API_BASE ||
  'http://127.0.0.1:18110/api/v1'
const TOKEN_STORAGE_KEY = 'minna.access_token'
const POLL_INTERVAL_MS = 3000
const DEMO_PROMOTE_AFTER_TICKS = 3 // local demo: promote after ~3 polls

const route = useRoute()
const router = useRouter()
const { locale } = useI18n()

const messages = {
  'zh-CN': {
    title: '排队等候',
    subtitle: '数字人通话正在忙线，轮到你时会自动接入。',
    position: '你的位置',
    ahead: '前方 {n} 位家长在等候',
    waitingHint: '可以离开页面，排队状态会保留。',
    promotedTitle: '轮到你啦！',
    promotedDesc: 'Minna 已就绪，点击进入通话。欢迎语不计费，你第一次开口才开始计时。',
    enterCall: '进入通话',
    leftQueueTitle: '你不在队列中',
    leftQueueDesc: '排队已取消或已结束，可返回重新发起通话。',
    backToPrep: '返回通话准备',
    cancelQueue: '取消排队',
    cancelConfirm: '确定要放弃排队吗？取消后需要重新排队。',
    cancelled: '已退出排队',
    errorTitle: '排队状态获取失败',
    demoBadge: '本地演示模式（业务 API 不可达，倒计时模拟排队推进）',
    checking: '查询排队状态…',
  },
  'en-US': {
    title: 'Waiting queue',
    subtitle: 'The avatar is busy right now — you will be admitted automatically.',
    position: 'Your position',
    ahead: '{n} parent(s) ahead of you',
    waitingHint: 'You can leave this page; your spot is kept.',
    promotedTitle: 'Your turn!',
    promotedDesc: 'Minna is ready. The greeting is free — billing starts at your first spoken word.',
    enterCall: 'Enter call',
    leftQueueTitle: 'You are not in the queue',
    leftQueueDesc: 'The queue entry was cancelled or finished. Start a new call from the prep page.',
    backToPrep: 'Back to call prep',
    cancelQueue: 'Leave queue',
    cancelConfirm: 'Leave the queue? You will need to queue again.',
    cancelled: 'You left the queue',
    errorTitle: 'Failed to fetch queue status',
    demoBadge: 'Local demo mode (business API unreachable, countdown simulates promotion)',
    checking: 'Checking queue status…',
  },
} as const

type MsgKey = keyof (typeof messages)['zh-CN']
const m = computed<Record<MsgKey, string>>(() => messages[locale.value === 'zh-CN' ? 'zh-CN' : 'en-US'])

const token = ref<string>(localStorage.getItem(TOKEN_STORAGE_KEY) || '')
const demoMode = ref(false)
const status = ref<QueueStatus>('queued')
const queuePosition = ref<number | null>(1)
const aheadCount = ref(0)
const sessionId = ref<string | null>((route.query.session_id as string) || null)
const checking = ref(false)
const errorMsg = ref('')
const cancelled = ref(false)
let pollTimer: ReturnType<typeof setInterval> | null = null
let demoTicks = 0

const ready = computed(() => status.value === 'ready')
const leftQueue = computed(() => cancelled.value || status.value === 'not_queued')

async function callBusinessApi<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${MINNA_API_BASE}${path}`, {
    headers: {
      'Content-Type': 'application/json',
      ...(token.value ? { Authorization: `Bearer ${token.value}` } : {}),
    },
    ...init,
  })
  if (!res.ok) {
    const detail = await res.json().catch(() => null)
    const code = (detail as { detail?: { code?: string } } | null)?.detail?.code
    throw new Error(code ? `${code}` : `HTTP ${res.status}`)
  }
  return res.json() as Promise<T>
}

async function pollOnce(): Promise<void> {
  if (ready.value) return
  checking.value = true
  try {
    if (demoMode.value) {
      // Local adapter: countdown to promotion mirrors the FIFO promotion rule.
      demoTicks += 1
      if (demoTicks >= DEMO_PROMOTE_AFTER_TICKS) {
        status.value = 'ready'
        aheadCount.value = 0
        queuePosition.value = null
      } else {
        aheadCount.value = Math.max(0, DEMO_PROMOTE_AFTER_TICKS - demoTicks - 1)
        queuePosition.value = aheadCount.value + 1
      }
      return
    }
    const data = await callBusinessApi<QueueStatusResponse>('/sessions/queue/me')
    sessionId.value = data.session_id || sessionId.value
    status.value = data.status
    queuePosition.value = data.queue_position
    aheadCount.value = data.ahead_count
    errorMsg.value = ''
  } catch (err) {
    if (err instanceof TypeError) {
      // Backend unreachable -> degrade to the local demo state machine.
      demoMode.value = true
      errorMsg.value = err.message
    } else {
      errorMsg.value = err instanceof Error ? err.message : String(err)
    }
  } finally {
    checking.value = false
  }
}

function startPolling(): void {
  void pollOnce()
  pollTimer = setInterval(() => void pollOnce(), POLL_INTERVAL_MS)
}

function stopPolling(): void {
  if (pollTimer !== null) {
    clearInterval(pollTimer)
    pollTimer = null
  }
}

async function cancelQueue(): Promise<void> {
  if (!window.confirm(m.value.cancelConfirm)) return
  if (demoMode.value) {
    cancelled.value = true
    status.value = 'not_queued'
    stopPolling()
    return
  }
  try {
    if (sessionId.value) {
      await callBusinessApi(`/sessions/${sessionId.value}/cancel-queue`, { method: 'POST' })
    }
    cancelled.value = true
    status.value = 'not_queued'
    stopPolling()
  } catch (err) {
    errorMsg.value = err instanceof Error ? err.message : String(err)
  }
}

function backToPrep(): void {
  void router.push('/call-prep')
}

function enterCall(): void {
  const next = route.query.next
  if (typeof next === 'string' && next) {
    void router.push(next)
  }
}

onMounted(startPolling)
onUnmounted(stopPolling)
</script>

<template>
  <div class="min-h-screen bg-slate-950 text-slate-100">
    <main class="mx-auto flex w-full max-w-[560px] flex-col items-center gap-6 px-6 py-16 text-center">
      <span
        v-if="demoMode"
        data-testid="demo-badge"
        class="rounded bg-amber-500/15 px-2 py-1 text-xs text-amber-300"
      >{{ m.demoBadge }}</span>

      <!-- Waiting in queue -->
      <section
        v-if="status === 'queued' && !leftQueue"
        data-testid="queue-waiting"
        class="w-full rounded-xl border border-slate-800 bg-slate-900/60 p-8"
      >
        <div class="relative mx-auto h-24 w-24">
          <div class="absolute inset-0 animate-pulse rounded-full border-4 border-sky-500/30" />
          <div class="absolute inset-0 flex items-center justify-center text-3xl font-bold text-sky-300">
            {{ queuePosition ?? '—' }}
          </div>
        </div>
        <h1 class="mt-6 text-xl font-semibold">{{ m.title }}</h1>
        <p class="mt-2 text-sm text-slate-400">{{ m.subtitle }}</p>
        <p class="mt-4 text-sm text-slate-300">{{ m.ahead.replace('{n}', String(aheadCount)) }}</p>
        <p class="mt-1 text-xs text-slate-500">{{ m.waitingHint }}</p>
        <button
          type="button"
          class="mt-6 rounded border border-slate-600 px-4 py-2 text-sm hover:border-rose-400 hover:text-rose-300"
          @click="cancelQueue"
        >{{ m.cancelQueue }}</button>
      </section>

      <!-- Promoted: ready to enter -->
      <section
        v-if="ready"
        data-testid="queue-ready"
        class="w-full rounded-xl border border-emerald-700/60 bg-emerald-500/10 p-8"
      >
        <h1 class="text-xl font-semibold text-emerald-300">{{ m.promotedTitle }}</h1>
        <p class="mt-2 text-xs leading-relaxed text-emerald-200/80">{{ m.promotedDesc }}</p>
        <p v-if="sessionId" class="mt-2 font-mono text-xs text-slate-400">session_id: {{ sessionId }}</p>
        <button
          type="button"
          class="mt-5 rounded bg-emerald-600 px-6 py-2.5 text-sm font-semibold hover:bg-emerald-500"
          @click="enterCall"
        >{{ m.enterCall }}</button>
      </section>

      <!-- Not in queue / cancelled -->
      <section
        v-if="leftQueue"
        data-testid="queue-left"
        class="w-full rounded-xl border border-slate-800 bg-slate-900/60 p-8"
      >
        <h1 class="text-xl font-semibold">{{ cancelled ? m.cancelled : m.leftQueueTitle }}</h1>
        <p class="mt-2 text-sm text-slate-400">{{ m.leftQueueDesc }}</p>
        <button
          type="button"
          class="mt-5 rounded bg-sky-600 px-6 py-2.5 text-sm font-semibold hover:bg-sky-500"
          @click="backToPrep"
        >{{ m.backToPrep }}</button>
      </section>

      <p v-if="checking" class="text-xs text-slate-500">{{ m.checking }}</p>
      <p v-if="errorMsg && !demoMode" class="text-xs text-rose-400">{{ m.errorTitle }}: {{ errorMsg }}</p>
    </main>
  </div>
</template>
