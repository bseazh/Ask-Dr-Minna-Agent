<script setup lang="ts">
// M12 ops verification console (Spec 07): review manual payment proofs.
// Approving atomically credits minute_ledger (manual_topup:<proof_id>);
// a second review of any processed proof returns 409 PROOF_ALREADY_PROCESSED.
import { computed, onMounted, ref } from 'vue'
import { i18n } from '../../i18n'

const MINNA_API_BASE = import.meta.env.VITE_MINNA_API_BASE || '/api/v1'
const TOKEN_KEY = 'minna.admin.token'

const copy = computed(() => {
  const zh = i18n.global.locale.value.startsWith('zh')
  return {
    title: zh ? '付费凭证核实' : 'Payment Proof Verification',
    phone: zh ? '运营手机号' : 'Ops phone number',
    otp: zh ? '验证码' : 'OTP code',
    login: zh ? '登录' : 'Sign in',
    logout: zh ? '退出' : 'Sign out',
    loginHint: zh ? '测试环境验证码：123456' : 'Sandbox OTP: 123456',
    empty: zh ? '暂无待核实凭证。' : 'No proofs to review.',
    proof: zh ? '凭证文件' : 'Proof file',
    minutes: zh ? '申请分钟' : 'Requested minutes',
    amount: zh ? '金额（分）' : 'Amount (cents)',
    status: zh ? '状态' : 'Status',
    time: zh ? '提交时间' : 'Submitted',
    rejectReason: zh ? '驳回理由' : 'Reject reason',
    approve: zh ? '批准入账' : 'Approve & credit',
    reject: zh ? '驳回' : 'Reject',
    processed: zh ? '该凭证已被处理（409），不可重复审核。' : 'Proof already processed (409), cannot re-review.',
    approved: zh ? '已入账' : 'Credited',
    balanceAfter: zh ? '入账后余额（秒）' : 'Balance after (s)',
  }
})

interface ProofRow {
  id: string
  user_id: string
  school_id: string
  proof_cos_key: string
  claimed_amount_cents: number
  requested_minutes: number
  status: string
  reviewed_by: string | null
  reject_reason: string
  created_at: string
}

const token = ref<string>(localStorage.getItem(TOKEN_KEY) || '')
const phone = ref('+8613600009001')
const otp = ref('123456')
const proofs = ref<ProofRow[]>([])
const rejectReason = ref('')
const busyId = ref('')
const error = ref('')
const notice = ref('')

async function minnaFetch<T>(path: string, init?: RequestInit): Promise<T> {
  const headers = new Headers(init?.headers)
  headers.set('Content-Type', 'application/json')
  if (token.value) headers.set('Authorization', `Bearer ${token.value}`)
  const res = await fetch(`${MINNA_API_BASE}${path}`, { ...init, headers })
  if (!res.ok) {
    const detail = await res.json().catch(() => null)
    const err = new Error(detail?.detail?.code || detail?.detail || `HTTP ${res.status}`) as Error & { status?: number }
    err.status = res.status
    throw err
  }
  return res.json() as Promise<T>
}

async function login() {
  error.value = ''
  try {
    const body = await minnaFetch<{ access_token: string }>('/auth/sms/verify', {
      method: 'POST',
      body: JSON.stringify({ phone_e164: phone.value, otp_code: otp.value, school_id: 'sz_pilot', role: 'ops' }),
    })
    token.value = body.access_token
    localStorage.setItem(TOKEN_KEY, body.access_token)
    await loadProofs()
  } catch (e) {
    error.value = String(e)
  }
}

function logout() {
  token.value = ''
  localStorage.removeItem(TOKEN_KEY)
  proofs.value = []
}

async function loadProofs() {
  const body = await minnaFetch<{ proofs: ProofRow[] }>('/admin/billing/proofs')
  proofs.value = body.proofs
}

async function verify(proof: ProofRow, approved: boolean) {
  busyId.value = proof.id
  error.value = ''
  notice.value = ''
  try {
    const body = await minnaFetch<{ status: string; new_balance_seconds?: number }>(
      `/admin/billing/proofs/${proof.id}/verify`,
      { method: 'POST', body: JSON.stringify({ approved, reject_reason: rejectReason.value }) },
    )
    if (body.status === 'approved') {
      notice.value = `${copy.value.approved} #${proof.id} · ${copy.value.balanceAfter}: ${body.new_balance_seconds}`
    } else {
      notice.value = `${copy.value.reject}: #${proof.id}`
    }
    rejectReason.value = ''
    await loadProofs()
  } catch (e) {
    const err = e as Error & { status?: number }
    error.value = err.status === 409 ? copy.value.processed : String(e)
  } finally {
    busyId.value = ''
  }
}

onMounted(() => {
  if (token.value) loadProofs().catch(e => (error.value = String(e)))
})
</script>

<template>
  <div class="mx-auto max-w-4xl space-y-6 p-6">
    <header>
      <h1 class="text-2xl font-bold">{{ copy.title }}</h1>
    </header>

    <!-- Sign-in block (sandbox): ops only. -->
    <section class="rounded-xl border border-slate-200 bg-white p-4">
      <div v-if="token" class="flex items-center justify-between">
        <span class="text-sm text-slate-500">{{ phone }} · ops</span>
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

    <p v-if="notice" class="text-sm text-emerald-600">{{ notice }}</p>
    <p v-if="error" class="text-sm text-red-600">{{ error }}</p>

    <section class="space-y-3">
      <p v-if="proofs.length === 0" class="text-sm text-slate-400">{{ copy.empty }}</p>
      <div
        v-for="p in proofs"
        :key="p.id"
        class="rounded-xl border p-4"
        :class="p.status === 'pending' ? 'border-blue-200 bg-white' : 'border-slate-200 bg-slate-50'"
      >
        <div class="flex flex-wrap items-center justify-between gap-2">
          <span class="font-mono text-xs text-slate-400">#{{ p.id }}</span>
          <span
            class="rounded px-2 py-0.5 text-xs font-semibold"
            :class="{
              'bg-blue-100 text-blue-700': p.status === 'pending',
              'bg-emerald-100 text-emerald-700': p.status === 'approved',
              'bg-slate-200 text-slate-600': p.status === 'rejected',
            }"
          >
            {{ p.status }}
          </span>
        </div>
        <div class="mt-2 grid gap-x-6 gap-y-1 text-sm text-slate-600 sm:grid-cols-2 lg:grid-cols-4">
          <span>{{ copy.minutes }}: <b>{{ p.requested_minutes }}</b></span>
          <span>{{ copy.amount }}: <b>{{ p.claimed_amount_cents }}</b></span>
          <span class="truncate" :title="p.proof_cos_key">{{ copy.proof }}: {{ p.proof_cos_key }}</span>
          <span class="text-xs text-slate-400">{{ p.created_at.slice(0, 19).replace('T', ' ') }}</span>
        </div>
        <div v-if="p.status === 'pending'" class="mt-3 flex flex-wrap items-center gap-2">
          <input
            v-model="rejectReason"
            class="min-w-48 flex-1 rounded-md border border-slate-300 px-2 py-1 text-sm"
            :placeholder="copy.rejectReason"
          />
          <button
            class="rounded-md bg-emerald-600 px-3 py-1 text-sm text-white hover:bg-emerald-500 disabled:opacity-50"
            :disabled="busyId === p.id"
            @click="verify(p, true)"
          >
            {{ copy.approve }}
          </button>
          <button
            class="rounded-md bg-red-600 px-3 py-1 text-sm text-white hover:bg-red-500 disabled:opacity-50"
            :disabled="busyId === p.id"
            @click="verify(p, false)"
          >
            {{ copy.reject }}
          </button>
        </div>
      </div>
    </section>
  </div>
</template>
