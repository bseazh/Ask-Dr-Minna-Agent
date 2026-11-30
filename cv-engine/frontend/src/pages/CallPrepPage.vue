<script setup lang="ts">
// CallPrepPage (M4): pre-call briefing & session admission for the 3-stage
// ladder (L1 text -> L2 web voice -> L3 digital human).
//
// Talks to the minna-core business API (:18110), not the Go engine. The base
// URL is configurable via VITE_MINNA_API_BASE; when the backend is unreachable
// the page degrades to a local demo state machine so the admission / queue /
// zero-balance flows stay testable offline (dual-mode adapter rule).
import { computed, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'

type AdmissionMode = 'text' | 'audio_only' | 'avatar_video'
type AdmitStatus = 'ready' | 'queued' | 'degraded_audio'

interface AdmitResponse {
  session_id?: string
  mode?: AdmissionMode
  status: AdmitStatus
  queue_position?: number
  ahead_count?: number
  remaining_seconds?: number
  suggested_action?: string
  copy_zh?: string
  timer_started?: boolean
}

const MINNA_API_BASE: string =
  (import.meta as unknown as { env: Record<string, string | undefined> }).env.VITE_MINNA_API_BASE ||
  'http://127.0.0.1:18110/api/v1'
const TOKEN_STORAGE_KEY = 'minna.access_token'
const TEST_OTP = '123456' // fixed OTP of the local auth adapter

const route = useRoute()
const router = useRouter()
const { locale } = useI18n()

const messages = {
  'zh-CN': {
    title: '和 Minna 博士通话',
    subtitle: '通话前请确认下面的说明，选择你想要的聊天方式。',
    login: '家长登录',
    phoneLabel: '手机号',
    otpLabel: '验证码',
    otpHint: '本地测试验证码固定为 123456',
    loginButton: '登录并同意免责声明',
    loggedIn: '已登录（已同意免责声明）',
    balance: '本月面对面剩余',
    balanceUnit: '分钟',
    balanceFree: '免费额度已用完，仍可无限畅聊文字与语音。',
    modeTitle: '选择聊天方式',
    modeText: '文字聊天',
    modeTextDesc: '打字和 Minna 博士聊，完全免费。',
    modeAudio: '网页语音',
    modeAudioDesc: '像打电话一样说话，完全免费。',
    modeAvatar: '数字人视频',
    modeAvatarDesc: '百度 2D 数字人面对面，每月 20 分钟。',
    rulesTitle: '计费规则（请阅读）',
    rule1: '数字人欢迎语播报期间不计费，从你第一次开口说话才开始计时。',
    rule2: '查看工具箱演示或下载 PDF 时计时会自动暂停，回来后手动恢复。',
    rule3: '剩 2 分钟时 Minna 会口播提醒你一次。',
    rule4: '本月分钟用完会自动切换成免费语音，聊天不中断。',
    startCall: '开始通话',
    calling: '接入中…',
    readyTitle: '已接通，Minna 在等你开口',
    readyDesc: '欢迎语不计费。你第一次说话时才开始计时。',
    enterSession: '进入通话',
    queuedTitle: '当前数字人忙线，你已在队列中',
    aheadCount: '前方还有 {n} 位家长',
    yourTurn: '轮到你啦，正在接入…',
    viewQueue: '查看排队状态',
    degradedTitle: '这个月的面对面时间用完了',
    degradedDesc: '可以马上转成免费语音，Minna 还在听。',
    continueAudio: '继续语音聊天',
    goHome: '返回首页',
    errorTitle: '出错了',
    demoBadge: '本地演示模式（业务 API 不可达，状态机本地模拟）',
    retryOnline: '重试连接业务 API',
  },
  'en-US': {
    title: 'Talk with Dr. Minna',
    subtitle: 'Please review the notes below and pick how you want to chat.',
    login: 'Parent sign-in',
    phoneLabel: 'Phone number',
    otpLabel: 'Code',
    otpHint: 'Local test code is fixed at 123456',
    loginButton: 'Sign in & accept disclaimer',
    loggedIn: 'Signed in (disclaimer accepted)',
    balance: 'Face-to-face minutes left',
    balanceUnit: 'min',
    balanceFree: 'Free quota used up — text and voice stay unlimited.',
    modeTitle: 'Choose how to chat',
    modeText: 'Text chat',
    modeTextDesc: 'Type to Dr. Minna. Always free.',
    modeAudio: 'Web voice',
    modeAudioDesc: 'Talk like a phone call. Always free.',
    modeAvatar: 'Digital human video',
    modeAvatarDesc: 'Baidu 2D avatar face-to-face. 20 min per month.',
    rulesTitle: 'Billing rules (please read)',
    rule1: 'The avatar greeting is never billed; the timer starts at your first spoken word.',
    rule2: 'Watching a toolbox demo or downloading a PDF pauses the timer; resume manually.',
    rule3: 'Minna speaks a reminder when 2 minutes are left.',
    rule4: 'When the monthly minutes run out, the call smoothly switches to free voice.',
    startCall: 'Start call',
    calling: 'Connecting…',
    readyTitle: 'Connected — Minna is waiting for you',
    readyDesc: 'The greeting is free. Billing starts when you first speak.',
    enterSession: 'Enter call',
    queuedTitle: 'Avatar is busy — you are in the queue',
    aheadCount: '{n} parent(s) ahead of you',
    yourTurn: 'Your turn — connecting…',
    viewQueue: 'View queue status',
    degradedTitle: 'Monthly face-to-face minutes are used up',
    degradedDesc: 'Switch to free voice now — Minna is still listening.',
    continueAudio: 'Continue with voice',
    goHome: 'Back to home',
    errorTitle: 'Something went wrong',
    demoBadge: 'Local demo mode (business API unreachable, state machine simulated)',
    retryOnline: 'Retry business API',
  },
} as const

type MsgKey = keyof (typeof messages)['zh-CN']
const m = computed<Record<MsgKey, string>>(() => messages[locale.value === 'zh-CN' ? 'zh-CN' : 'en-US'])

// ── state ──
const demoMode = ref(false)
const token = ref<string>(localStorage.getItem(TOKEN_STORAGE_KEY) || '')
const phone = ref('')
const otp = ref(TEST_OTP)
const authBusy = ref(false)
const balanceSeconds = ref<number | null>(null)
const selectedMode = ref<AdmissionMode>('avatar_video')
const admitting = ref(false)
const errorMsg = ref('')
const admitted = ref<AdmitResponse | null>(null)
const degraded = ref<AdmitResponse | null>(null)
const demoQueueAhead = ref(0)

const balanceMinutes = computed(() =>
  balanceSeconds.value === null ? null : Math.floor(balanceSeconds.value / 60),
)

const modeOptions = computed(() => [
  { value: 'text' as AdmissionMode, label: m.value.modeText, desc: m.value.modeTextDesc, free: true },
  { value: 'audio_only' as AdmissionMode, label: m.value.modeAudio, desc: m.value.modeAudioDesc, free: true },
  { value: 'avatar_video' as AdmissionMode, label: m.value.modeAvatar, desc: m.value.modeAvatarDesc, free: false },
])

// ── business API helpers (dual-mode: real backend or local demo fallback) ──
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

async function refreshBalance(): Promise<void> {
  if (!token.value || demoMode.value) return
  try {
    const data = await callBusinessApi<{ remaining_seconds: number }>('/ledger/me')
    balanceSeconds.value = data.remaining_seconds
  } catch {
    balanceSeconds.value = null
  }
}

async function signIn(): Promise<void> {
  if (!phone.value.trim()) {
    errorMsg.value = locale.value === 'zh-CN' ? '请输入手机号' : 'Please enter your phone number'
    return
  }
  authBusy.value = true
  errorMsg.value = ''
  try {
    const data = await callBusinessApi<{ access_token: string }>('/auth/sms/verify', {
      method: 'POST',
      body: JSON.stringify({
        phone_e164: phone.value.trim(),
        otp_code: otp.value || TEST_OTP,
        school_id: 'sz_pilot',
        role: 'parent',
      }),
    })
    token.value = data.access_token
    localStorage.setItem(TOKEN_STORAGE_KEY, data.access_token)
    // The consent gate (403) unlocks right after sign-in.
    await callBusinessApi('/consent/accept', { method: 'POST', body: JSON.stringify({}) })
    await refreshBalance()
  } catch (err) {
    // Only network-level failures (unreachable backend) fall back to the
    // local demo state machine; HTTP business errors surface as-is.
    if (err instanceof TypeError) {
      demoMode.value = true
      balanceSeconds.value = 20 * 60
      errorMsg.value = err.message
    } else {
      errorMsg.value = err instanceof Error ? err.message : String(err)
    }
  } finally {
    authBusy.value = false
  }
}

async function admit(mode: AdmissionMode): Promise<AdmitResponse> {
  if (demoMode.value) return demoAdmit(mode)
  return callBusinessApi<AdmitResponse>('/sessions/admit', {
    method: 'POST',
    body: JSON.stringify({ mode, language: locale.value === 'zh-CN' ? 'zh-CN' : 'en-US' }),
  })
}

// Local adapter used when the business API is unreachable: mirrors the real
// rules (free ladder rungs, 2 avatar slots, zero balance -> degraded audio).
const demoActiveAvatars = 2
function demoAdmit(mode: AdmissionMode): AdmitResponse {
  if (mode === 'avatar_video') {
    if ((balanceSeconds.value ?? 0) <= 0) {
      return { status: 'degraded_audio', remaining_seconds: 0, suggested_action: 'continue_audio_chat' }
    }
    if (demoActiveAvatars >= 2) {
      demoQueueAhead.value += 1
      return { status: 'queued', queue_position: demoQueueAhead.value, ahead_count: demoQueueAhead.value - 1 }
    }
  }
  return { status: 'ready', session_id: `demo_${Math.floor(performance.now())}`, mode, timer_started: false }
}

async function startCall(): Promise<void> {
  admitting.value = true
  errorMsg.value = ''
  admitted.value = null
  degraded.value = null
  try {
    const res = await admit(selectedMode.value)
    if (res.status === 'ready') {
      admitted.value = res
      if (res.mode !== 'avatar_video') return
    } else if (res.status === 'queued') {
      void router.push({ path: '/queue', query: { session_id: res.session_id || '' } })
      return
    } else {
      degraded.value = res
      return
    }
    if (selectedMode.value === 'avatar_video') await refreshBalance()
  } catch (err) {
    const message = err instanceof Error ? err.message : String(err)
    if (message === 'DUPLICATE_ACTIVE_SESSION') {
      errorMsg.value =
        locale.value === 'zh-CN'
          ? '你已有一个进行中的数字人通话，不能重复发起。'
          : 'You already have an ongoing avatar call.'
    } else if (err instanceof TypeError) {
      // Backend unreachable: degrade to the local demo state machine.
      demoMode.value = true
      errorMsg.value = message
    } else {
      errorMsg.value = message
    }
  } finally {
    admitting.value = false
  }
}

async function continueWithAudio(): Promise<void> {
  degraded.value = null
  selectedMode.value = 'audio_only'
  await startCall()
}

function goHome(): void {
  void router.push('/')
}

function enterSession(): void {
  const next = route.query.next
  if (typeof next === 'string' && next) {
    void router.push(next)
  }
}

onMounted(() => {
  if (token.value && !demoMode.value) {
    void refreshBalance()
  }
})
</script>

<template>
  <div class="min-h-screen bg-slate-950 text-slate-100">
    <main class="mx-auto flex w-full max-w-[720px] flex-col gap-6 px-6 py-10">
      <header class="text-center">
        <h1 class="text-2xl font-semibold">{{ m.title }}</h1>
        <p class="mt-2 text-sm text-slate-400">{{ m.subtitle }}</p>
        <span
          v-if="demoMode"
          data-testid="demo-badge"
          class="mt-3 inline-block rounded bg-amber-500/15 px-2 py-1 text-xs text-amber-300"
        >{{ m.demoBadge }}</span>
      </header>

      <!-- Parent sign-in (local auth adapter, fixed OTP) -->
      <section class="rounded-xl border border-slate-800 bg-slate-900/60 p-5">
        <h2 class="text-sm font-medium text-slate-300">{{ m.login }}</h2>
        <div v-if="!token && !demoMode" class="mt-3 flex flex-wrap items-center gap-2">
          <input
            v-model="phone"
            type="tel"
            :placeholder="m.phoneLabel"
            class="w-40 rounded border border-slate-700 bg-slate-800 px-3 py-2 text-sm"
          />
          <input
            v-model="otp"
            type="text"
            :placeholder="m.otpLabel"
            class="w-24 rounded border border-slate-700 bg-slate-800 px-3 py-2 text-sm"
          />
          <button
            type="button"
            :disabled="authBusy"
            class="rounded bg-sky-600 px-4 py-2 text-sm font-medium hover:bg-sky-500 disabled:opacity-50"
            @click="signIn"
          >{{ m.loginButton }}</button>
          <span class="text-xs text-slate-500">{{ m.otpHint }}</span>
        </div>
        <p v-else class="mt-2 text-sm text-emerald-400">{{ m.loggedIn }}</p>
      </section>

      <!-- Monthly balance -->
      <section class="rounded-xl border border-slate-800 bg-slate-900/60 p-5">
        <div class="flex items-baseline justify-between">
          <h2 class="text-sm font-medium text-slate-300">{{ m.balance }}</h2>
          <span v-if="balanceMinutes !== null" class="text-2xl font-semibold text-sky-300">
            {{ balanceMinutes }}<span class="ml-1 text-sm text-slate-400">{{ m.balanceUnit }}</span>
          </span>
        </div>
        <p v-if="balanceSeconds === 0" class="mt-2 text-xs text-amber-300">{{ m.balanceFree }}</p>
      </section>

      <!-- Mode selection -->
      <section class="rounded-xl border border-slate-800 bg-slate-900/60 p-5">
        <h2 class="text-sm font-medium text-slate-300">{{ m.modeTitle }}</h2>
        <div class="mt-3 grid gap-3 sm:grid-cols-3">
          <button
            v-for="opt in modeOptions"
            :key="opt.value"
            type="button"
            class="rounded-lg border p-4 text-left transition"
            :class="selectedMode === opt.value
              ? 'border-sky-400 bg-sky-500/10'
              : 'border-slate-700 bg-slate-800/40 hover:border-slate-500'"
            @click="selectedMode = opt.value"
          >
            <div class="flex items-center justify-between">
              <span class="text-sm font-medium">{{ opt.label }}</span>
              <span
                class="rounded px-1.5 py-0.5 text-[10px]"
                :class="opt.free ? 'bg-emerald-500/15 text-emerald-300' : 'bg-sky-500/15 text-sky-300'"
              >{{ opt.free ? 'FREE' : '20 MIN/MO' }}</span>
            </div>
            <p class="mt-2 text-xs leading-relaxed text-slate-400">{{ opt.desc }}</p>
          </button>
        </div>
      </section>

      <!-- Billing rules (M4 briefing) -->
      <section class="rounded-xl border border-slate-800 bg-slate-900/60 p-5">
        <h2 class="text-sm font-medium text-slate-300">{{ m.rulesTitle }}</h2>
        <ul class="mt-2 list-disc space-y-1 pl-5 text-xs leading-relaxed text-slate-400">
          <li>{{ m.rule1 }}</li>
          <li>{{ m.rule2 }}</li>
          <li>{{ m.rule3 }}</li>
          <li>{{ m.rule4 }}</li>
        </ul>
        <button
          type="button"
          :disabled="admitting"
          class="mt-4 w-full rounded-lg bg-sky-600 py-3 text-sm font-semibold hover:bg-sky-500 disabled:opacity-50"
          @click="startCall"
        >
          {{ admitting ? m.calling : m.startCall }}
        </button>
        <p v-if="errorMsg && !demoMode" class="mt-2 text-xs text-rose-400">{{ errorMsg }}</p>
      </section>

      <!-- Ready -->
      <section
        v-if="admitted"
        data-testid="admit-ready"
        class="rounded-xl border border-emerald-700/60 bg-emerald-500/10 p-5"
      >
        <h2 class="text-sm font-semibold text-emerald-300">{{ m.readyTitle }}</h2>
        <p class="mt-1 text-xs text-emerald-200/80">{{ m.readyDesc }}</p>
        <p class="mt-2 font-mono text-xs text-slate-400">session_id: {{ admitted.session_id }}</p>
        <button
          type="button"
          class="mt-3 rounded bg-emerald-600 px-4 py-2 text-sm font-medium hover:bg-emerald-500"
          @click="enterSession"
        >{{ m.enterSession }}</button>
      </section>

      <!-- Zero-balance graceful degradation (dual choice) -->
      <section
        v-if="degraded"
        data-testid="degraded-audio"
        class="rounded-xl border border-amber-600/60 bg-amber-500/10 p-5"
      >
        <h2 class="text-sm font-semibold text-amber-300">{{ m.degradedTitle }}</h2>
        <p class="mt-1 text-xs text-amber-200/80">
          {{ degraded.copy_zh || m.degradedDesc }}
        </p>
        <div class="mt-3 flex gap-3">
          <button
            type="button"
            class="rounded bg-amber-600 px-4 py-2 text-sm font-medium hover:bg-amber-500"
            @click="continueWithAudio"
          >{{ m.continueAudio }}</button>
          <button
            type="button"
            class="rounded border border-slate-600 px-4 py-2 text-sm hover:border-slate-400"
            @click="goHome"
          >{{ m.goHome }}</button>
        </div>
      </section>
    </main>
  </div>
</template>
