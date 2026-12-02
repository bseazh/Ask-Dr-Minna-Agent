<script setup lang="ts">
// Call summary page (Spec 06 / M7-M8): shown right after hanging up.
// - shows the call length and the minutes still left this month
// - the action plan is saved ONLY after the parent ticks the opt-in box
//   (default off; declining writes nothing at all)
// - triggers the async post-session report and points to "My plan"
import { computed, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import { getParentToken } from '../../services/parentAuth'
import type { ParentApiError } from '../../services/parentAuth'
import { fetchMyLedger, savePlan, triggerReport } from '../../services/plans'
import ParentHeader from '../../components/parent/ParentHeader.vue'

type SaveState = 'idle' | 'saving' | 'saved' | 'declined' | 'error'
type LoadState = 'loading' | 'ready' | 'error'

const { t } = useI18n()
const router = useRouter()
const route = useRoute()

const state = ref<LoadState>('loading')
const remainingSeconds = ref<number | null>(null)
const saveState = ref<SaveState>('idle')
const optIn = ref(false)
const errorMessage = ref('')
const saveError = ref('')
const reportQueued = ref(false)

const sessionId = computed(() => (typeof route.query.session_id === 'string' ? route.query.session_id : ''))
const durationSeconds = computed(() => {
  const raw = typeof route.query.duration_seconds === 'string' ? Number(route.query.duration_seconds) : NaN
  return Number.isFinite(raw) && raw > 0 ? Math.round(raw) : 0
})
const planTitle = ref('')
const planDetail = ref('')

const durationLabel = computed(() => {
  const total = durationSeconds.value
  const minutes = Math.floor(total / 60)
  const seconds = total % 60
  return `${minutes}:${String(seconds).padStart(2, '0')}`
})

const remainingLabel = computed(() => {
  if (remainingSeconds.value === null) return t('parent.summary.counting')
  const minutes = Math.round(remainingSeconds.value / 60)
  return t('parent.summary.aboutMin', { n: minutes })
})

function friendlyError(error: unknown): string {
  const apiError = error as ParentApiError
  if (apiError?.status === 0) return t('u.netOffline')
  return t('u.loadFailed')
}

async function load(): Promise<void> {
  state.value = 'loading'
  errorMessage.value = ''
  try {
    const ledger = await fetchMyLedger()
    remainingSeconds.value = ledger.remaining_seconds
    state.value = 'ready'
  } catch (error) {
    errorMessage.value = friendlyError(error)
    state.value = 'error'
  }
}

async function queueReport(): Promise<void> {
  if (!sessionId.value) return
  try {
    const res = await triggerReport(sessionId.value)
    reportQueued.value = res.queued
  } catch {
    // The report is a background nicety; the summary page stays usable.
    reportQueued.value = false
  }
}

async function confirmSave(): Promise<void> {
  if (!optIn.value) {
    saveState.value = 'declined'
    return
  }
  if (!planTitle.value.trim()) {
    saveError.value = t('parent.plan.nameRequired')
    return
  }
  saveState.value = 'saving'
  saveError.value = ''
  try {
    const res = await savePlan(sessionId.value, planTitle.value.trim(), planDetail.value.trim(), true)
    saveState.value = res.saved ? 'saved' : 'declined'
  } catch (error) {
    saveState.value = 'error'
    saveError.value = friendlyError(error)
  }
}

function skipSaving(): void {
  optIn.value = false
  // Declined path: nothing is sent to the API at all.
  saveState.value = 'declined'
}

function goPlan(): void {
  void router.push('/parent/plan')
}

function goHome(): void {
  void router.push('/parent')
}

function requireToken(): boolean {
  return Boolean(getParentToken())
}

onMounted(() => {
  if (!requireToken()) {
    void router.push({ path: '/login', query: { redirect: route.fullPath } })
    return
  }
  void load()
  void queueReport()
})
</script>

<template>
  <ParentHeader />
  <main class="parent-page">
    <header class="page-head">
      <button type="button" class="back-link" @click="goHome">{{ t('parent.summary.homeLink') }}</button>
      <p class="page-mark">Ask Dr Minna</p>
      <h1 class="page-title">{{ t('parent.summary.title') }}</h1>
      <p class="page-copy">{{ t('parent.summary.copy') }}</p>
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
      <section class="metric-card">
        <div class="metric-row">
          <span class="metric-label">{{ t('parent.summary.talkTime') }}</span>
          <span class="metric-value mono">{{ durationLabel }}</span>
        </div>
        <div class="metric-row">
          <span class="metric-label">{{ t('parent.summary.leftThisMonth') }}</span>
          <span class="metric-value mono">{{ remainingLabel }}</span>
        </div>
        <p class="metric-note">
          {{
            reportQueued
              ? t('parent.summary.reportPreparing')
              : t('parent.summary.reportLater')
          }}
        </p>
      </section>

      <section class="plan-card">
        <h2 class="section-title">{{ t('parent.summary.planTitle') }}</h2>
        <p class="section-copy">{{ t('parent.summary.planCopy') }}</p>

        <label class="optin-row" for="plan-optin">
          <input id="plan-optin" v-model="optIn" type="checkbox" />
          <span>{{ t('parent.summary.optinLabel') }}</span>
        </label>

        <div v-if="optIn" class="plan-fields">
          <label class="field-label" for="plan-title">{{ t('parent.plan.nameLabel') }}</label>
          <input
            id="plan-title"
            v-model="planTitle"
            class="field-input"
            type="text"
            :maxlength="40"
            :placeholder="t('parent.plan.namePlaceholder')"
          />
          <label class="field-label" for="plan-detail">{{ t('parent.plan.howLabel') }}</label>
          <textarea
            id="plan-detail"
            v-model="planDetail"
            class="field-input area"
            rows="3"
            :maxlength="120"
            :placeholder="t('parent.plan.detailPlaceholder')"
          ></textarea>
        </div>

        <p v-if="saveState === 'saved'" class="notice calm">
          {{ t('parent.summary.saved') }}
        </p>
        <p v-if="saveState === 'declined'" class="notice calm">
          {{ t('parent.summary.declined') }}
        </p>
        <p v-if="saveState === 'error'" class="notice warn">{{ saveError }}</p>

        <div class="action-row">
          <button
            v-if="saveState !== 'saved'"
            type="button"
            class="primary-button"
            :disabled="saveState === 'saving'"
            @click="confirmSave"
          >
            {{ saveState === 'saving' ? t('u.saving') : t('u.save') }}
          </button>
          <button v-if="saveState === 'idle'" type="button" class="ghost-button" @click="skipSaving">
            {{ t('parent.summary.skipSave') }}
          </button>
          <button type="button" class="ghost-button" @click="goPlan">
            {{ t('parent.summary.viewPlan') }}
          </button>
        </div>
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

.metric-card,
.plan-card {
  border: 1px solid #dfe5d9;
  border-radius: 18px;
  background: #fffdf5;
  padding: 16px;
  margin-bottom: 14px;
}

.metric-row {
  display: flex;
  justify-content: space-between;
  align-items: baseline;
  gap: 10px;
  padding: 4px 0;
}

.metric-label {
  font-size: 13px;
  color: #6b7a6f;
}

.metric-value {
  font-size: 16px;
  color: #294d39;
  font-weight: 600;
}

.mono {
  font-family: 'Azeret Mono', ui-monospace, monospace;
}

.metric-note,
.section-copy {
  margin: 10px 0 0;
  font-size: 12px;
  line-height: 1.7;
  color: #6b7a6f;
}

.section-title {
  margin: 0 0 6px;
  font-size: 17px;
  color: #294d39;
  font-weight: 600;
}

.optin-row {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-top: 14px;
  padding: 12px 13px;
  border: 1px solid #dfe5d9;
  border-radius: 14px;
  background: #f4f5ef;
  font-size: 14px;
  color: #294d39;
  cursor: pointer;
}

.optin-row input {
  width: 18px;
  height: 18px;
  accent-color: #3d5d49;
}

.plan-fields {
  margin-top: 12px;
  display: grid;
  gap: 6px;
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

.notice {
  margin: 12px 0 0;
  font-size: 13px;
  line-height: 1.7;
  border-radius: 12px;
  padding: 10px 12px;
}

.notice.calm {
  background: #eef2e6;
  color: #2f4d3a;
}

.notice.warn {
  background: #f7ece1;
  color: #a4562f;
}

.action-row {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  margin-top: 14px;
}

.primary-button {
  border: none;
  border-radius: 999px;
  background: #3d5d49;
  color: #fffdf5;
  font-family: inherit;
  font-size: 14px;
  padding: 11px 22px;
  cursor: pointer;
}

.primary-button:disabled {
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
  padding: 9px 18px;
  cursor: pointer;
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
