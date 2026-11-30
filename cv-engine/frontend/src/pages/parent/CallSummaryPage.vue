<script setup lang="ts">
// CallSummaryPage — parent post-call summary (Spec 06 Step 4, M7/M8).
// Shows call duration, remaining minutes, the explicit opt-in switch for
// saving the action plan, and the async session report with its style badge.
// Talks to minna-core (business API :18110), not the Go engine /api/v1.
import { computed, onMounted, ref } from 'vue'
import { useRoute } from 'vue-router'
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

interface SessionReport {
  session_id: string
  status: string
  summary: { core_concern_zh: string; empathy_affirmation_zh: string; next_step_zh: string }
  style_check_passed: boolean
  return_greeting_zh: string | null
  created_at: string
}

const copy = {
  'zh-CN': {
    title: '通话小结',
    subtitle: '这次交流就到这里，你可以慢慢决定要不要留下行动计划。',
    durationLabel: '本次通话时长',
    remainingLabel: '剩余可用时长',
    noSession: '还没有通话记录可展示。完成一次通话后，这里会出现小结与行动计划。',
    planSectionTitle: '行动计划（可选）',
    planSectionHint: '只有你勾选确认后才会保存；保存后下次通话我会自然接续这个话题。',
    optInLabel: '我确认要保存这个行动计划',
    titleLabel: '计划名称',
    titlePlaceholder: '例如：起床小游戏',
    detailLabel: '具体内容',
    detailPlaceholder: '例如：早上先玩五分钟猜动物叫声，再穿衣服',
    saveButton: '保存行动计划',
    declineButton: '这次先不保存',
    savedOk: '已保存。下次通话我会自然接续这个计划。',
    declinedOk: '好的，这次不保存，什么都没有留下。',
    reportTitle: '本次交流报告',
    reportPending: '报告生成中，稍后可在「我的计划」查看。',
    coreConcern: '核心困扰',
    empathy: '共情肯定',
    nextStep: '下一步尝试',
    stylePassed: '已通过表达风格校验',
    styleFailed: '表达风格校验未通过',
    viewPlans: '查看我的计划与历史报告',
    loadFailed: '服务暂时不可用，请稍后再试。',
    needLogin: '请先登录后再查看通话小结。',
  },
  'en-US': {
    title: 'Call Summary',
    subtitle: 'That is all for this call — take your time deciding whether to keep an action plan.',
    durationLabel: 'Call duration',
    remainingLabel: 'Remaining minutes',
    noSession: 'No call to summarize yet. Finish a call and the summary plus action plan will appear here.',
    planSectionTitle: 'Action plan (optional)',
    planSectionHint: 'It is saved only after you tick the confirmation; next call will pick it up naturally.',
    optInLabel: 'I confirm saving this action plan',
    titleLabel: 'Plan name',
    titlePlaceholder: 'e.g. Morning wake-up game',
    detailLabel: 'Details',
    detailPlaceholder: 'e.g. Play five minutes of animal-guessing before getting dressed',
    saveButton: 'Save action plan',
    declineButton: 'Not this time',
    savedOk: 'Saved. Next call will continue from this plan.',
    declinedOk: 'Okay — nothing was saved this time.',
    reportTitle: 'Session report',
    reportPending: 'Report is being generated; check “My Plan” later.',
    coreConcern: 'Main concern',
    empathy: 'Empathy & affirmation',
    nextStep: 'Next small step',
    stylePassed: 'Passed style check',
    styleFailed: 'Style check failed',
    viewPlans: 'View my plans & history',
    loadFailed: 'Service temporarily unavailable, please try again later.',
    needLogin: 'Please log in first to see the call summary.',
  },
} as const

const route = useRoute()
const isZh = computed(() => i18n.global.locale.value === 'zh-CN')
const t = computed(() => copy[isZh.value ? 'zh-CN' : 'en-US'])

const sessionId = computed(() => String(route.query.session_id ?? ''))
const durationSeconds = computed(() => Number(route.query.duration_seconds ?? 0) || 0)

const remainingSeconds = ref<number | null>(null)
const savedPlan = ref<Plan | null>(null)
const report = ref<SessionReport | null>(null)
const reportLoading = ref(false)
const optIn = ref(false)
const planTitle = ref('')
const planDetail = ref('')
const notice = ref<'' | 'saved' | 'declined' | 'failed' | 'unauthorized'>('')
const submitting = ref(false)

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

function formatDuration(seconds: number): string {
  const m = Math.floor(seconds / 60)
  const s = seconds % 60
  return isZh.value ? `${m} 分 ${s} 秒` : `${m}m ${s}s`
}

async function loadLedger() {
  try {
    const data = await minnaRequest<{ remaining_seconds: number }>('/api/v1/ledger/me')
    remainingSeconds.value = data.remaining_seconds
  } catch (err) {
    if (err instanceof Error && err.message === 'unauthorized') notice.value = 'unauthorized'
  }
}

async function loadSavedPlan() {
  if (!sessionId.value) return
  try {
    const data = await minnaRequest<{ plans: Plan[] }>('/api/v1/plans')
    savedPlan.value = data.plans.find(p => p.session_id === sessionId.value && p.status !== 'deleted') ?? null
    if (savedPlan.value) {
      optIn.value = true
      planTitle.value = savedPlan.value.title
      planDetail.value = savedPlan.value.detail
    }
  } catch {
    // plan list is optional for this page
  }
}

async function loadReport() {
  if (!sessionId.value) return
  reportLoading.value = true
  try {
    try {
      report.value = await minnaRequest<SessionReport>(`/api/v1/sessions/${encodeURIComponent(sessionId.value)}/report`)
    } catch {
      report.value = await minnaRequest<SessionReport>(`/api/v1/sessions/${encodeURIComponent(sessionId.value)}/report`, { method: 'POST' })
    }
  } catch (err) {
    if (!(err instanceof Error && err.message === 'unauthorized')) notice.value = notice.value === 'unauthorized' ? notice.value : 'failed'
  } finally {
    reportLoading.value = false
  }
}

async function savePlan(optInConfirmed: boolean) {
  submitting.value = true
  notice.value = ''
  try {
    const body = {
      session_id: sessionId.value || 'ses_manual',
      title: planTitle.value.trim() || (isZh.value ? '亲子小约定' : 'Family mini-plan'),
      detail: planDetail.value.trim(),
      opt_in_confirmed: optInConfirmed,
    }
    const res = await minnaRequest<{ saved: boolean; plan?: Plan }>('/api/v1/plans', {
      method: 'POST',
      body: JSON.stringify(body),
    })
    if (res.saved && res.plan) {
      savedPlan.value = res.plan
      notice.value = 'saved'
    } else {
      savedPlan.value = null
      notice.value = 'declined'
    }
  } catch (err) {
    notice.value = err instanceof Error && err.message === 'unauthorized' ? 'unauthorized' : 'failed'
  } finally {
    submitting.value = false
  }
}

onMounted(() => {
  loadLedger()
  loadSavedPlan()
  loadReport()
})
</script>

<template>
  <div class="mx-auto flex min-h-screen w-full max-w-2xl flex-col gap-6 bg-slate-50 px-4 py-10 text-slate-800">
    <header>
      <h1 class="text-2xl font-bold">{{ t.title }}</h1>
      <p class="mt-1 text-sm text-slate-500">{{ t.subtitle }}</p>
    </header>

    <p v-if="notice === 'unauthorized'" class="rounded-lg bg-amber-50 px-4 py-3 text-sm text-amber-700">
      {{ t.needLogin }}
    </p>

    <section class="grid grid-cols-2 gap-3">
      <div class="rounded-xl bg-slate-100 px-4 py-3">
        <p class="text-xs text-slate-500">{{ t.durationLabel }}</p>
        <p class="mt-1 text-lg font-semibold">{{ formatDuration(durationSeconds) }}</p>
      </div>
      <div class="rounded-xl bg-slate-100 px-4 py-3">
        <p class="text-xs text-slate-500">{{ t.remainingLabel }}</p>
        <p class="mt-1 text-lg font-semibold">
          <template v-if="remainingSeconds !== null">{{ formatDuration(remainingSeconds) }}</template>
          <template v-else>—</template>
        </p>
      </div>
    </section>

    <p v-if="!sessionId" class="rounded-xl bg-slate-50 px-4 py-6 text-sm text-slate-500">
      {{ t.noSession }}
    </p>

    <template v-else>
      <section class="rounded-xl border border-slate-200 p-4">
        <h2 class="text-base font-semibold">{{ t.planSectionTitle }}</h2>
        <p class="mt-1 text-xs text-slate-500">{{ t.planSectionHint }}</p>

        <p
          v-if="savedPlan && notice !== 'declined'"
          data-testid="saved-plan-badge"
          class="mt-2 inline-flex rounded bg-emerald-50 px-2 py-1 text-xs text-emerald-700"
        >
          ✓ {{ savedPlan.title }}
        </p>

        <label class="mt-3 flex items-start gap-2 text-sm">
          <input v-model="optIn" type="checkbox" class="mt-0.5 size-4" />
          <span>{{ t.optInLabel }}</span>
        </label>

        <div class="mt-3 grid gap-3">
          <label class="grid gap-1 text-sm">
            <span class="text-slate-500">{{ t.titleLabel }}</span>
            <input
              v-model="planTitle"
              type="text"
              :placeholder="t.titlePlaceholder"
              class="rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-sky-500 focus:outline-none"
            />
          </label>
          <label class="grid gap-1 text-sm">
            <span class="text-slate-500">{{ t.detailLabel }}</span>
            <textarea
              v-model="planDetail"
              rows="2"
              :placeholder="t.detailPlaceholder"
              class="rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-sky-500 focus:outline-none"
            />
          </label>
        </div>

        <div class="mt-4 flex flex-wrap gap-2">
          <button
            type="button"
            :disabled="submitting || !optIn"
            class="rounded-lg bg-sky-600 px-4 py-2 text-sm font-medium text-white disabled:cursor-not-allowed disabled:opacity-40"
            @click="savePlan(true)"
          >
            {{ t.saveButton }}
          </button>
          <button
            type="button"
            :disabled="submitting"
            class="rounded-lg border border-slate-300 px-4 py-2 text-sm text-slate-600 disabled:opacity-40"
            @click="savePlan(false)"
          >
            {{ t.declineButton }}
          </button>
        </div>

        <p v-if="notice === 'saved'" class="mt-3 rounded-lg bg-emerald-50 px-3 py-2 text-sm text-emerald-700">{{ t.savedOk }}</p>
        <p v-else-if="notice === 'declined'" class="mt-3 rounded-lg bg-slate-100 px-3 py-2 text-sm text-slate-600">{{ t.declinedOk }}</p>
        <p v-else-if="notice === 'failed'" class="mt-3 rounded-lg bg-rose-50 px-3 py-2 text-sm text-rose-600">{{ t.loadFailed }}</p>
      </section>

      <section class="rounded-xl border border-slate-200 p-4">
        <div class="flex items-center justify-between">
          <h2 data-testid="report-title" class="text-base font-semibold">{{ t.reportTitle }}</h2>
          <span
            v-if="report"
            data-testid="report-style-badge"
            class="rounded px-2 py-0.5 text-xs"
            :class="report.style_check_passed ? 'bg-emerald-50 text-emerald-700' : 'bg-rose-50 text-rose-600'"
          >
            {{ report.style_check_passed ? t.stylePassed : t.styleFailed }}
          </span>
        </div>

        <p v-if="reportLoading && !report" class="mt-2 text-sm text-slate-500">{{ t.reportPending }}</p>
        <dl v-else-if="report" class="mt-3 grid gap-3 text-sm">
          <div class="rounded-lg bg-slate-50 px-3 py-2">
            <dt class="text-xs text-slate-500">{{ t.coreConcern }}</dt>
            <dd class="mt-0.5">{{ report.summary.core_concern_zh }}</dd>
          </div>
          <div class="rounded-lg bg-slate-50 px-3 py-2">
            <dt class="text-xs text-slate-500">{{ t.empathy }}</dt>
            <dd class="mt-0.5">{{ report.summary.empathy_affirmation_zh }}</dd>
          </div>
          <div class="rounded-lg bg-slate-50 px-3 py-2">
            <dt class="text-xs text-slate-500">{{ t.nextStep }}</dt>
            <dd class="mt-0.5">{{ report.summary.next_step_zh }}</dd>
          </div>
        </dl>
      </section>
    </template>

    <router-link to="/parent/my-plan" class="text-sm text-sky-600 hover:underline">
      {{ t.viewPlans }} →
    </router-link>
  </div>
</template>
