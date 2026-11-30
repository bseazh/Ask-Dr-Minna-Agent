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

type SaveState = 'idle' | 'saving' | 'saved' | 'declined' | 'error'
type LoadState = 'loading' | 'ready' | 'error'

const { locale } = useI18n()
const router = useRouter()
const route = useRoute()
const zh = computed(() => locale.value.startsWith('zh'))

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
  if (remainingSeconds.value === null) return zh.value ? '统计中' : 'Counting'
  const minutes = Math.round(remainingSeconds.value / 60)
  return zh.value ? `约 ${minutes} 分钟` : `about ${minutes} min`
})

function friendlyError(error: unknown): string {
  const apiError = error as ParentApiError
  if (apiError?.status === 0) {
    return zh.value ? '网络不太顺畅，请检查后重试。' : 'The network seems offline. Please try again.'
  }
  return zh.value ? '内容加载失败，请稍后再试。' : 'Could not load the content. Please try again later.'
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
    saveError.value = zh.value ? '先给这个小约定起个名字。' : 'Give this plan a short name first.'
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
  <main class="parent-page">
    <header class="page-head">
      <button type="button" class="back-link" @click="goHome">{{ zh ? '返回首页' : 'Home' }}</button>
      <p class="page-mark">Ask Dr Minna</p>
      <h1 class="page-title">{{ zh ? '这次通话' : 'This session' }}</h1>
      <p class="page-copy">{{ zh ? '先歇一歇。要不要留一点这次的内容，由你决定。' : 'Take a breath. What stays from this call is up to you.' }}</p>
    </header>

    <div v-if="state === 'loading'" class="state-block" aria-busy="true">
      <div class="skeleton line-skeleton"></div>
      <div class="skeleton line-skeleton short"></div>
    </div>

    <div v-else-if="state === 'error'" class="state-block">
      <p class="state-text">{{ errorMessage }}</p>
      <button type="button" class="ghost-button" @click="load">{{ zh ? '重试' : 'Retry' }}</button>
    </div>

    <template v-else>
      <section class="metric-card">
        <div class="metric-row">
          <span class="metric-label">{{ zh ? '本次通话时长' : 'Talk time' }}</span>
          <span class="metric-value mono">{{ durationLabel }}</span>
        </div>
        <div class="metric-row">
          <span class="metric-label">{{ zh ? '这个月剩余' : 'Left this month' }}</span>
          <span class="metric-value mono">{{ remainingLabel }}</span>
        </div>
        <p class="metric-note">
          {{
            reportQueued
              ? zh
                ? '这次交流的记录正在整理，稍后可以在"我的记录"里回看。'
                : 'The session notes are being prepared. You can read them later in "My records".'
              : zh
                ? '这次交流的记录稍后可以在"我的记录"里回看。'
                : 'You can read the session notes later in "My records".'
          }}
        </p>
      </section>

      <section class="plan-card">
        <h2 class="section-title">{{ zh ? '留下这次的小约定' : 'Keep this session plan' }}</h2>
        <p class="section-copy">
          {{ zh ? '勾选后我们才会保存。不保存，这次的内容就不会留下来。' : 'Nothing is stored unless you tick this box.' }}
        </p>

        <label class="optin-row" for="plan-optin">
          <input id="plan-optin" v-model="optIn" type="checkbox" />
          <span>{{ zh ? '帮我记住这次的行动计划' : 'Save this action plan for me' }}</span>
        </label>

        <div v-if="optIn" class="plan-fields">
          <label class="field-label" for="plan-title">{{ zh ? '约定名称' : 'Plan name' }}</label>
          <input
            id="plan-title"
            v-model="planTitle"
            class="field-input"
            type="text"
            :maxlength="40"
            :placeholder="zh ? '例如：起床小游戏' : 'e.g. Morning wake-up game'"
          />
          <label class="field-label" for="plan-detail">{{ zh ? '具体怎么试（可选）' : 'How to try it (optional)' }}</label>
          <textarea
            id="plan-detail"
            v-model="planDetail"
            class="field-input area"
            rows="3"
            :maxlength="120"
            :placeholder="zh ? '例如：明早起床先玩五分钟猜动物叫声' : 'e.g. Play the animal-sound game for five minutes'"
          ></textarea>
        </div>

        <p v-if="saveState === 'saved'" class="notice calm">
          {{ zh ? '已经保存好。你随时可以在"我的计划"里修改或删除。' : 'Saved. You can edit or delete it any time in "My plan".' }}
        </p>
        <p v-if="saveState === 'declined'" class="notice calm">
          {{ zh ? '好的，这次的内容不会被保存。' : 'All right, nothing will be saved from this session.' }}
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
            {{ saveState === 'saving' ? (zh ? '正在保存…' : 'Saving…') : zh ? '保存' : 'Save' }}
          </button>
          <button v-if="saveState === 'idle'" type="button" class="ghost-button" @click="skipSaving">
            {{ zh ? '这次先不保存' : 'Not this time' }}
          </button>
          <button type="button" class="ghost-button" @click="goPlan">
            {{ zh ? '查看我的计划' : 'View my plan' }}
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
