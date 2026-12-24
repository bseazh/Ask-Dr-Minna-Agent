<script setup lang="ts">
// Parent account & data page (WP6.1 — Spec MEM-1 / DATA-2). Two cards on one
// calm surface:
// - the long-term-memory switch: the parent's choice persists either way; when
//   the deployment master switch is off we say so instead of pretending the
//   flip does something (G-18);
// - delete/export data requests: submitting lands in the ops queue as
//   `submitted`; a same-type open request is rendered as "already in
//   progress", never as an error. Conversation text can never appear here —
//   the export payload is structure-only by backend contract.
import { computed, onMounted, ref } from 'vue'
import ParentHeader from '../../components/parent/ParentHeader.vue'
import { useI18n } from 'vue-i18n'
import {
  fetchMemorySetting,
  fetchMyDataRequests,
  putMemorySetting,
  submitDataRequest,
  type DataRequest,
  type DataRequestStatus,
  type DataRequestType,
  type MemorySetting,
} from '../../services/parentDataRights'
import {
  fetchSurveyStatus,
  issueSurveyCode,
  type SurveyKind,
  type SurveyStatus,
} from '../../services/surveyEval'

const { t } = useI18n()

const setting = ref<MemorySetting | null>(null)
const loading = ref(true)
const loadError = ref('')
const savingSwitch = ref(false)
const switchError = ref('')

const requests = ref<DataRequest[]>([])
const submittingType = ref<DataRequestType | null>(null)
const requestNote = ref('')
const requestsError = ref('')

// WP6.2c (P5/Q-4): the growth-survey card. The participation code is shown
// exactly once at generation time — it lives in `revealedCodes` only until
// the page navigates away; nothing re-fetches or re-displays it.
const survey = ref<SurveyStatus | null>(null)
const surveyLoading = ref(true)
const surveyError = ref('')
const issuingKind = ref<SurveyKind | null>(null)
const surveyNote = ref('')
const revealedCodes = ref<Partial<Record<SurveyKind, string>>>({})
const copiedKind = ref<SurveyKind | null>(null)

const surveyOpen = computed(() => survey.value?.window?.in_window === true)

const KIND_KEYS: Record<SurveyKind, string> = { pre: 'pretest', post: 'posttest' }

async function reloadSurvey(): Promise<void> {
  surveyLoading.value = true
  surveyError.value = ''
  try {
    survey.value = await fetchSurveyStatus()
  } catch {
    surveyError.value = t('parent.accountData.surveyLoadFailed')
  } finally {
    surveyLoading.value = false
  }
}

async function issueCode(kind: SurveyKind): Promise<void> {
  if (issuingKind.value) return
  issuingKind.value = kind
  surveyNote.value = ''
  surveyError.value = ''
  try {
    const result = await issueSurveyCode(kind)
    revealedCodes.value = { ...revealedCodes.value, [kind]: result.code }
    await reloadSurvey()
  } catch (error) {
    const code = (error as { code?: string }).code
    surveyError.value =
      code === 'SURVEY_WINDOW_CLOSED'
        ? t('parent.accountData.surveyWindowClosed')
        : t('parent.accountData.surveyIssueFailed')
  } finally {
    issuingKind.value = null
  }
}

async function copyCode(kind: SurveyKind): Promise<void> {
  const code = revealedCodes.value[kind]
  if (!code) return
  try {
    await navigator.clipboard.writeText(code)
    copiedKind.value = kind
    setTimeout(() => {
      if (copiedKind.value === kind) copiedKind.value = null
    }, 1500)
  } catch {
    // Clipboard unavailable (insecure context): the code stays visible.
  }
}

const statusLabel = (status: DataRequestStatus): string =>
  ({
    submitted: t('parent.accountData.statusSubmitted'),
    accepted: t('parent.accountData.statusAccepted'),
    purged: t('parent.accountData.statusPurged'),
  })[status]

const typeLabel = (type: DataRequestType): string =>
  type === 'delete' ? t('parent.accountData.requestDelete') : t('parent.accountData.requestExport')

/** One open request per type disables its submit button (backend 409s anyway). */
const openTypes = computed(
  () => new Set(requests.value.filter(r => r.status !== 'purged').map(r => r.request_type)),
)

onMounted(async () => {
  await Promise.all([reloadSetting(), reloadRequests(), reloadSurvey()])
})

async function reloadSetting(): Promise<void> {
  loading.value = true
  loadError.value = ''
  switchError.value = ''
  try {
    setting.value = await fetchMemorySetting()
  } catch {
    loadError.value = t('parent.accountData.loadFailed')
  } finally {
    loading.value = false
  }
}

async function reloadRequests(): Promise<void> {
  try {
    requests.value = (await fetchMyDataRequests()).requests
  } catch {
    requestsError.value = t('parent.accountData.requestsLoadFailed')
  }
}

async function toggleMemory(): Promise<void> {
  if (!setting.value || savingSwitch.value) return
  savingSwitch.value = true
  switchError.value = ''
  const next = !setting.value.memory_enabled
  try {
    setting.value = await putMemorySetting(next)
  } catch {
    switchError.value = t('parent.accountData.switchSaveFailed')
  } finally {
    savingSwitch.value = false
  }
}

async function submitRequest(requestType: DataRequestType): Promise<void> {
  if (submittingType.value) return
  submittingType.value = requestType
  requestNote.value = ''
  requestsError.value = ''
  try {
    await submitDataRequest(requestType)
    requestNote.value = t('parent.accountData.submittedNote', {
      type: typeLabel(requestType),
    })
    await reloadRequests()
  } catch (error) {
    const code = (error as { code?: string }).code
    requestNote.value =
      code === 'REQUEST_ALREADY_OPEN'
        ? t('parent.accountData.alreadyOpen', { type: typeLabel(requestType) })
        : t('parent.accountData.submitFailed')
  } finally {
    submittingType.value = null
  }
}
</script>

<template>
  <div class="account-data-page">
    <ParentHeader />

    <main class="ad-main">
      <p class="ad-kicker">{{ t('parent.accountData.kicker') }}</p>
      <h1 class="ad-title">{{ t('parent.accountData.title') }}</h1>
      <p class="ad-sub">{{ t('parent.accountData.sub') }}</p>

      <!-- Card 1: the memory switch -->
      <section class="ad-card" data-testid="ad-memory-card">
        <div class="ad-card-head">
          <h2 class="ad-card-title">{{ t('parent.accountData.memoryTitle') }}</h2>
          <button
            type="button"
            class="ad-switch"
            data-testid="ad-memory-switch"
            :class="{ 'ad-switch--on': setting?.memory_enabled }"
            :disabled="savingSwitch || loading"
            :aria-pressed="setting?.memory_enabled ?? false"
            :aria-label="t('parent.accountData.memoryTitle')"
            @click="toggleMemory"
          >
            <span class="ad-switch-knob" />
            <span class="ad-switch-text">
              {{ setting?.memory_enabled ? t('parent.accountData.switchOn') : t('parent.accountData.switchOff') }}
            </span>
          </button>
        </div>
        <p class="ad-card-copy">{{ t('parent.accountData.memoryCopy') }}</p>
        <p v-if="setting && !setting.deployment_enabled" class="ad-note" data-testid="ad-memory-master-off">
          {{ t('parent.accountData.masterOffNote') }}
        </p>
        <p v-if="switchError" class="ad-error">{{ switchError }}</p>
      </section>

      <!-- Card 2: delete / export requests -->
      <section class="ad-card" data-testid="ad-requests-card">
        <h2 class="ad-card-title">{{ t('parent.accountData.requestsTitle') }}</h2>
        <p class="ad-card-copy">{{ t('parent.accountData.requestsCopy') }}</p>
        <div class="ad-actions">
          <button
            type="button"
            class="ad-btn ad-btn--primary"
            data-testid="ad-request-export"
            :disabled="submittingType !== null || openTypes.has('export')"
            @click="submitRequest('export')"
          >
            {{ t('parent.accountData.requestExport') }}
          </button>
          <button
            type="button"
            class="ad-btn ad-btn--danger"
            data-testid="ad-request-delete"
            :disabled="submittingType !== null || openTypes.has('delete')"
            @click="submitRequest('delete')"
          >
            {{ t('parent.accountData.requestDelete') }}
          </button>
        </div>
        <p v-if="requestNote" class="ad-note" data-testid="ad-request-note">{{ requestNote }}</p>
        <p v-else-if="requestsError" class="ad-error">{{ requestsError }}</p>

        <div v-if="requests.length" class="ad-history">
          <h3 class="ad-history-title">{{ t('parent.accountData.historyTitle') }}</h3>
          <ul class="ad-list" data-testid="ad-request-list">
            <li v-for="row in requests" :key="row.id" class="ad-list-row">
              <span class="ad-list-type">{{ typeLabel(row.request_type) }}</span>
              <span class="ad-list-status" :class="`ad-list-status--${row.status}`">
                {{ statusLabel(row.status) }}
              </span>
              <span class="ad-list-date">{{ row.requested_at.slice(0, 10) }}</span>
            </li>
          </ul>
        </div>
      </section>

      <!-- Card 3: growth survey entry (WP6.2c P5/Q-4). Hidden entirely while
           the school has no pilot window or the window is closed; the
           questionnaire link only renders when ops configured one. -->
      <section v-if="surveyOpen" class="ad-card" data-testid="ad-survey-card">
        <h2 class="ad-card-title">{{ t('parent.accountData.surveyTitle') }}</h2>
        <p class="ad-card-copy">{{ t('parent.accountData.surveyIntro') }}</p>

        <div
          v-for="kind in (['pre', 'post'] as SurveyKind[])"
          :key="kind"
          class="ad-survey-row"
          :data-testid="`ad-survey-${kind}`"
        >
          <div class="ad-survey-info">
            <span class="ad-survey-kind">{{ t(`parent.accountData.surveyKind_${KIND_KEYS[kind]}`) }}</span>
            <span v-if="survey?.kinds[kind]?.issued" class="ad-survey-issued">
              {{ t('parent.accountData.surveyIssuedAt', { date: (survey?.kinds[kind]?.issued_at ?? '').slice(0, 10) }) }}
            </span>
            <a
              v-if="survey?.window?.[`${kind}test_url` as const]"
              class="ad-survey-link"
              :href="survey?.window?.[`${kind}test_url` as const] ?? '#'"
              target="_blank"
              rel="noopener noreferrer"
            >
              {{ t('parent.accountData.surveyOpenLink', { kind: t(`parent.accountData.surveyKind_${KIND_KEYS[kind]}`) }) }}
            </a>
          </div>
          <button
            type="button"
            class="ad-btn ad-btn--primary"
            :data-testid="`ad-survey-generate-${kind}`"
            :disabled="issuingKind !== null"
            @click="issueCode(kind)"
          >
            {{ survey?.kinds[kind]?.issued ? t('parent.accountData.surveyRegenerate') : t('parent.accountData.surveyGenerate') }}
          </button>
        </div>

        <!-- One-time plaintext reveal: never re-rendered after leaving/regenerating. -->
        <div v-for="(code, kind) in revealedCodes" :key="`reveal-${kind}`" class="ad-survey-reveal" :data-testid="`ad-survey-code-${kind}`">
          <span class="ad-survey-code">{{ code }}</span>
          <button type="button" class="ad-survey-copy" :data-testid="`ad-survey-copy-${kind}`" @click="copyCode(kind)">
            {{ copiedKind === kind ? t('parent.accountData.surveyCopied') : t('parent.accountData.surveyCopy') }}
          </button>
        </div>
        <p class="ad-note">{{ t('parent.accountData.surveyOnceNote') }}</p>
        <p v-if="surveyError" class="ad-error" data-testid="ad-survey-error">{{ surveyError }}</p>
      </section>

      <p v-if="loadError" class="ad-error">{{ loadError }}</p>
    </main>
  </div>
</template>

<style scoped>
/* B12 modern 对齐（UI 对齐 07_WEBSITE）：参考组件语言换肤 —— 页面底
   --color-page，卡片 --radius-card/--shadow-card，按钮胶囊主绿；390 移动
   基准不动，≥1280 页题宋体衬线（d13/d15 处理惯例）；颜色只引用 token。
   功能不动：记忆开关、删除/导出数据请求、成长测评参与码。 */
.account-data-page {
  min-height: 100dvh;
  background: var(--color-page);
}

.ad-main {
  max-width: 720px;
  margin: 0 auto;
  padding: 26px 20px 60px;
  display: grid;
  gap: 14px;
  align-content: start;
  font-family: var(--font-sans);
  box-sizing: border-box;
}

.ad-kicker {
  margin: 0;
  font-size: 12px;
  letter-spacing: 0.08em;
  color: var(--color-secondary);
}

.ad-title {
  margin: 0;
  font-size: var(--text-title);
  font-weight: 600;
  color: var(--color-heading);
}

.ad-sub {
  margin: 0;
  font-size: 13.5px;
  line-height: 1.7;
  color: var(--color-secondary);
}

.ad-card {
  border: 1px solid var(--color-border);
  border-radius: var(--radius-card);
  background: var(--color-card);
  box-shadow: var(--shadow-card);
  padding: 18px 20px;
  display: grid;
  gap: 10px;
}

.ad-card-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}

.ad-card-title {
  margin: 0;
  font-size: 15.5px;
  font-weight: 700;
  color: var(--color-heading);
}

.ad-card-copy {
  margin: 0;
  font-size: 13px;
  line-height: 1.7;
  color: var(--color-secondary);
}

.ad-switch {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  border: 1px solid var(--color-border);
  border-radius: 999px;
  background: var(--color-card);
  padding: 5px 14px 5px 6px;
  cursor: pointer;
  font-family: inherit;
  flex: none;
}

.ad-switch-knob {
  width: 26px;
  height: 26px;
  border-radius: 50%;
  background: var(--color-disabled);
  transition: background 140ms ease;
}

.ad-switch--on .ad-switch-knob {
  background: var(--color-primary);
}

.ad-switch-text {
  font-size: 13px;
  font-weight: 600;
  color: var(--color-body);
}

.ad-switch:disabled {
  opacity: 0.6;
  cursor: not-allowed;
}

.ad-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
}

.ad-btn {
  border-radius: 999px;
  font-family: inherit;
  font-size: 13px;
  font-weight: 600;
  padding: 9px 18px;
  cursor: pointer;
}

.ad-btn--primary {
  border: none;
  background: var(--color-primary);
  color: var(--color-card);
}

.ad-btn--primary:active {
  background: var(--color-primary-active);
}

.ad-btn--danger {
  border: none;
  background: var(--color-urgent);
  color: var(--color-card);
}

.ad-btn--danger:active {
  background: var(--color-urgent-active);
}

.ad-btn:disabled {
  background: var(--color-disabled);
  cursor: not-allowed;
}

.ad-note {
  margin: 0;
  font-size: 12.5px;
  line-height: 1.6;
  color: var(--color-primary);
}

.ad-error {
  margin: 0;
  font-size: 12.5px;
  line-height: 1.6;
  color: var(--color-urgent);
}

.ad-history {
  border-top: 1px solid var(--color-border);
  padding-top: 12px;
  display: grid;
  gap: 8px;
}

.ad-history-title {
  margin: 0;
  font-size: 13px;
  font-weight: 700;
  color: var(--color-heading);
}

.ad-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: grid;
  gap: 6px;
}

.ad-list-row {
  display: flex;
  align-items: center;
  gap: 10px;
  font-size: 12.5px;
  color: var(--color-body);
}

.ad-list-type {
  min-width: 96px;
  font-weight: 600;
}

.ad-list-status--submitted {
  color: var(--color-warn);
}

.ad-list-status--accepted {
  color: var(--color-primary);
}

.ad-list-status--purged {
  color: var(--color-secondary);
}

.ad-list-date {
  margin-left: auto;
  color: var(--color-secondary);
  font-variant-numeric: tabular-nums;
}

.ad-survey-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  border-top: 1px solid var(--color-border);
  padding-top: 10px;
}

.ad-survey-info {
  display: grid;
  gap: 3px;
  font-size: 13px;
  color: var(--color-body);
}

.ad-survey-kind {
  font-weight: 700;
  color: var(--color-heading);
}

.ad-survey-issued {
  font-size: 12px;
  color: var(--color-secondary);
}

.ad-survey-link {
  font-size: 12.5px;
  color: var(--color-primary);
}

.ad-survey-reveal {
  display: flex;
  align-items: center;
  gap: 10px;
  border: 1px dashed var(--color-primary);
  border-radius: 12px;
  padding: 8px 12px;
  font-variant-numeric: tabular-nums;
}

/* 参与码：等宽字体保留给计时数字（约束 4），码面用 sans + 字距呈现。 */
.ad-survey-code {
  font-family: var(--font-sans);
  font-size: 15px;
  font-weight: 700;
  letter-spacing: 0.08em;
  font-variant-numeric: tabular-nums;
  color: var(--color-heading);
  user-select: all;
}

.ad-survey-copy {
  margin-left: auto;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-pill);
  background: var(--color-card);
  padding: 4px 12px;
  font-family: inherit;
  font-size: 12px;
  cursor: pointer;
  color: var(--color-body);
}

/* ---- 桌面（≥1280，AM8 断点纪律）：页题宋体衬线 ---- */
@media (min-width: 1280px) {
  .ad-title {
    font-family: var(--font-serif);
    font-size: 34px;
    font-weight: 700;
  }
}
</style>
