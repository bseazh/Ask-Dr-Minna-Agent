<script setup lang="ts">
// M14 ops on-call alerts page (Spec 07): polls /admin/alerts, pops a modal on
// new open critical alerts, and drives the acknowledge/resolve loop.
// delivery_confirmed only flips true after a real operator claims the alert.
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { i18n } from '../../i18n'

const MINNA_API_BASE = import.meta.env.VITE_MINNA_API_BASE || '/api/v1'
const TOKEN_KEY = 'minna.admin.token'
const POLL_INTERVAL_MS = 5000

const copy = computed(() => {
  const zh = i18n.global.locale.value.startsWith('zh')
  return {
    title: zh ? '安全告警台' : 'Safety Alert Console',
    phone: zh ? '运营手机号' : 'Ops phone number',
    otp: zh ? '验证码' : 'OTP code',
    login: zh ? '登录' : 'Sign in',
    logout: zh ? '退出' : 'Sign out',
    loginHint: zh ? '测试环境验证码：123456' : 'Sandbox OTP: 123456',
    role: zh ? '角色' : 'Role',
    live: zh ? '实时监听中' : 'Live monitoring',
    openCount: zh ? '待处理告警' : 'Open alerts',
    none: zh ? '当前没有告警。' : 'No alerts right now.',
    time: zh ? '时间' : 'Time',
    school: zh ? '学校' : 'School',
    category: zh ? '触发类别' : 'Category',
    source: zh ? '来源' : 'Source',
    status: zh ? '状态' : 'Status',
    note: zh ? '处理备注' : 'Handling note',
    claim: zh ? '认领' : 'Claim',
    resolve: zh ? '归档' : 'Resolve',
    session: zh ? '会话' : 'Session',
    newAlertTitle: zh ? '新紧急告警' : 'New critical alert',
    newAlertBody: zh ? '有新的高危事件待认领，请立即处理。' : 'A new critical event needs acknowledgement.',
    goto: zh ? '查看' : 'View',
    delivered: zh ? '已确认接收' : 'Receipt confirmed',
    notDelivered: zh ? '未确认接收' : 'Receipt not confirmed',
    pollError: zh ? '轮询失败' : 'Polling failed',
  }
})

interface AlertRow {
  id: string
  session_id: string | null
  school_id: string
  severity: string
  trigger_category: string
  source: string
  status: string
  delivery_confirmed: boolean
  handled_by: string | null
  handled_note: string
  created_at: string
}

const token = ref<string>(localStorage.getItem(TOKEN_KEY) || '')
const phone = ref('+8613600009001')
const otp = ref('123456')
const role = ref<'ops' | 'reviewer'>('ops')
const alerts = ref<AlertRow[]>([])
const note = ref('')
const popupAlert = ref<AlertRow | null>(null)
const error = ref('')
let timer: number | undefined
const seenIds = new Set<string>(alerts.value.map(a => a.id))

const openCount = computed(() => alerts.value.filter(a => a.status === 'open').length)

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
      body: JSON.stringify({ phone_e164: phone.value, otp_code: otp.value, school_id: 'sz_pilot', role: role.value }),
    })
    token.value = body.access_token
    localStorage.setItem(TOKEN_KEY, body.access_token)
    await refresh()
    startPolling()
  } catch (e) {
    error.value = String(e)
  }
}

function logout() {
  stopPolling()
  token.value = ''
  localStorage.removeItem(TOKEN_KEY)
  alerts.value = []
}

async function refresh() {
  try {
    const body = await minnaFetch<{ alerts: AlertRow[] }>('/admin/alerts')
    const incoming = body.alerts
    // Popup only for alerts we have not shown before and that are still open.
    const fresh = incoming.filter(a => a.status === 'open' && !seenIds.has(a.id))
    if (fresh.length > 0 && !popupAlert.value) popupAlert.value = fresh[0]
    incoming.forEach(a => seenIds.add(a.id))
    alerts.value = incoming
    error.value = ''
  } catch (e) {
    error.value = `${copy.value.pollError}: ${String(e)}`
  }
}

function startPolling() {
  stopPolling()
  timer = window.setInterval(refresh, POLL_INTERVAL_MS)
}

function stopPolling() {
  if (timer !== undefined) {
    window.clearInterval(timer)
    timer = undefined
  }
}

async function updateAlert(alert: AlertRow, status: 'acknowledged' | 'resolved') {
  try {
    const body = await minnaFetch<{ alert: AlertRow }>(`/admin/alerts/${alert.id}`, {
      method: 'PATCH',
      body: JSON.stringify({ status, handled_note: note.value || alert.handled_note }),
    })
    const idx = alerts.value.findIndex(a => a.id === alert.id)
    if (idx >= 0) alerts.value[idx] = body.alert
    if (popupAlert.value?.id === alert.id) popupAlert.value = null
    note.value = ''
  } catch (e) {
    error.value = String(e)
  }
}

onMounted(() => {
  if (token.value) {
    refresh()
    startPolling()
  }
})

onBeforeUnmount(stopPolling)
</script>

<template>
  <div class="mx-auto max-w-5xl space-y-6 p-6">
    <header class="flex items-center justify-between">
      <h1 class="text-2xl font-bold">{{ copy.title }}</h1>
      <span
        v-if="token"
        class="flex items-center gap-2 rounded-full bg-emerald-50 px-3 py-1 text-xs font-medium text-emerald-700"
      >
        <span class="h-2 w-2 animate-pulse rounded-full bg-emerald-500"></span>
        {{ copy.live }} · {{ copy.openCount }}: {{ openCount }}
      </span>
    </header>

    <!-- Sign-in block (sandbox): ops or reviewer role. -->
    <section class="rounded-xl border border-slate-200 bg-white p-4">
      <div v-if="token" class="flex items-center justify-between">
        <span class="text-sm text-slate-500">{{ phone }} · {{ role }}</span>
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
        <label class="flex flex-col gap-1 text-sm">
          <span class="text-slate-500">{{ copy.role }}</span>
          <select v-model="role" class="rounded-md border border-slate-300 px-2 py-1">
            <option value="ops">ops</option>
            <option value="reviewer">reviewer</option>
          </select>
        </label>
        <button class="rounded-md bg-slate-800 px-4 py-1.5 text-sm text-white hover:bg-slate-700" @click="login">
          {{ copy.login }}
        </button>
        <span class="text-xs text-slate-400">{{ copy.loginHint }}</span>
      </div>
    </section>

    <p v-if="error" class="text-sm text-red-600">{{ error }}</p>

    <!-- Alert table. -->
    <section class="rounded-xl border border-slate-200 bg-white p-4">
      <p v-if="alerts.length === 0" class="text-sm text-slate-400">{{ copy.none }}</p>
      <div v-else class="space-y-3">
        <div
          v-for="a in alerts"
          :key="a.id"
          class="rounded-lg border p-3"
          :class="a.status === 'open' ? 'border-red-300 bg-red-50' : 'border-slate-200 bg-slate-50'"
        >
          <div class="flex flex-wrap items-center justify-between gap-2">
            <div class="flex items-center gap-2">
              <span class="font-mono text-xs text-slate-400">#{{ a.id }}</span>
              <span
                class="rounded px-2 py-0.5 text-xs font-semibold"
                :class="a.status === 'open' ? 'bg-red-600 text-white' : 'bg-slate-300 text-slate-700'"
              >
                {{ a.status }}
              </span>
              <!-- delivery badge only truthful: false until ops really claims it. -->
              <span
                class="rounded px-2 py-0.5 text-xs"
                :class="a.delivery_confirmed ? 'bg-emerald-100 text-emerald-700' : 'bg-amber-100 text-amber-700'"
              >
                {{ a.delivery_confirmed ? copy.delivered : copy.notDelivered }}
              </span>
            </div>
            <span class="text-xs text-slate-400">{{ a.created_at.slice(0, 19).replace('T', ' ') }}</span>
          </div>
          <div class="mt-2 grid gap-x-6 gap-y-1 text-sm text-slate-600 sm:grid-cols-2 lg:grid-cols-4">
            <span>{{ copy.school }}: <b>{{ a.school_id }}</b></span>
            <span>{{ copy.category }}: {{ a.trigger_category }}</span>
            <span>{{ copy.source }}: {{ a.source }}</span>
            <span>{{ copy.session }}: {{ a.session_id || '-' }}</span>
          </div>
          <div class="mt-2 flex flex-wrap items-center gap-2">
            <input
              v-model="note"
              class="min-w-48 flex-1 rounded-md border border-slate-300 px-2 py-1 text-sm"
              :placeholder="copy.note"
            />
            <button
              v-if="a.status === 'open'"
              class="rounded-md bg-blue-600 px-3 py-1 text-sm text-white hover:bg-blue-500"
              @click="updateAlert(a, 'acknowledged')"
            >
              {{ copy.claim }}
            </button>
            <button
              v-if="a.status === 'acknowledged'"
              class="rounded-md bg-slate-600 px-3 py-1 text-sm text-white hover:bg-slate-500"
              @click="updateAlert(a, 'resolved')"
            >
              {{ copy.resolve }}
            </button>
          </div>
        </div>
      </div>
    </section>

    <!-- New-alert popup: in-page modal, dismissible, no fake "notified" claim. -->
    <div v-if="popupAlert" class="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4">
      <div class="w-full max-w-md rounded-xl border-2 border-red-400 bg-white p-5 shadow-xl">
        <h2 class="text-lg font-bold text-red-600">{{ copy.newAlertTitle }}</h2>
        <p class="mt-1 text-sm text-slate-600">{{ copy.newAlertBody }}</p>
        <p class="mt-2 font-mono text-xs text-slate-400">#{{ popupAlert.id }} · {{ popupAlert.school_id }}</p>
        <div class="mt-4 flex justify-end gap-2">
          <button
            class="rounded-md bg-blue-600 px-4 py-1.5 text-sm text-white hover:bg-blue-500"
            @click="updateAlert(popupAlert, 'acknowledged')"
          >
            {{ copy.claim }}
          </button>
          <button
            class="rounded-md border border-slate-300 px-4 py-1.5 text-sm hover:bg-slate-50"
            @click="popupAlert = null"
          >
            {{ copy.goto }}
          </button>
        </div>
      </div>
    </div>
  </div>
</template>
