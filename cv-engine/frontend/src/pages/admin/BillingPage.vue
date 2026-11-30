<script setup lang="ts">
// Ops billing desk (Spec 07 M12): verify submitted transfer proofs. Approving
// credits the ledger atomically server-side; a duplicate decision answers 409
// and this page answers with a calm line instead of an error wall.
import { onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { adminLogin, clearAdminToken, getAdminToken, type AdminApiError, type AdminRole } from '../../services/adminKnowledge'
import {
  fetchAllProofs,
  verifyPaymentProof,
  type PaymentProof,
  type ProofList,
  type ProofStatus,
  type SafetyApiError,
  type VerifyResult,
} from '../../services/safetyAdmin'

const { t } = useI18n()

const ROLES: AdminRole[] = ['ops', 'reviewer']

const signedIn = ref(false)
const phone = ref('')
const otp = ref('123456')
const role = ref<AdminRole>('ops')
const signingIn = ref(false)
const loginError = ref('')

const proofs = ref<PaymentProof[]>([])
const loading = ref(false)
const loadError = ref('')
const actingId = ref('')
const rejectDrafts = ref<Record<string, string>>({})
const actionMessage = ref('')
const actionError = ref('')

const statusLabel = (status: ProofStatus): string =>
  ({
    pending: t('admin.billing.statusPending'),
    approved: t('admin.billing.statusApproved'),
    rejected: t('admin.billing.statusRejected'),
  })[status]

onMounted(async () => {
  if (getAdminToken()) {
    signedIn.value = true
    await refresh()
  }
})

async function onLogin(): Promise<void> {
  if (signingIn.value) return
  signingIn.value = true
  loginError.value = ''
  try {
    await adminLogin(phone.value.trim(), otp.value.trim(), role.value)
    signedIn.value = true
    await refresh()
  } catch (error) {
    const apiError = error as AdminApiError
    loginError.value =
      apiError.code === 'INVALID_OTP'
        ? t('admin.alerts.errInvalidOtp')
        : t('admin.alerts.errLogin', { msg: apiError.message })
  } finally {
    signingIn.value = false
  }
}

function signOut(): void {
  clearAdminToken()
  signedIn.value = false
  proofs.value = []
}

async function refresh(): Promise<void> {
  loading.value = true
  loadError.value = ''
  try {
    const list: ProofList = await fetchAllProofs()
    proofs.value = list.proofs
  } catch (error) {
    const apiError = error as SafetyApiError
    loadError.value =
      apiError.status === 401
        ? t('u.sessionExpired')
        : t('admin.billing.errLoad', { msg: apiError.message })
  } finally {
    loading.value = false
  }
}

async function decide(proof: PaymentProof, approved: boolean): Promise<void> {
  if (actingId.value) return
  actingId.value = proof.id
  actionError.value = ''
  actionMessage.value = ''
  try {
    const reason = (rejectDrafts.value[proof.id] ?? '').trim()
    const result: VerifyResult = await verifyPaymentProof(proof.id, approved, reason)
    actionMessage.value =
      result.status === 'approved'
        ? t('admin.billing.approvedMsg', { credited: result.credited_seconds ?? 0, balance: result.new_balance_seconds ?? 0 })
        : t('admin.billing.rejectedMsg')
    await refresh()
  } catch (error) {
    const apiError = error as SafetyApiError
    if (apiError.status === 409) {
      // A teammate already processed this proof: say so gently, nothing broke.
      actionMessage.value = t('admin.billing.alreadyDone')
      await refresh()
      return
    }
    if (apiError.status === 403) {
      actionError.value = t('admin.billing.errForbidden')
      return
    }
    actionError.value = t('admin.alerts.errAction', { msg: apiError.message })
  } finally {
    actingId.value = ''
  }
}
</script>

<template>
  <main class="desk-page">
    <header class="desk-header">
      <div>
        <p class="desk-mark">Dr Minna · {{ t('admin.billing.deskMark') }}</p>
        <h1 class="desk-title">{{ t('admin.billing.title') }}</h1>
      </div>
      <button v-if="signedIn" type="button" class="ghost-button" @click="signOut">
        {{ t('admin.alerts.signOut') }}
      </button>
    </header>

    <section v-if="!signedIn" class="card">
      <h2 class="card-title">{{ t('admin.billing.signInTitle') }}</h2>
      <label class="field">
        <span class="field-label">{{ t('u.phone') }}</span>
        <input v-model="phone" type="tel" class="text-input" placeholder="+8613800000000" />
      </label>
      <label class="field">
        <span class="field-label">{{ t('u.otpCode') }}</span>
        <input v-model="otp" type="text" class="text-input" />
      </label>
      <label class="field">
        <span class="field-label">{{ t('u.role') }}</span>
        <select v-model="role" class="text-input">
          <option v-for="item in ROLES" :key="item" :value="item">{{ item }}</option>
        </select>
      </label>
      <p v-if="loginError" class="warn-line">{{ loginError }}</p>
      <button type="button" class="primary-button" :disabled="signingIn || !phone.trim()" @click="onLogin">
        {{ signingIn ? t('admin.alerts.signingIn') : t('admin.billing.enterDesk') }}
      </button>
    </section>

    <template v-else>
      <div class="toolbar">
        <span class="toolbar-note">{{ t('admin.billing.toolbarNote') }}</span>
        <button type="button" class="ghost-button" :disabled="loading" @click="refresh">
          {{ t('u.refresh') }}
        </button>
      </div>

      <p v-if="loadError" class="warn-line">{{ loadError }}</p>
      <p v-else-if="proofs.length === 0" class="muted-line">
        {{ t('admin.billing.empty') }}
      </p>

      <ul v-else class="proof-list">
        <li v-for="proof in proofs" :key="proof.id" class="proof-card">
          <div class="proof-top">
            <span class="proof-minutes">{{ proof.requested_minutes }} {{ t('u.minutes') }}</span>
            <span class="status-pill" :class="`status-pill--${proof.status}`">{{ statusLabel(proof.status) }}</span>
          </div>
          <p class="proof-meta">
            {{ proof.school_id }} · {{ proof.created_at?.slice(5, 16).replace('T', ' ') }}
          </p>
          <p class="proof-meta mono">{{ t('admin.alerts.ref') }} {{ proof.id }}</p>
          <p class="proof-meta mono">
            {{ t('admin.billing.checksum') }} {{ proof.checksum_sha256 ? proof.checksum_sha256.slice(0, 12) : '—' }}
          </p>

          <template v-if="proof.status === 'pending'">
            <label class="field">
              <span class="field-label">{{ t('admin.billing.rejectReasonLabel') }}</span>
              <input v-model="rejectDrafts[proof.id]" type="text" class="text-input" />
            </label>
            <div class="proof-actions">
              <button
                type="button"
                class="primary-button"
                :disabled="actingId === proof.id"
                @click="decide(proof, true)"
              >
                {{ t('admin.billing.approve') }}
              </button>
              <button
                type="button"
                class="ghost-button"
                :disabled="actingId === proof.id"
                @click="decide(proof, false)"
              >
                {{ t('admin.billing.reject') }}
              </button>
            </div>
          </template>
          <p v-else-if="proof.reviewed_at" class="proof-meta">
            {{ t('admin.billing.reviewedAt') }} {{ proof.reviewed_at.slice(5, 16).replace('T', ' ') }}
          </p>
        </li>
      </ul>

      <p v-if="actionMessage" class="ok-line">{{ actionMessage }}</p>
      <p v-if="actionError" class="warn-line">{{ actionError }}</p>
    </template>
  </main>
</template>

<style scoped>
.desk-page {
  max-width: 375px;
  margin: 0 auto;
  min-height: 100vh;
  padding: 20px 16px 32px;
  background: #f7f6ee;
  color: #2b4b3a;
  font-family: 'Noto Serif SC', 'Songti SC', serif;
  box-sizing: border-box;
}

.desk-header {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 16px;
}

.desk-mark {
  margin: 0 0 8px;
  font-family: 'Azeret Mono', ui-monospace, monospace;
  font-size: 11px;
  letter-spacing: 0.18em;
  text-transform: uppercase;
  color: #7d8b80;
}

.desk-title {
  margin: 0;
  font-size: 24px;
  font-weight: 600;
  color: #294d39;
}

.card {
  border: 1px solid #dfe5d9;
  border-radius: 16px;
  background: #fffdf5;
  padding: 16px;
}

.card-title {
  margin: 0 0 12px;
  font-size: 16px;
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

.toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 12px;
}

.toolbar-note {
  font-size: 11px;
  color: #7d8b80;
}

.proof-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: grid;
  gap: 10px;
}

.proof-card {
  border: 1px solid #dfe5d9;
  border-radius: 16px;
  background: #fffdf5;
  padding: 14px 16px;
}

.proof-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.proof-minutes {
  font-size: 16px;
  font-weight: 600;
  color: #294d39;
}

.proof-meta {
  margin: 8px 0 0;
  font-size: 12px;
  color: #6b7a6f;
}

.proof-meta.mono,
.mono {
  font-family: 'Azeret Mono', ui-monospace, monospace;
  font-size: 11px;
  word-break: break-all;
}

.proof-actions {
  display: flex;
  gap: 10px;
  margin-top: 12px;
}

.primary-button {
  flex: 1;
  border: none;
  border-radius: 999px;
  padding: 11px 16px;
  font-size: 14px;
  font-family: inherit;
  color: #fffdf5;
  background: #3d5d49;
  cursor: pointer;
}

.primary-button:disabled {
  opacity: 0.55;
}

.ghost-button {
  border: 1px solid #dfe5d9;
  border-radius: 999px;
  background: #fffdf5;
  padding: 8px 14px;
  font-size: 12px;
  font-family: inherit;
  color: #3d5d49;
  cursor: pointer;
}

.ghost-button:disabled {
  opacity: 0.5;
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

.muted-line,
.warn-line,
.ok-line {
  margin: 10px 0 0;
  font-size: 12px;
  line-height: 1.7;
}

.muted-line {
  color: #7d8b80;
}

.warn-line {
  color: #a4553f;
}

.ok-line {
  color: #3d6b4f;
}
</style>
