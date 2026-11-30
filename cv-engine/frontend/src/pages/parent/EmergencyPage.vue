<script setup lang="ts">
// Emergency help panel (Spec 07 M10). Shows the reviewed copy and the local
// hotlines first; the report button only files an alert for the on-call desk.
// Redline: nothing on this page can claim that staff have been notified — the
// honest state line below stays until a real operator picks the alert up.
import { onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import {
  fetchEmergencyResources,
  triggerEmergency,
  type EmergencyResources,
  type SafetyApiError,
} from '../../services/safetyAdmin'

const { t } = useI18n()

const resources = ref<EmergencyResources | null>(null)
const loading = ref(true)
const loadError = ref('')

const confirming = ref(false)
const submitting = ref(false)
const submittedAlertId = ref('')
const submitError = ref('')

const reasonCode = 'self_harm_or_abuse'

onMounted(async () => {
  try {
    resources.value = await fetchEmergencyResources()
  } catch (error) {
    const apiError = error as SafetyApiError
    loadError.value =
      apiError?.status === 0 ? t('u.netOffline') : t('parent.emergency.resLoadFailed')
  } finally {
    loading.value = false
  }
})

function onReportPress(): void {
  if (submitting.value) return
  if (!confirming.value) {
    confirming.value = true
    return
  }
  void submitReport()
}

async function submitReport(): Promise<void> {
  submitting.value = true
  submitError.value = ''
  try {
    const result = await triggerEmergency(undefined, reasonCode)
    submittedAlertId.value = result.alert_id
    confirming.value = false
  } catch (error) {
    const apiError = error as SafetyApiError
    submitError.value =
      apiError.code === 'CONSENT_REQUIRED'
        ? t('parent.emergency.errConsent')
        : t('parent.emergency.errReport')
  } finally {
    submitting.value = false
  }
}
</script>

<template>
  <main class="parent-page">
    <p class="page-mark">Dr Minna · {{ t('parent.emergency.kicker') }}</p>
    <h1 class="page-title">{{ t('parent.emergency.title') }}</h1>

    <p v-if="loading" class="muted-line">{{ t('u.loading') }}</p>
    <p v-else-if="loadError" class="warn-line">{{ loadError }}</p>

    <section class="copy-card">
      <p class="copy-text">{{ resources?.emergency_copy_zh }}</p>
    </section>

    <section class="hotline-block">
      <h2 class="block-title">{{ t('parent.emergency.callNow') }}</h2>
      <div class="hotline-list">
        <a
          v-for="line in resources?.hotlines ?? []"
          :key="`${line.region}-${line.number}`"
          class="hotline-button"
          :href="`tel:${line.tel}`"
        >
          <span class="hotline-number">{{ line.number }}</span>
          <span class="hotline-meta">{{ line.region }} · {{ line.name }}</span>
        </a>
      </div>
      <p class="muted-line">{{ t('parent.emergency.hotlineNote') }}</p>
    </section>

    <section class="report-block">
      <h2 class="block-title">{{ t('parent.emergency.reportTitle') }}</h2>
      <p class="block-copy">{{ t('parent.emergency.reportCopy') }}</p>

      <template v-if="!submittedAlertId">
        <button
          type="button"
          class="report-button"
          :class="{ 'report-button--confirm': confirming }"
          :disabled="submitting"
          @click="onReportPress"
        >
          {{
            submitting
              ? t('parent.emergency.reporting')
              : confirming
                ? t('parent.emergency.reportConfirm')
                : t('parent.emergency.reportBtn')
          }}
        </button>
        <p v-if="confirming" class="muted-line">
          {{ t('parent.emergency.confirmHint') }}
        </p>
        <p v-if="submitError" class="warn-line">{{ submitError }}</p>
      </template>

      <template v-else>
        <div class="state-card">
          <p class="state-line">{{ t('parent.emergency.queuedLine') }}</p>
          <p class="state-meta">{{ t('parent.emergency.reportRef') }}: {{ submittedAlertId }}</p>
          <p class="state-meta">{{ t('parent.emergency.queuedMeta') }}</p>
        </div>
        <button type="button" class="ghost-button" @click="submittedAlertId = ''">
          {{ t('parent.emergency.reportAgain') }}
        </button>
      </template>
    </section>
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

.page-mark {
  margin: 0 0 12px;
  font-family: 'Azeret Mono', ui-monospace, monospace;
  font-size: 11px;
  letter-spacing: 0.18em;
  text-transform: uppercase;
  color: #7d8b80;
}

.page-title {
  margin: 0 0 14px;
  font-size: 24px;
  font-weight: 600;
  color: #294d39;
}

.copy-card {
  border: 1px solid #dfe5d9;
  border-left-width: 3px;
  border-left-color: #b4573e;
  border-radius: 14px;
  background: #fffdf5;
  padding: 14px 16px;
}

.copy-text {
  margin: 0;
  font-size: 15px;
  line-height: 1.8;
  color: #294d39;
}

.block-title {
  margin: 0 0 8px;
  font-size: 17px;
  font-weight: 600;
  color: #294d39;
}

.block-copy {
  margin: 0 0 10px;
  font-size: 13px;
  line-height: 1.7;
  color: #6b7a6f;
}

.hotline-block,
.report-block {
  margin-top: 22px;
}

.hotline-list {
  display: grid;
  gap: 10px;
}

.hotline-button {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  border: 1px solid #dfe5d9;
  border-radius: 16px;
  background: #fffdf5;
  padding: 14px 16px;
  text-decoration: none;
  color: #294d39;
}

.hotline-button:active {
  background: #eef2e8;
}

.hotline-number {
  font-family: 'Azeret Mono', ui-monospace, monospace;
  font-size: 26px;
  font-weight: 600;
  color: #3d5d49;
}

.hotline-meta {
  font-size: 12px;
  color: #6b7a6f;
  text-align: right;
}

.muted-line {
  margin: 10px 0 0;
  font-size: 12px;
  line-height: 1.7;
  color: #7d8b80;
}

.warn-line {
  margin: 10px 0 0;
  font-size: 12px;
  line-height: 1.7;
  color: #a4553f;
}

.report-button {
  width: 100%;
  border: none;
  border-radius: 999px;
  padding: 14px 16px;
  font-size: 16px;
  font-family: inherit;
  color: #fffdf5;
  background: #b4573e;
  cursor: pointer;
}

.report-button--confirm {
  background: #96422d;
}

.report-button:disabled {
  opacity: 0.55;
}

.state-card {
  border: 1px solid #dfe5d9;
  border-radius: 14px;
  background: #eef2e8;
  padding: 14px 16px;
}

.state-line {
  margin: 0;
  font-size: 14px;
  line-height: 1.8;
  color: #294d39;
}

.state-meta {
  margin: 8px 0 0;
  font-family: 'Azeret Mono', ui-monospace, monospace;
  font-size: 11px;
  color: #6b7a6f;
  word-break: break-all;
}

.ghost-button {
  margin-top: 14px;
  width: 100%;
  border: 1px solid #dfe5d9;
  border-radius: 999px;
  background: #fffdf5;
  padding: 10px 16px;
  font-size: 14px;
  font-family: inherit;
  color: #3d5d49;
  cursor: pointer;
}
</style>
