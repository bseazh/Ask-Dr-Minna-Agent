<script setup lang="ts">
// Parent billing desk (Spec 07 M12): upload a transfer screenshot with the
// claimed minutes, then watch each proof move through pending/approved/rejected.
// The money amount is never computed here — only ops approval credits minutes.
import { computed, onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import {
  fetchMyBilling,
  uploadPaymentProof,
  type MyBilling,
  type PaymentProof,
  type ProofStatus,
  type SafetyApiError,
} from '../../services/safetyAdmin'

const { locale } = useI18n()
const zh = computed(() => locale.value.startsWith('zh'))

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
  zh.value
    ? { pending: '待核实', approved: '已入账', rejected: '未通过' }[status]
    : { pending: 'In review', approved: 'Credited', rejected: 'Not accepted' }[status]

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
      apiError.status === 401
        ? zh.value
          ? '登录状态已失效，请重新登录后再查看。'
          : 'Your session expired. Please sign in again.'
        : zh.value
          ? '暂时无法获取计费信息，请稍后重试。'
          : 'Billing details are unavailable right now. Please try again later.'
  } finally {
    loading.value = false
  }
}

async function onSubmit(): Promise<void> {
  const parsedMinutes = Number.parseInt(minutes.value, 10)
  if (uploading.value) return
  if (!file.value) {
    uploadError.value = zh.value ? '请选择转账凭证截图。' : 'Please choose a screenshot of the transfer.'
    return
  }
  if (!Number.isFinite(parsedMinutes) || parsedMinutes <= 0) {
    uploadError.value = zh.value ? '请填写有效的申请分钟数。' : 'Please enter a valid number of minutes.'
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
    uploadMessage.value = zh.value
      ? `凭证已提交（${proof.requested_minutes} 分钟），等待后台核实后才会入账。`
      : `Proof submitted for ${proof.requested_minutes} minutes. Minutes are credited only after ops verification.`
    file.value = null
    note.value = ''
    const input = document.getElementById('proof-file-input') as HTMLInputElement | null
    if (input) input.value = ''
    await reload()
  } catch (error) {
    const apiError = error as SafetyApiError
    uploadError.value =
      apiError.code === 'INVALID_REQUESTED_SECONDS' || apiError.code === 'REQUESTED_SECONDS_REQUIRED'
        ? zh.value ? '申请分钟数超出可接受范围。' : 'The requested minutes are out of range.'
        : zh.value
          ? '上传没有完成，请稍后重试。'
          : 'The upload did not complete. Please try again later.'
  } finally {
    uploading.value = false
  }
}

function proofRows(proofs: PaymentProof[] | undefined): PaymentProof[] {
  return proofs ?? []
}
</script>

<template>
  <main class="parent-page">
    <p class="page-mark">Dr Minna · {{ zh ? '我的时长' : 'My minutes' }}</p>
    <h1 class="page-title">{{ zh ? '付费核实' : 'Billing verification' }}</h1>

    <p v-if="loading" class="muted-line">{{ zh ? '加载中…' : 'Loading…' }}</p>
    <p v-else-if="loadError" class="warn-line">{{ loadError }}</p>

    <template v-else>
      <section class="balance-card">
        <p class="balance-label">{{ zh ? '当前可用面对面时长' : 'Remaining face-to-face minutes' }}</p>
        <p class="balance-value">
          {{ Math.floor((billing?.balance_seconds ?? 0) / 60) }}
          <span class="balance-unit">{{ zh ? '分钟' : 'min' }}</span>
        </p>
        <p class="balance-note">
          {{ zh
            ? '新转账需要后台人工核实，核实通过后才会加入上面的余额。'
            : 'New transfers are verified by the team first; minutes appear above only after approval.' }}
        </p>
      </section>

      <section class="upload-block">
        <h2 class="block-title">{{ zh ? '提交转账凭证' : 'Submit a transfer proof' }}</h2>
        <label class="field">
          <span class="field-label">{{ zh ? '凭证截图' : 'Proof screenshot' }}</span>
          <input
            id="proof-file-input"
            type="file"
            accept="image/*"
            class="file-input"
            @change="onFileChange"
          />
        </label>
        <label class="field">
          <span class="field-label">{{ zh ? '申请分钟数' : 'Requested minutes' }}</span>
          <input v-model="minutes" type="number" min="1" class="text-input" />
        </label>
        <label class="field">
          <span class="field-label">{{ zh ? '说明（选填）' : 'Note (optional)' }}</span>
          <textarea v-model="note" rows="2" class="text-input" />
        </label>
        <button type="button" class="primary-button" :disabled="uploading" @click="onSubmit">
          {{ uploading ? (zh ? '提交中…' : 'Submitting…') : zh ? '提交凭证' : 'Submit proof' }}
        </button>
        <p v-if="uploadMessage" class="ok-line">{{ uploadMessage }}</p>
        <p v-if="uploadError" class="warn-line">{{ uploadError }}</p>
      </section>

      <section class="list-block">
        <div class="list-head">
          <h2 class="block-title">{{ zh ? '我的凭证' : 'My proofs' }}</h2>
          <button type="button" class="ghost-button" :disabled="loading" @click="reload">
            {{ zh ? '刷新' : 'Refresh' }}
          </button>
        </div>
        <p v-if="proofRows(billing?.proofs).length === 0" class="muted-line">
          {{ zh ? '还没有提交过凭证。' : 'No proof submitted yet.' }}
        </p>
        <ul v-else class="proof-list">
          <li v-for="proof in proofRows(billing?.proofs)" :key="proof.id" class="proof-row">
            <div class="proof-line">
              <span class="proof-minutes">{{ proof.requested_minutes }} {{ zh ? '分钟' : 'min' }}</span>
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
