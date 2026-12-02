<script setup lang="ts">
// My plan page (Spec 06): the plans the parent explicitly opted into, editable
// and deletable at any time, plus the sanitized post-session report history
// (core concern / empathy affirmation / next step to try + style badge).
import { computed, onMounted, ref } from 'vue'
import ParentHeader from '../../components/parent/ParentHeader.vue'
import { useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import type { ParentApiError } from '../../services/parentAuth'
import {
  deletePlan,
  fetchMyLedger,
  listPlans,
  listReports,
  returnGreeting,
  updatePlan,
  type ActionPlan,
  type SessionReportListItem,
} from '../../services/plans'

type LoadState = 'loading' | 'ready' | 'error'

const { t } = useI18n()
const router = useRouter()

const state = ref<LoadState>('loading')
const errorMessage = ref('')
const plans = ref<ActionPlan[]>([])
const reports = ref<SessionReportListItem[]>([])
const remainingSeconds = ref<number | null>(null)
const greeting = ref('')
const hasPlan = ref(false)

const editingId = ref('')
const editTitle = ref('')
const editDetail = ref('')
const confirmDeleteId = ref('')
const busyPlanId = ref('')
const notice = ref('')

function friendlyError(error: unknown): string {
  const apiError = error as ParentApiError
  if (apiError?.status === 0) return t('u.netOffline')
  return t('u.loadFailed')
}

async function load(): Promise<void> {
  state.value = 'loading'
  errorMessage.value = ''
  try {
    const [planRes, reportRes, greetingRes, ledgerRes] = await Promise.all([
      listPlans(),
      listReports(),
      returnGreeting().catch(() => null),
      fetchMyLedger().catch(() => null),
    ])
    plans.value = planRes.plans
    reports.value = reportRes.reports
    hasPlan.value = greetingRes?.has_saved_plan ?? false
    greeting.value = greetingRes?.greeting_zh ?? ''
    remainingSeconds.value = ledgerRes?.remaining_seconds ?? null
    state.value = 'ready'
  } catch (error) {
    errorMessage.value = friendlyError(error)
    state.value = 'error'
  }
}

function beginEdit(plan: ActionPlan): void {
  editingId.value = plan.id
  editTitle.value = plan.title
  editDetail.value = plan.detail
  notice.value = ''
  confirmDeleteId.value = ''
}

function cancelEdit(): void {
  editingId.value = ''
  editTitle.value = ''
  editDetail.value = ''
}

async function saveEdit(): Promise<void> {
  const planId = editingId.value
  if (!planId || !editTitle.value.trim()) {
    notice.value = t('parent.plan.nameRequired')
    return
  }
  busyPlanId.value = planId
  try {
    await updatePlan(planId, { title: editTitle.value.trim(), detail: editDetail.value.trim() })
    notice.value = t('parent.plan.saved')
    cancelEdit()
    const res = await listPlans()
    plans.value = res.plans
    await refreshGreeting()
  } catch (error) {
    notice.value = friendlyError(error)
  } finally {
    busyPlanId.value = ''
  }
}

async function refreshGreeting(): Promise<void> {
  try {
    const greetingRes = await returnGreeting()
    hasPlan.value = greetingRes.has_saved_plan
    greeting.value = greetingRes.greeting_zh ?? ''
  } catch {
    hasPlan.value = false
    greeting.value = ''
  }
}

function askDelete(planId: string): void {
  confirmDeleteId.value = planId
  cancelEdit()
  notice.value = ''
}

function cancelDelete(): void {
  confirmDeleteId.value = ''
}

async function confirmDelete(): Promise<void> {
  const planId = confirmDeleteId.value
  if (!planId) return
  busyPlanId.value = planId
  try {
    await deletePlan(planId)
    plans.value = plans.value.filter(plan => plan.id !== planId)
    notice.value = t('parent.plan.deleted')
    await refreshGreeting()
  } catch (error) {
    notice.value = friendlyError(error)
  } finally {
    busyPlanId.value = ''
    confirmDeleteId.value = ''
  }
}

function reportTitle(report: SessionReportListItem): string {
  if (report.status === 'ready') return t('parent.plan.notesReady')
  if (report.status === 'pending') return t('parent.plan.notesPending')
  return t('parent.plan.notesFailed')
}

const remainingLabel = computed(() => {
  if (remainingSeconds.value === null) return ''
  const minutes = Math.round(remainingSeconds.value / 60)
  return t('parent.plan.balanceAbout', { n: minutes })
})

function goHome(): void {
  void router.push('/parent')
}

onMounted(() => {
  void load()
})
</script>

<template>
  <ParentHeader />
  <main class="parent-page">
    <header class="page-head">
      <button type="button" class="back-link" @click="goHome">{{ t('parent.summary.homeLink') }}</button>
      <p class="page-mark">Ask Dr Minna</p>
      <h1 class="page-title">{{ t('parent.plan.title') }}</h1>
      <p class="page-copy">
        {{ t('parent.plan.copy') }}
      </p>
      <p v-if="remainingLabel" class="page-balance">{{ remainingLabel }}</p>
    </header>

    <div v-if="state === 'loading'" class="state-block" aria-busy="true">
      <div class="skeleton line-skeleton"></div>
      <div class="skeleton line-skeleton short"></div>
    </div>

    <div v-else-if="state === 'error'" class="state-block">
      <p class="state-text">{{ errorMessage }}</p>
      <button type="button" class="ghost-button" @click="load">{{ t('u.retry') }}</button>
    </div>

    <template v-else>
      <section class="card">
        <h2 class="section-title">{{ t('parent.plan.plansTitle') }}</h2>
        <p v-if="notice" class="notice calm">{{ notice }}</p>

        <p v-if="plans.length === 0" class="empty-text">
          {{ t('parent.plan.plansEmpty') }}
        </p>

        <ul v-else class="plan-list">
          <li v-for="plan in plans" :key="plan.id" class="plan-item">
            <template v-if="editingId === plan.id">
              <label class="field-label" for="edit-title">{{ t('parent.plan.nameLabel') }}</label>
              <input id="edit-title" v-model="editTitle" class="field-input" type="text" :maxlength="40" />
              <label class="field-label" for="edit-detail">{{ t('parent.plan.howLabel') }}</label>
              <textarea id="edit-detail" v-model="editDetail" class="field-input area" rows="3" :maxlength="120"></textarea>
              <div class="row-actions">
                <button type="button" class="primary-button small" :disabled="busyPlanId === plan.id" @click="saveEdit">
                  {{ t('parent.plan.saveEdit') }}
                </button>
                <button type="button" class="ghost-button" @click="cancelEdit">{{ t('parent.plan.cancelEdit') }}</button>
              </div>
            </template>

            <template v-else-if="confirmDeleteId === plan.id">
              <p class="plan-title">{{ plan.title }}</p>
              <p class="plan-detail">{{ plan.detail }}</p>
              <p class="confirm-copy">
                {{ t('parent.plan.deleteConfirm') }}
              </p>
              <div class="row-actions">
                <button type="button" class="danger-button" :disabled="busyPlanId === plan.id" @click="confirmDelete">
                  {{ t('parent.plan.confirmDelete') }}
                </button>
                <button type="button" class="ghost-button" @click="cancelDelete">{{ t('parent.plan.keepIt') }}</button>
              </div>
            </template>

            <template v-else>
              <p class="plan-title">{{ plan.title }}</p>
              <p class="plan-detail">{{ plan.detail }}</p>
              <div class="row-actions">
                <button type="button" class="ghost-button" @click="beginEdit(plan)">{{ t('u.edit') }}</button>
                <button type="button" class="ghost-button danger" @click="askDelete(plan.id)">{{ t('u.delete') }}</button>
              </div>
            </template>
          </li>
        </ul>

        <p v-if="hasPlan && greeting" class="greeting-block">
          <span class="greeting-label">{{ t('parent.plan.greetingLabel') }}</span>
          <span class="greeting-text">{{ greeting }}</span>
        </p>
      </section>

      <section class="card">
        <h2 class="section-title">{{ t('parent.plan.notesTitle') }}</h2>

        <p v-if="reports.length === 0" class="empty-text">
          {{ t('parent.plan.notesEmpty') }}
        </p>

        <ul v-else class="report-list">
          <li v-for="report in reports" :key="report.report_id" class="report-item">
            <div class="report-head">
              <span class="report-status">{{ reportTitle(report) }}</span>
              <span
                class="style-badge"
                :class="{ ok: report.status === 'ready' && report.style_check_passed, off: report.status !== 'ready' }"
              >
                {{
                  report.status === 'ready'
                    ? report.style_check_passed
                      ? t('parent.plan.stylePassed')
                      : t('parent.plan.styleReview')
                    : t('parent.plan.preparingBadge')
                }}
              </span>
            </div>

            <template v-if="report.status === 'ready'">
              <p class="report-line"><span class="line-label">{{ t('parent.plan.coreConcern') }}</span>{{ report.core_concern || '—' }}</p>
              <p class="report-line"><span class="line-label">{{ t('parent.plan.empathy') }}</span>{{ report.empathy_affirmation || '—' }}</p>
              <p class="report-line"><span class="line-label">{{ t('parent.plan.nextStep') }}</span>{{ report.next_step_try || '—' }}</p>
            </template>
            <p v-else-if="report.status === 'pending'" class="report-line">
              {{ t('parent.plan.pendingLine') }}
            </p>
            <p v-else class="report-line">
              {{ t('parent.plan.failedLine') }}
            </p>
          </li>
        </ul>
      </section>
    </template>
  </main>
</template>

<style scoped>
.parent-page {
  max-width: 375px;
  margin: 0 auto;
  min-height: 100vh;
  padding: 20px 16px 32px;
  background: #f7f6ee;
  color: #2b4b3a;
  font-family: 'Noto Serif SC', 'Songti SC', serif;
  box-sizing: border-box;
}

.page-head {
  border: 1px solid #dfe5d9;
  border-radius: 18px;
  background: #fffdf5;
  padding: 16px;
  margin-bottom: 18px;
}

.back-link {
  display: block;
  border: none;
  background: transparent;
  font-family: inherit;
  font-size: 13px;
  color: #445c4e;
  padding: 0 0 8px;
  text-decoration: underline;
  text-underline-offset: 3px;
  cursor: pointer;
}

.page-mark {
  margin: 0;
  font-family: 'Azeret Mono', ui-monospace, monospace;
  font-size: 11px;
  letter-spacing: 0.18em;
  text-transform: uppercase;
  color: #7d8b80;
}

.page-title {
  margin: 4px 0 6px;
  font-size: 20px;
  color: #294d39;
  font-weight: 600;
}

.page-copy {
  margin: 0;
  font-size: 13px;
  line-height: 1.6;
  color: #6b7a6f;
}

.page-balance {
  margin: 10px 0 0;
  font-size: 12px;
  font-family: 'Azeret Mono', ui-monospace, monospace;
  color: #445c4e;
}

.card {
  border: 1px solid #dfe5d9;
  border-radius: 18px;
  background: #fffdf5;
  padding: 16px;
  margin-bottom: 14px;
}

.section-title {
  margin: 0 0 10px;
  font-size: 17px;
  color: #294d39;
  font-weight: 600;
}

.plan-list,
.report-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: grid;
  gap: 10px;
}

.plan-item,
.report-item {
  border: 1px solid #dfe5d9;
  border-radius: 14px;
  background: #f7f6ee;
  padding: 12px 13px;
  display: grid;
  gap: 8px;
}

.plan-title {
  margin: 0;
  font-size: 15px;
  color: #294d39;
  font-weight: 600;
}

.plan-detail,
.report-line,
.confirm-copy {
  margin: 0;
  font-size: 13px;
  line-height: 1.7;
  color: #6b7a6f;
  white-space: pre-wrap;
}

.confirm-copy {
  color: #a4562f;
}

.field-label {
  font-size: 12px;
  color: #445c4e;
}

.field-input {
  width: 100%;
  border: 1px solid #dfe5d9;
  border-radius: 12px;
  background: #fbfaf3;
  padding: 10px 12px;
  font-family: inherit;
  font-size: 14px;
  color: #294d39;
  box-sizing: border-box;
}

.field-input.area {
  resize: vertical;
  line-height: 1.6;
}

.row-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}

.primary-button,
.danger-button {
  border: none;
  border-radius: 999px;
  font-family: inherit;
  font-size: 13px;
  padding: 8px 16px;
  cursor: pointer;
}

.primary-button {
  background: #3d5d49;
  color: #fffdf5;
}

.danger-button {
  background: #a4562f;
  color: #fffdf5;
}

.primary-button:disabled,
.danger-button:disabled {
  opacity: 0.6;
  cursor: default;
}

.ghost-button {
  border: 1px solid #3d5d49;
  border-radius: 999px;
  background: transparent;
  color: #3d5d49;
  font-family: inherit;
  font-size: 13px;
  padding: 7px 16px;
  cursor: pointer;
}

.ghost-button.danger {
  border-color: #a4562f;
  color: #a4562f;
}

.notice {
  margin: 0 0 10px;
  font-size: 13px;
  line-height: 1.6;
  border-radius: 12px;
  padding: 9px 12px;
}

.notice.calm {
  background: #eef2e6;
  color: #2f4d3a;
}

.greeting-block {
  margin: 14px 0 0;
  border-radius: 14px;
  background: linear-gradient(115deg, #e4eddd, #f3eddf 74%, #eceee7);
  padding: 12px 14px;
  display: grid;
  gap: 6px;
}

.greeting-label {
  font-size: 12px;
  color: #445c4e;
}

.greeting-text {
  font-size: 14px;
  line-height: 1.7;
  color: #294d39;
}

.report-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
}

.report-status {
  font-size: 13px;
  font-weight: 600;
  color: #294d39;
}

.style-badge {
  border-radius: 999px;
  font-size: 11px;
  padding: 3px 10px;
  background: #eef2e6;
  color: #2f4d3a;
  white-space: nowrap;
}

.style-badge.off {
  background: #f1efe6;
  color: #6b7a6f;
}

.line-label {
  display: block;
  font-size: 11px;
  letter-spacing: 0.08em;
  color: #445c4e;
  margin-bottom: 2px;
}

.report-line + .report-line {
  border-top: 1px solid #e7e6da;
  padding-top: 8px;
}

.empty-text {
  margin: 0;
  font-size: 13px;
  line-height: 1.7;
  color: #6b7a6f;
}

.state-block {
  padding: 24px 0;
  text-align: center;
}

.skeleton {
  border-radius: 12px;
  background: #e4e9dd;
  animation: pulse 1.4s ease-in-out infinite;
}

.line-skeleton {
  height: 14px;
  margin: 8px auto;
  width: 70%;
}

.line-skeleton.short {
  width: 45%;
}

.state-text {
  margin: 14px 0;
  font-size: 13px;
  line-height: 1.6;
  color: #6b7a6f;
}

@keyframes pulse {
  0%,
  100% {
    opacity: 1;
  }
  50% {
    opacity: 0.55;
  }
}
</style>
