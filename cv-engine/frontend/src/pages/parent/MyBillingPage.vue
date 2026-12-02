<script setup lang="ts">
// Parent billing desk (Spec 07 M12): upload a transfer screenshot with the
// claimed minutes, then watch each proof move through pending/approved/rejected.
// The money amount is never computed here — only ops approval credits minutes.
import { onMounted, ref } from 'vue'
import ParentHeader from '../../components/parent/ParentHeader.vue'
import { useI18n } from 'vue-i18n'
import {
  fetchMyBilling,
  uploadPaymentProof,
  type MyBilling,
  type PaymentProof,
  type ProofStatus,
  type SafetyApiError,
} from '../../services/safetyAdmin'

const { t } = useI18n()

const billing = ref<MyBilling | null>(null)
const loading = ref(true)
const loadError = ref('')

const file = ref<File | null>(null)
const minutes = ref<string>('30')
const note = ref('')
const uploading = ref(false)
const uploadMessage = ref('')
const uploadError = ref('')

const statusLabel = (status: ProofStatus): string =>
  ({
    pending: t('parent.billing.statusPending'),
    approved: t('parent.billing.statusApproved'),
    rejected: t('parent.billing.statusRejected'),
  })[status]

function onFileChange(event: Event): void {
  const input = event.target as HTMLInputElement
  file.value = input.files?.[0] ?? null
}

onMounted(async () => {
  await reload()
})

async function reload(): Promise<void> {
  loading.value = true
  loadError.value = ''
  try {
    billing.value = await fetchMyBilling()
  } catch (error) {
    const apiError = error as SafetyApiError
    loadError.value =
      apiError.status === 401 ? t('u.sessionExpired') : t('parent.billing.loadFailed')
  } finally {
    loading.value = false
  }
}

async function onSubmit(): Promise<void> {
  const parsedMinutes = Number.parseInt(minutes.value, 10)
  if (uploading.value) return
  if (!file.value) {
    uploadError.value = t('parent.billing.chooseProof')
    return
  }
  if (!Number.isFinite(parsedMinutes) || parsedMinutes <= 0) {
    uploadError.value = t('parent.billing.minutesInvalid')
    return
  }
  uploading.value = true
  uploadError.value = ''
  uploadMessage.value = ''
  try {
    const proof = await uploadPaymentProof({
      file: file.value,
      requestedMinutes: parsedMinutes,
      note: note.value.trim(),
    })
    uploadMessage.value = t('parent.billing.submitted', { n: proof.requested_minutes })
    file.value = null
    note.value = ''
    const input = document.getElementById('proof-file-input') as HTMLInputElement | null
    if (input) input.value = ''
    await reload()
  } catch (error) {
    const apiError = error as SafetyApiError
    uploadError.value =
      apiError.code === 'INVALID_REQUESTED_SECONDS' || apiError.code === 'REQUESTED_SECONDS_REQUIRED'
        ? t('parent.billing.minutesOutOfRange')
        : t('parent.billing.uploadFailed')
  } finally {
    uploading.value = false
  }
}

function proofRows(proofs: PaymentProof[] | undefined): PaymentProof[] {
  return proofs ?? []
}
</script>

<template>
  <ParentHeader />
  <main class="parent-page">
    <p class="page-mark">Dr Minna · {{ t('parent.billing.kicker') }}</p>
    <h1 class="page-title">{{ t('parent.billing.title') }}</h1>

    <p v-if="loading" class="muted-line">{{ t('u.loading') }}</p>
    <p v-else-if="loadError" class="warn-line">{{ loadError }}</p>

    <template v-else>
      <section class="balance-card">
        <p class="balance-label">{{ t('parent.billing.balanceLabel') }}</p>
        <p class="balance-value">
          {{ Math.floor((billing?.balance_seconds ?? 0) / 60) }}
          <span class="balance-unit">{{ t('u.minutes') }}</span>
        </p>
        <p class="balance-note">{{ t('parent.billing.balanceNote') }}</p>
      </section>

      <section class="upload-block">
        <h2 class="block-title">{{ t('parent.billing.uploadTitle') }}</h2>
        <label class="field">
          <span class="field-label">{{ t('parent.billing.proofLabel') }}</span>
          <input
            id="proof-file-input"
            type="file"
            accept="image/*"
            class="file-input"
            @change="onFileChange"
          />
        </label>
        <label class="field">
          <span class="field-label">{{ t('parent.billing.minutesLabel') }}</span>
          <input v-model="minutes" type="number" min="1" class="text-input" />
        </label>
        <label class="field">
          <span class="field-label">{{ t('parent.billing.noteLabel') }}</span>
          <textarea v-model="note" rows="2" class="text-input" />
        </label>
        <button type="button" class="primary-button" :disabled="uploading" @click="onSubmit">
          {{ uploading ? t('u.submitting') : t('parent.billing.submit') }}
        </button>
        <p v-if="uploadMessage" class="ok-line">{{ uploadMessage }}</p>
        <p v-if="uploadError" class="warn-line">{{ uploadError }}</p>
      </section>

      <section class="list-block">
        <div class="list-head">
          <h2 class="block-title">{{ t('parent.billing.proofsTitle') }}</h2>
          <button type="button" class="ghost-button" :disabled="loading" @click="reload">
            {{ t('u.refresh') }}
          </button>
        </div>
        <p v-if="proofRows(billing?.proofs).length === 0" class="muted-line">
          {{ t('parent.billing.proofsEmpty') }}
        </p>
        <ul v-else class="proof-list">
          <li v-for="proof in proofRows(billing?.proofs)" :key="proof.id" class="proof-row">
            <div class="proof-line">
              <span class="proof-minutes">{{ proof.requested_minutes }} {{ t('u.minutes') }}</span>
              <span class="status-pill" :class="`status-pill--${proof.status}`">{{ statusLabel(proof.status) }}</span>
            </div>
            <p class="proof-meta">{{ proof.created_at?.slice(0, 16).replace('T', ' ') }}</p>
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

.balance-card {
  border: 1px solid #dfe5d9;
  border-radius: 16px;
  background: #fffdf5;
  padding: 16px;
}

.balance-label {
  margin: 0;
  font-size: 12px;
  color: #6b7a6f;
}

.balance-value {
  margin: 6px 0 0;
  font-size: 34px;
  font-weight: 600;
  color: #294d39;
}

.balance-unit {
  margin-left: 4px;
  font-size: 14px;
  font-weight: 400;
  color: #6b7a6f;
}

.balance-note {
  margin: 10px 0 0;
  font-size: 12px;
  line-height: 1.7;
  color: #7d8b80;
}

.upload-block,
.list-block {
  margin-top: 22px;
}

.block-title {
  margin: 0 0 10px;
  font-size: 17px;
  font-weight: 600;
  color: #294d39;
}

.field {
  display: block;
  margin-bottom: 12px;
}

.field-label {
  display: block;
  margin-bottom: 4px;
  font-size: 13px;
  color: #6b7a6f;
}

.file-input,
.text-input {
  width: 100%;
  border: 1px solid #dfe5d9;
  border-radius: 12px;
  background: #fffdf5;
  padding: 10px 12px;
  font-size: 14px;
  font-family: inherit;
  color: #2b4b3a;
  box-sizing: border-box;
}

.primary-button {
  width: 100%;
  border: none;
  border-radius: 999px;
  padding: 13px 16px;
  font-size: 15px;
  font-family: inherit;
  color: #fffdf5;
  background: #3d5d49;
  cursor: pointer;
}

.primary-button:disabled {
  opacity: 0.55;
}

.list-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.proof-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: grid;
  gap: 8px;
}

.proof-row {
  border: 1px solid #dfe5d9;
  border-radius: 14px;
  background: #fffdf5;
  padding: 12px 14px;
}

.proof-line {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.proof-minutes {
  font-size: 15px;
  color: #294d39;
}

.proof-meta {
  margin: 6px 0 0;
  font-family: 'Azeret Mono', ui-monospace, monospace;
  font-size: 11px;
  color: #7d8b80;
}

.status-pill {
  border-radius: 999px;
  padding: 3px 10px;
  font-size: 12px;
}

.status-pill--pending {
  background: #f1eee0;
  color: #7a6f4e;
}

.status-pill--approved {
  background: #e6efe4;
  color: #3d6b4f;
}

.status-pill--rejected {
  background: #f5e7e0;
  color: #a4553f;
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

.ok-line {
  margin: 10px 0 0;
  font-size: 12px;
  line-height: 1.7;
  color: #3d6b4f;
}

.ghost-button {
  border: 1px solid #dfe5d9;
  border-radius: 999px;
  background: #fffdf5;
  padding: 6px 14px;
  font-size: 12px;
  font-family: inherit;
  color: #3d5d49;
  cursor: pointer;
}

.ghost-button:disabled {
  opacity: 0.5;
}
</style>
