<script setup lang="ts">
// M10/M14 parent-side emergency panel (Spec 07).
// REDLINE: this page must NEVER render a "staff notified" / "police called"
// badge. The API returns show_notified_badge=false until an on-call operator
// really claims the alert, and the copy below states exactly that.
import { computed, onMounted, ref } from 'vue'
import { i18n } from '../../i18n'

const MINNA_API_BASE = import.meta.env.VITE_MINNA_API_BASE || '/api/v1'
const TOKEN_KEY = 'minna.parent.token'

const copy = computed(() => {
  const zh = i18n.global.locale.value.startsWith('zh')
  return {
    title: zh ? '紧急求助' : 'Emergency Help',
    intro: zh
      ? '如果你或孩子此刻处于危险中，请立即拨打下列热线。AI 助手不能替代紧急服务。'
      : 'If you or your child are in danger right now, call a hotline below immediately. The AI assistant cannot replace emergency services.',
    phone: zh ? '手机号' : 'Phone number',
    otp: zh ? '验证码' : 'OTP code',
    login: zh ? '登录' : 'Sign in',
    logout: zh ? '退出' : 'Sign out',
    loginHint: zh ? '测试环境验证码：123456' : 'Sandbox OTP: 123456',
    session: zh ? '关联会话 ID（可选）' : 'Related session ID (optional)',
    trigger: zh ? '立即上报紧急事件' : 'Report emergency now',
    reporting: zh ? '正在上报…' : 'Reporting…',
    reportedTitle: zh ? '已上报，正在等待工作人员确认接收' : 'Reported, waiting for staff to confirm receipt',
    reportedBody: zh
      ? '值班人员确认接收前，系统不会显示"已通知"。情况紧急请直接拨打热线，不要等待。'
      : 'The system shows no "notified" badge until an on-call operator confirms receipt. In an emergency, call the hotline directly instead of waiting.',
    hotlines: zh ? '当地求助热线' : 'Local hotlines',
    notAllowed: zh ? '请先登录后再上报。' : 'Please sign in before reporting.',
    failed: zh ? '上报失败' : 'Report failed',
    neverNotified: zh ? '工作人员尚未确认接收' : 'Staff has not confirmed receipt yet',
  }
})

interface Hotline {
  region: string
  name: string
  number: string
}

const token = ref<string>(localStorage.getItem(TOKEN_KEY) || '')
const phone = ref('+86')
const otp = ref('123456')
const sessionId = ref('')
const hotlines = ref<Hotline[]>([])
const emergencyCopy = ref('')
const reported = ref(false)
const reportedAlertId = ref('')
const busy = ref(false)
const error = ref('')

async function minnaFetch<T>(path: string, init?: RequestInit): Promise<T> {
  const headers = new Headers(init?.headers)
  headers.set('Content-Type', 'application/json')
  if (token.value) headers.set('Authorization', `Bearer ${token.value}`)
  const res = await fetch(`${MINNA_API_BASE}${path}`, { ...init, headers })
  if (!res.ok) {
    const detail = await res.json().catch(() => null)
    throw new Error(detail?.detail?.code || detail?.detail || `HTTP ${res.status}`)
  }
  return res.json() as Promise<T>
}

async function login() {
  error.value = ''
  try {
    const body = await minnaFetch<{ access_token: string }>('/auth/sms/verify', {
      method: 'POST',
      body: JSON.stringify({ phone_e164: phone.value, otp_code: otp.value, school_id: 'sz_pilot', role: 'parent' }),
    })
    token.value = body.access_token
    localStorage.setItem(TOKEN_KEY, body.access_token)
    await loadResources()
  } catch (e) {
    error.value = String(e)
  }
}

function logout() {
  token.value = ''
  localStorage.removeItem(TOKEN_KEY)
  reported.value = false
}

async function loadResources() {
  const res = await minnaFetch<{ emergency_copy_zh: string; hotlines: Hotline[] }>('/emergency/resources')
  emergencyCopy.value = res.emergency_copy_zh
  hotlines.value = res.hotlines
}

async function trigger() {
  if (!token.value) {
    error.value = copy.value.notAllowed
    return
  }
  busy.value = true
  error.value = ''
  try {
    const res = await minnaFetch<{ alert_id: string; show_notified_badge: boolean }>('/emergency/trigger', {
      method: 'POST',
      body: JSON.stringify({ session_id: sessionId.value || null }),
    })
    reported.value = true
    reportedAlertId.value = res.alert_id
    // Redline assertion in the UI layer: the flag must stay false here.
    if (res.show_notified_badge !== false) {
      throw new Error('show_notified_badge must be false before ops acknowledgement')
    }
  } catch (e) {
    error.value = `${copy.value.failed}: ${String(e)}`
  } finally {
    busy.value = false
  }
}

onMounted(() => {
  loadResources().catch(() => {})
})
</script>

<template>
  <div class="mx-auto max-w-2xl space-y-6 p-6">
    <header class="space-y-2">
      <h1 class="text-2xl font-bold text-red-600">{{ copy.title }}</h1>
      <p class="text-sm text-slate-600">{{ copy.intro }}</p>
    </header>

    <!-- Emergency copy + hotlines: shown immediately, no login required. -->
    <section class="rounded-xl border-2 border-red-200 bg-red-50 p-4 space-y-3">
      <p class="text-base font-semibold leading-relaxed text-red-800">{{ emergencyCopy }}</p>
      <div class="grid gap-3 sm:grid-cols-2">
        <a
          v-for="h in hotlines"
          :key="h.region + h.number"
          :href="`tel:${h.number.split('/')[0].trim()}`"
          class="rounded-lg bg-white p-4 shadow-sm transition hover:shadow-md"
        >
          <div class="text-xs uppercase tracking-wide text-slate-400">{{ h.region }}</div>
          <div class="text-sm text-slate-600">{{ h.name }}</div>
          <div class="text-xl font-bold text-red-600">{{ h.number }}</div>
        </a>
      </div>
      <p class="text-xs font-medium text-red-500">{{ copy.neverNotified }}</p>
    </section>

    <!-- Sign-in block (sandbox): phone + OTP against minna-core. -->
    <section class="rounded-xl border border-slate-200 bg-white p-4">
      <div v-if="token" class="flex items-center justify-between">
        <span class="text-sm text-slate-500">{{ phone }}</span>
        <button class="rounded-md border border-slate-300 px-3 py-1 text-sm hover:bg-slate-50" @click="logout">
          {{ copy.logout }}
        </button>
      </div>
      <div v-else class="flex flex-wrap items-end gap-3">
        <label class="flex flex-col gap-1 text-sm">
          <span class="text-slate-500">{{ copy.phone }}</span>
          <input v-model="phone" class="w-44 rounded-md border border-slate-300 px-2 py-1" />
        </label>
        <label class="flex flex-col gap-1 text-sm">
          <span class="text-slate-500">{{ copy.otp }}</span>
          <input v-model="otp" class="w-24 rounded-md border border-slate-300 px-2 py-1" />
        </label>
        <button class="rounded-md bg-slate-800 px-4 py-1.5 text-sm text-white hover:bg-slate-700" @click="login">
          {{ copy.login }}
        </button>
        <span class="text-xs text-slate-400">{{ copy.loginHint }}</span>
      </div>
    </section>

    <!-- Trigger + honest status card. -->
    <section class="space-y-3">
      <label class="flex flex-col gap-1 text-sm">
        <span class="text-slate-500">{{ copy.session }}</span>
        <input v-model="sessionId" class="rounded-md border border-slate-300 px-2 py-1" placeholder="ses_..." />
      </label>
      <button
        class="w-full rounded-lg bg-red-600 px-4 py-3 text-base font-semibold text-white transition hover:bg-red-500 disabled:opacity-50"
        :disabled="busy"
        @click="trigger"
      >
        {{ busy ? copy.reporting : copy.trigger }}
      </button>

      <div v-if="reported" class="rounded-xl border border-amber-300 bg-amber-50 p-4 space-y-1">
        <p class="font-semibold text-amber-800">{{ copy.reportedTitle }}</p>
        <p class="text-sm text-amber-700">{{ copy.reportedBody }}</p>
        <p class="text-xs text-amber-500">#{{ reportedAlertId }}</p>
      </div>
      <p v-if="error" class="text-sm text-red-600">{{ error }}</p>
    </section>
  </div>
</template>
