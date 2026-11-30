<script setup lang="ts">
// M12 parent-side billing page (Spec 07): balance, manual proof upload
// (dual-mode COS/Local backend on the server), and ledger history.
import { computed, onMounted, ref } from 'vue'
import { i18n } from '../../i18n'

const MINNA_API_BASE = import.meta.env.VITE_MINNA_API_BASE || '/api/v1'
const TOKEN_KEY = 'minna.parent.token'

const copy = computed(() => {
  const zh = i18n.global.locale.value.startsWith('zh')
  return {
    title: zh ? '我的分钟账本' : 'My Minute Ledger',
    balance: zh ? '剩余可用人机对话时长' : 'Remaining assistant minutes',
    upload: zh ? '上传转账凭证' : 'Upload payment proof',
    uploadHint: zh
      ? '支持 PNG/JPEG/PDF（≤8MB）。提交后由运营人员人工核实入账，核实前不会到账。'
      : 'PNG/JPEG/PDF up to 8MB. Credited only after ops verification.',
    minutes: zh ? '申请分钟数' : 'Requested minutes',
    amount: zh ? '转账金额（分）' : 'Transferred amount (cents)',
    submit: zh ? '提交申请' : 'Submit request',
    submitting: zh ? '上传中…' : 'Uploading…',
    submitted: zh ? '已提交，等待人工核实入账。' : 'Submitted, waiting for manual verification.',
    phone: zh ? '手机号' : 'Phone number',
    otp: zh ? '验证码' : 'OTP code',
    login: zh ? '登录' : 'Sign in',
    logout: zh ? '退出' : 'Sign out',
    loginHint: zh ? '测试环境验证码：123456' : 'Sandbox OTP: 123456',
    history: zh ? '入账 / 扣减流水' : 'Credit / deduction history',
    empty: zh ? '暂无流水' : 'No entries yet',
    time: zh ? '时间' : 'Time',
    event: zh ? '类型' : 'Type',
    delta: zh ? '变动（秒）' : 'Delta (s)',
    balanceAfter: zh ? '变动后余额' : 'Balance after',
    pending: zh ? '待核实' : 'Pending',
    minutesShort: zh ? '分钟' : 'min',
    storageMode: zh ? '存储模式' : 'Storage mode',
  }
})

interface LedgerEntry {
  id: string
  event_type: string
  delta_seconds: number
  balance_after_seconds: number
  created_at: string
}

interface ProofRow {
  id: string
  status: string
  requested_minutes: number
}

const token = ref<string>(localStorage.getItem(TOKEN_KEY) || '')
const phone = ref('+86')
const otp = ref('123456')
const balance = ref(0)
const entries = ref<LedgerEntry[]>([])
const proofs = ref<ProofRow[]>([])
const file = ref<File | null>(null)
const requestedMinutes = ref(30)
const claimedCents = ref(9900)
const busy = ref(false)
const message = ref('')
const error = ref('')

async function minnaFetch<T>(path: string, init?: RequestInit, raw = false): Promise<T> {
  const headers = new Headers(init?.headers)
  if (!raw) headers.set('Content-Type', 'application/json')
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
    await loadLedger()
  } catch (e) {
    error.value = String(e)
  }
}

function logout() {
  token.value = ''
  localStorage.removeItem(TOKEN_KEY)
  entries.value = []
  proofs.value = []
}

async function loadLedger() {
  const ledger = await minnaFetch<{ remaining_seconds: number; entries: LedgerEntry[] }>('/ledger/me')
  balance.value = ledger.remaining_seconds
  entries.value = [...ledger.entries].reverse()
  proofs.value = await minnaFetch<ProofRow[]>('/billing/proofs/mine')
}

function pickFile(event: Event) {
  const target = event.target as HTMLInputElement
  file.value = target.files?.[0] || null
}

async function submitProof() {
  if (!file.value) return
  busy.value = true
  error.value = ''
  message.value = ''
  try {
    const form = new FormData()
    form.append('file', file.value)
    const headers = new Headers({ Authorization: `Bearer ${token.value}` })
    const upRes = await fetch(`${MINNA_API_BASE}/billing/proofs/upload`, { method: 'POST', body: form, headers })
    if (!upRes.ok) {
      const detail = await upRes.json().catch(() => null)
      throw new Error(detail?.detail?.code || `HTTP ${upRes.status}`)
    }
    const uploaded = (await upRes.json()) as { proof_cos_key: string; storage_mode: string }
    await minnaFetch('/billing/proofs', {
      method: 'POST',
      body: JSON.stringify({
        proof_cos_key: uploaded.proof_cos_key,
        claimed_amount_cents: claimedCents.value,
        requested_minutes: requestedMinutes.value,
      }),
    })
    message.value = `${copy.value.submitted} (${copy.value.storageMode}: ${uploaded.storage_mode})`
    await loadLedger()
  } catch (e) {
    error.value = String(e)
  } finally {
    busy.value = false
  }
}

onMounted(() => {
  if (token.value) loadLedger().catch(e => (error.value = String(e)))
})
</script>

<template>
  <div class="mx-auto max-w-2xl space-y-6 p-6">
    <header>
      <h1 class="text-2xl font-bold">{{ copy.title }}</h1>
    </header>

    <!-- Sign-in block (sandbox). -->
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

    <section class="rounded-xl border border-slate-200 bg-white p-4">
      <div class="text-sm text-slate-500">{{ copy.balance }}</div>
      <div class="text-3xl font-bold">
        {{ Math.floor(balance / 60) }}<span class="ml-1 text-base font-normal text-slate-400">{{ copy.minutesShort }}</span>
      </div>
    </section>

    <!-- Manual proof upload: server stores via dual-mode COS/Local adapter. -->
    <section class="rounded-xl border border-slate-200 bg-white p-4 space-y-3">
      <h2 class="font-semibold">{{ copy.upload }}</h2>
      <p class="text-xs text-slate-500">{{ copy.uploadHint }}</p>
      <div class="flex flex-wrap items-end gap-3">
        <label class="flex flex-col gap-1 text-sm">
          <span class="text-slate-500">{{ copy.minutes }}</span>
          <input v-model.number="requestedMinutes" type="number" min="1" class="w-24 rounded-md border border-slate-300 px-2 py-1" />
        </label>
        <label class="flex flex-col gap-1 text-sm">
          <span class="text-slate-500">{{ copy.amount }}</span>
          <input v-model.number="claimedCents" type="number" min="0" class="w-28 rounded-md border border-slate-300 px-2 py-1" />
        </label>
        <input type="file" accept="image/png,image/jpeg,image/webp,application/pdf" class="text-sm" @change="pickFile" />
        <button
          class="rounded-md bg-blue-600 px-4 py-1.5 text-sm text-white hover:bg-blue-500 disabled:opacity-50"
          :disabled="busy || !file"
          @click="submitProof"
        >
          {{ busy ? copy.submitting : copy.submit }}
        </button>
      </div>
      <div v-for="p in proofs" :key="p.id" class="text-xs text-slate-400">
        #{{ p.id }} · {{ p.status === 'pending' ? copy.pending : p.status }} · {{ p.requested_minutes }} {{ copy.minutesShort }}
      </div>
      <p v-if="message" class="text-sm text-emerald-600">{{ message }}</p>
      <p v-if="error" class="text-sm text-red-600">{{ error }}</p>
    </section>

    <section class="rounded-xl border border-slate-200 bg-white p-4">
      <h2 class="mb-2 font-semibold">{{ copy.history }}</h2>
      <p v-if="entries.length === 0" class="text-sm text-slate-400">{{ copy.empty }}</p>
      <table v-else class="w-full text-sm">
        <thead>
          <tr class="border-b text-left text-xs uppercase text-slate-400">
            <th class="py-1">{{ copy.time }}</th>
            <th class="py-1">{{ copy.event }}</th>
            <th class="py-1 text-right">{{ copy.delta }}</th>
            <th class="py-1 text-right">{{ copy.balanceAfter }}</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="e in entries" :key="e.id" class="border-b last:border-0">
            <td class="py-1 text-xs text-slate-400">{{ e.created_at.slice(0, 19).replace('T', ' ') }}</td>
            <td class="py-1">{{ e.event_type }}</td>
            <td class="py-1 text-right" :class="e.delta_seconds >= 0 ? 'text-emerald-600' : 'text-red-600'">
              {{ e.delta_seconds >= 0 ? '+' : '' }}{{ e.delta_seconds }}
            </td>
            <td class="py-1 text-right text-slate-500">{{ e.balance_after_seconds }}</td>
          </tr>
        </tbody>
      </table>
    </section>
  </div>
</template>
