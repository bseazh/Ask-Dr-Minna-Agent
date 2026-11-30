<script setup lang="ts">
// MyPlanPage — parent's saved action plans & history reports (Spec 06 Step 4).
// View / edit / delete opt-in action plans, preview the next-visit greeting,
// and browse past session reports. Talks to minna-core (:18110).
import { computed, onMounted, ref } from 'vue'
import { i18n } from '../../i18n'

const MINNA_API_BASE = (import.meta.env.VITE_MINNA_CORE_API_BASE as string | undefined) ?? '/minna-api'
const TOKEN_STORAGE_KEY = 'minna.auth_token'

interface Plan {
  id: string
  session_id: string
  title: string
  detail: string
  status: string
  opt_in_confirmed: boolean
  created_at: string
}

interface ReturnGreeting {
  has_saved_plan: boolean
  plan_id?: string
  plan_title?: string
  greeting_zh: string | null
}

interface SessionReport {
  report_id: string
  session_id: string
  status: string
  summary: { core_concern_zh: string; empathy_affirmation_zh: string; next_step_zh: string }
  style_check_passed: boolean
  created_at: string
}

const copy = {
  'zh-CN': {
    title: '我的计划',
    subtitle: '这里只显示你确认保存过的行动计划，可随时编辑或删除。',
    greetingTitle: '下次通话的开场',
    greetingHint: '保存了计划后，下次通话我会从这里自然接续。',
    greetingEmpty: '还没有保存的行动计划。通话结束后勾选确认即可保存。',
    plansTitle: '行动计划',
    plansEmpty: '还没有行动计划。',
    edit: '编辑',
    delete: '删除',
    save: '保存修改',
    cancel: '取消',
    confirmDelete: '确定要删除这个计划吗？删除后下次通话不再接续。',
    statusActive: '进行中',
    statusDone: '已完成',
    statusPaused: '已暂停',
    markDone: '标记完成',
    reactivate: '重新激活',
    reportsTitle: '历史报告',
    reportsEmpty: '还没有历史报告。完成通话后会自动生成（异步，不影响挂断）。',
    coreConcern: '核心困扰',
    empathy: '共情肯定',
    nextStep: '下一步尝试',
    stylePassed: '风格校验通过',
    styleFailed: '风格校验未通过',
    callSummary: '通话小结',
    loadFailed: '服务暂时不可用，请稍后再试。',
    needLogin: '请先登录后查看我的计划。',
  },
  'en-US': {
    title: 'My Plan',
    subtitle: 'Only plans you explicitly confirmed live here; edit or delete them anytime.',
    greetingTitle: 'How the next call starts',
    greetingHint: 'Once a plan is saved, the next call continues from here naturally.',
    greetingEmpty: 'No saved plan yet. Tick the confirmation after a call to save one.',
    plansTitle: 'Action plans',
    plansEmpty: 'No action plans yet.',
    edit: 'Edit',
    delete: 'Delete',
    save: 'Save changes',
    cancel: 'Cancel',
    confirmDelete: 'Delete this plan? The next call will no longer continue from it.',
    statusActive: 'Active',
    statusDone: 'Done',
    statusPaused: 'Paused',
    markDone: 'Mark done',
    reactivate: 'Reactivate',
    reportsTitle: 'History reports',
    reportsEmpty: 'No reports yet. They are generated asynchronously after each call (never blocking hang-up).',
    coreConcern: 'Main concern',
    empathy: 'Empathy & affirmation',
    nextStep: 'Next small step',
    stylePassed: 'Style check passed',
    styleFailed: 'Style check failed',
    callSummary: 'Call summary',
    loadFailed: 'Service temporarily unavailable, please try again later.',
    needLogin: 'Please log in first to see your plans.',
  },
} as const

const isZh = computed(() => i18n.global.locale.value === 'zh-CN')
const t = computed(() => copy[isZh.value ? 'zh-CN' : 'en-US'])

const plans = ref<Plan[]>([])
const greeting = ref<ReturnGreeting | null>(null)
const reports = ref<SessionReport[]>([])
const loading = ref(true)
const notice = ref<'' | 'failed' | 'unauthorized'>('')
const editingId = ref<string | null>(null)
const editTitle = ref('')
const editDetail = ref('')

function authHeaders(): Record<string, string> {
  const token = window.localStorage.getItem(TOKEN_STORAGE_KEY)
  return token ? { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' } : { 'Content-Type': 'application/json' }
}

async function minnaRequest<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${MINNA_API_BASE}${path}`, { ...init, headers: authHeaders() })
  if (res.status === 401 || res.status === 403) throw new Error('unauthorized')
  if (!res.ok) throw new Error(`minna-core ${res.status} ${path}`)
  return res.json() as Promise<T>
}

function statusLabel(status: string): string {
  if (status === 'done') return t.value.statusDone
  if (status === 'paused') return t.value.statusPaused
  return t.value.statusActive
}

function statusClass(status: string): string {
  if (status === 'done') return 'bg-slate-100 text-slate-500'
  if (status === 'paused') return 'bg-amber-50 text-amber-700'
  return 'bg-emerald-50 text-emerald-700'
}

function formatTime(iso: string): string {
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return iso
  return d.toLocaleString(isZh.value ? 'zh-CN' : 'en-US')
}

function startEdit(plan: Plan) {
  editingId.value = plan.id
  editTitle.value = plan.title
  editDetail.value = plan.detail
}

function cancelEdit() {
  editingId.value = null
}

async function loadAll() {
  loading.value = true
  try {
    const [planRes, greetingRes, reportRes] = await Promise.allSettled([
      minnaRequest<{ plans: Plan[] }>('/api/v1/plans'),
      minnaRequest<ReturnGreeting>('/api/v1/plans/return-greeting'),
      minnaRequest<{ reports: SessionReport[] }>('/api/v1/reports'),
    ])
    if (planRes.status === 'fulfilled') {
      plans.value = planRes.value.plans.filter(p => p.status !== 'deleted')
    }
    if (greetingRes.status === 'fulfilled') greeting.value = greetingRes.value
    if (reportRes.status === 'fulfilled') reports.value = reportRes.value.reports
    if (planRes.status === 'rejected' || greetingRes.status === 'rejected') {
      const firstError: unknown =
        planRes.status === 'rejected'
          ? planRes.reason
          : greetingRes.status === 'rejected'
            ? greetingRes.reason
            : null
      notice.value = firstError instanceof Error && firstError.message === 'unauthorized' ? 'unauthorized' : 'failed'
    }
  } finally {
    loading.value = false
  }
}

async function saveEdit(plan: Plan) {
  try {
    const updated = await minnaRequest<{ plan: Plan }>(`/api/v1/plans/${encodeURIComponent(plan.id)}`, {
      method: 'PATCH',
      body: JSON.stringify({ title: editTitle.value.trim(), detail: editDetail.value.trim() }),
    })
    plans.value = plans.value.map(p => (p.id === plan.id ? updated.plan : p))
    editingId.value = null
    await loadAll() // refresh greeting preview after the rename
  } catch (err) {
    notice.value = err instanceof Error && err.message === 'unauthorized' ? 'unauthorized' : 'failed'
  }
}

async function toggleStatus(plan: Plan) {
  const next = plan.status === 'done' ? 'active' : 'done'
  try {
    const updated = await minnaRequest<{ plan: Plan }>(`/api/v1/plans/${encodeURIComponent(plan.id)}`, {
      method: 'PATCH',
      body: JSON.stringify({ status: next }),
    })
    plans.value = plans.value.map(p => (p.id === plan.id ? updated.plan : p))
    await loadAll()
  } catch (err) {
    notice.value = err instanceof Error && err.message === 'unauthorized' ? 'unauthorized' : 'failed'
  }
}

async function removePlan(plan: Plan) {
  if (!window.confirm(t.value.confirmDelete)) return
  try {
    await minnaRequest(`/api/v1/plans/${encodeURIComponent(plan.id)}`, { method: 'DELETE' })
    plans.value = plans.value.filter(p => p.id !== plan.id)
    await loadAll()
  } catch (err) {
    notice.value = err instanceof Error && err.message === 'unauthorized' ? 'unauthorized' : 'failed'
  }
}

onMounted(loadAll)
</script>

<template>
  <div class="mx-auto flex min-h-screen w-full max-w-2xl flex-col gap-6 bg-slate-50 px-4 py-10 text-slate-800">
    <header>
      <h1 class="text-2xl font-bold">{{ t.title }}</h1>
      <p class="mt-1 text-sm text-slate-500">{{ t.subtitle }}</p>
    </header>

    <p v-if="notice === 'unauthorized'" class="rounded-lg bg-amber-50 px-4 py-3 text-sm text-amber-700">{{ t.needLogin }}</p>
    <p v-else-if="notice === 'failed'" class="rounded-lg bg-rose-50 px-4 py-3 text-sm text-rose-600">{{ t.loadFailed }}</p>

    <section class="rounded-xl bg-sky-50 p-4">
      <h2 class="text-base font-semibold text-sky-900">{{ t.greetingTitle }}</h2>
      <template v-if="greeting?.has_saved_plan">
        <p data-testid="greeting-text" class="mt-2 text-sm leading-relaxed text-sky-800">「{{ greeting.greeting_zh }}」</p>
        <p class="mt-1 text-xs text-sky-600">{{ t.greetingHint }}</p>
      </template>
      <p v-else class="mt-2 text-sm text-slate-500">{{ loading ? '…' : t.greetingEmpty }}</p>
    </section>

    <section>
      <h2 class="text-base font-semibold">{{ t.plansTitle }}</h2>
      <p v-if="plans.length === 0 && !loading" class="mt-2 text-sm text-slate-500">{{ t.plansEmpty }}</p>
      <ul class="mt-2 grid gap-3">
        <li v-for="plan in plans" :key="plan.id" class="rounded-xl border border-slate-200 p-4">
          <div class="flex items-start justify-between gap-2">
            <div class="min-w-0">
              <div class="flex items-center gap-2">
                <h3 class="truncate font-medium">{{ plan.title }}</h3>
                <span data-testid="plan-status" class="rounded px-2 py-0.5 text-xs" :class="statusClass(plan.status)">{{ statusLabel(plan.status) }}</span>
              </div>
              <p class="mt-1 text-sm text-slate-600">{{ plan.detail }}</p>
              <p class="mt-1 text-xs text-slate-400">{{ formatTime(plan.created_at) }}</p>
            </div>
            <div class="flex shrink-0 flex-col items-end gap-1 text-xs">
              <button class="text-sky-600 hover:underline" @click="startEdit(plan)">{{ t.edit }}</button>
              <button class="text-slate-500 hover:underline" @click="toggleStatus(plan)">
                {{ plan.status === 'done' ? t.reactivate : t.markDone }}
              </button>
              <button class="text-rose-500 hover:underline" @click="removePlan(plan)">{{ t.delete }}</button>
            </div>
          </div>

          <div v-if="editingId === plan.id" class="mt-3 grid gap-2 border-t border-slate-100 pt-3">
            <input
              v-model="editTitle"
              type="text"
              class="rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-sky-500 focus:outline-none"
            />
            <textarea
              v-model="editDetail"
              rows="2"
              class="rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-sky-500 focus:outline-none"
            />
            <div class="flex gap-2">
              <button class="rounded-lg bg-sky-600 px-3 py-1.5 text-xs font-medium text-white" @click="saveEdit(plan)">{{ t.save }}</button>
              <button class="rounded-lg border border-slate-300 px-3 py-1.5 text-xs text-slate-600" @click="cancelEdit">{{ t.cancel }}</button>
            </div>
          </div>
        </li>
      </ul>
    </section>

    <section>
      <h2 class="text-base font-semibold">{{ t.reportsTitle }}</h2>
      <p v-if="reports.length === 0 && !loading" class="mt-2 text-sm text-slate-500">{{ t.reportsEmpty }}</p>
      <ul class="mt-2 grid gap-3">
        <li v-for="report in reports" :key="report.report_id" class="rounded-xl border border-slate-200 p-4">
          <div class="flex items-center justify-between">
            <span class="text-xs text-slate-400">{{ formatTime(report.created_at) }}</span>
            <span
              data-testid="report-style-badge"
              class="rounded px-2 py-0.5 text-xs"
              :class="report.style_check_passed ? 'bg-emerald-50 text-emerald-700' : 'bg-rose-50 text-rose-600'"
            >
              {{ report.style_check_passed ? t.stylePassed : t.styleFailed }}
            </span>
          </div>
          <dl class="mt-2 grid gap-2 text-sm">
            <div>
              <dt class="text-xs text-slate-500">{{ t.coreConcern }}</dt>
              <dd>{{ report.summary.core_concern_zh }}</dd>
            </div>
            <div>
              <dt class="text-xs text-slate-500">{{ t.empathy }}</dt>
              <dd>{{ report.summary.empathy_affirmation_zh }}</dd>
            </div>
            <div>
              <dt class="text-xs text-slate-500">{{ t.nextStep }}</dt>
              <dd>{{ report.summary.next_step_zh }}</dd>
            </div>
          </dl>
          <router-link
            :to="{ path: '/parent/call-summary', query: { session_id: report.session_id } }"
            class="mt-2 inline-block text-xs text-sky-600 hover:underline"
          >
            {{ t.callSummary }} →
          </router-link>
        </li>
      </ul>
    </section>
  </div>
</template>
