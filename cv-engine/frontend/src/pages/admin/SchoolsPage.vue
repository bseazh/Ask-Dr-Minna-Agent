<script setup lang="ts">
// M13 pilot-school aggregate summary (Spec 07). The API whitelist only returns
// aggregate numbers per school_id - no phone numbers, messages or plan content,
// and this page renders exactly those fields.
import { computed, onMounted, ref } from 'vue'
import { i18n } from '../../i18n'

const MINNA_API_BASE = import.meta.env.VITE_MINNA_API_BASE || '/api/v1'
const TOKEN_KEY = 'minna.admin.token'

const copy = computed(() => {
  const zh = i18n.global.locale.value.startsWith('zh')
  return {
    title: zh ? '试点学校汇总' : 'Pilot School Summary',
    phone: zh ? '运营手机号' : 'Ops phone number',
    otp: zh ? '验证码' : 'OTP code',
    role: zh ? '角色' : 'Role',
    login: zh ? '登录' : 'Sign in',
    logout: zh ? '退出' : 'Sign out',
    loginHint: zh ? '测试环境验证码：123456' : 'Sandbox OTP: 123456',
    privacy: zh
      ? '本页仅展示学校维度的聚合统计，不含任何家长或孩子的个人明细。'
      : 'This page shows school-level aggregates only - no individual parent or child details.',
    empty: zh ? '暂无学校数据。' : 'No school data yet.',
    school: zh ? '学校' : 'School',
    parents: zh ? '家长数' : 'Parents',
    sessions: zh ? '通话数' : 'Sessions',
    billable: zh ? '计费秒数' : 'Billable seconds',
    openAlerts: zh ? '未处理告警' : 'Open alerts',
  }
})

interface SchoolRow {
  school_id: string
  parent_count: number
  session_count: number
  billable_seconds: number
  open_alert_count: number
}

const token = ref<string>(localStorage.getItem(TOKEN_KEY) || '')
const phone = ref('+8613600009001')
const otp = ref('123456')
const role = ref<'ops' | 'reviewer'>('ops')
const rows = ref<SchoolRow[]>([])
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
      body: JSON.stringify({ phone_e164: phone.value, otp_code: otp.value, school_id: 'sz_pilot', role: role.value }),
    })
    token.value = body.access_token
    localStorage.setItem(TOKEN_KEY, body.access_token)
    await loadSummary()
  } catch (e) {
    error.value = String(e)
  }
}

function logout() {
  token.value = ''
  localStorage.removeItem(TOKEN_KEY)
  rows.value = []
}

async function loadSummary() {
  const body = await minnaFetch<{ schools: Record<string, SchoolRow> }>('/admin/schools/summary')
  rows.value = Object.values(body.schools)
}

onMounted(() => {
  if (token.value) loadSummary().catch(e => (error.value = String(e)))
})
</script>

<template>
  <div class="mx-auto max-w-4xl space-y-6 p-6">
    <header class="space-y-1">
      <h1 class="text-2xl font-bold">{{ copy.title }}</h1>
      <p class="text-sm text-slate-500">{{ copy.privacy }}</p>
    </header>

    <!-- Sign-in block (sandbox): ops or reviewer. -->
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

    <section class="rounded-xl border border-slate-200 bg-white p-4">
      <p v-if="rows.length === 0" class="text-sm text-slate-400">{{ copy.empty }}</p>
      <table v-else class="w-full text-sm">
        <thead>
          <tr class="border-b text-left text-xs uppercase text-slate-400">
            <th class="py-1">{{ copy.school }}</th>
            <th class="py-1 text-right">{{ copy.parents }}</th>
            <th class="py-1 text-right">{{ copy.sessions }}</th>
            <th class="py-1 text-right">{{ copy.billable }}</th>
            <th class="py-1 text-right">{{ copy.openAlerts }}</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="r in rows" :key="r.school_id" class="border-b last:border-0">
            <td class="py-1 font-medium">{{ r.school_id }}</td>
            <td class="py-1 text-right">{{ r.parent_count }}</td>
            <td class="py-1 text-right">{{ r.session_count }}</td>
            <td class="py-1 text-right">{{ r.billable_seconds }}</td>
            <td class="py-1 text-right">
              <span
                class="rounded px-2 py-0.5 text-xs font-semibold"
                :class="r.open_alert_count > 0 ? 'bg-red-100 text-red-700' : 'bg-slate-100 text-slate-500'"
              >
                {{ r.open_alert_count }}
              </span>
            </td>
          </tr>
        </tbody>
      </table>
    </section>
  </div>
</template>
