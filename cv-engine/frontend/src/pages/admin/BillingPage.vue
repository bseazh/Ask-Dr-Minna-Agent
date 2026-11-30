<script setup lang="ts">
// Ops billing desk (Spec 07 M12): verify submitted transfer proofs. Approving
// credits the ledger atomically server-side; a duplicate decision answers 409
// and this page answers with a calm line instead of an error wall.
import { computed, onMounted, ref } from 'vue'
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

const { locale } = useI18n()
const zh = computed(() => locale.value.startsWith('zh'))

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
  zh.value
    ? { pending: '待核实', approved: '已入账', rejected: '已驳回' }[status]
    : { pending: 'Pending', approved: 'Approved', rejected: 'Rejected' }[status]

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
        ? zh.value ? '验证码无效（开发环境固定 123456）。' : 'Invalid code (dev environment uses 123456).'
        : zh.value ? `登录失败：${apiError.message}` : `Sign-in failed: ${apiError.message}`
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
        ? zh.value ? '登录状态已失效，请重新登录。' : 'Session expired, please sign in again.'
        : zh.value ? `凭证列表加载失败：${apiError.message}` : `Failed to load proofs: ${apiError.message}`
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
        ? zh.value
          ? `已批准入账 ${result.credited_seconds ?? 0} 秒，家长当前余额 ${result.new_balance_seconds ?? 0} 秒。`
          : `Approved ${result.credited_seconds ?? 0} s; parent balance is now ${result.new_balance_seconds ?? 0} s.`
        : zh.value
          ? '已驳回，该凭证未入账。'
          : 'Rejected; no minutes were credited.'
    await refresh()
  } catch (error) {
    const apiError = error as SafetyApiError
    if (apiError.status === 409) {
      // A teammate already processed this proof: say so gently, nothing broke.
      actionMessage.value = zh.value
        ? '这张凭证已经处理过了，没有重复入账。'
        : 'This proof was already processed; nothing was credited twice.'
      await refresh()
      return
    }
    if (apiError.status === 403) {
      actionError.value = zh.value
        ? '只有 ops 角色可以核实凭证。'
        : 'Only the ops role can verify proofs.'
      return
    }
    actionError.value = zh.value ? `操作失败：${apiError.message}` : `Action failed: ${apiError.message}`
  } finally {
    actingId.value = ''
  }
}
</script>

<template>
  <main class="desk-page">
    <header class="desk-header">
      <div>
        <p class="desk-mark">Dr Minna · {{ zh ? '付费核实台' : 'Billing desk' }}</p>
        <h1 class="desk-title">{{ zh ? '付费凭证核实' : 'Payment proofs' }}</h1>
      </div>
      <button v-if="signedIn" type="button" class="ghost-button" @click="signOut">
        {{ zh ? '退出' : 'Sign out' }}
      </button>
    </header>

    <section v-if="!signedIn" class="card">
      <h2 class="card-title">{{ zh ? '运营登录' : 'Ops sign-in' }}</h2>
      <label class="field">
        <span class="field-label">{{ zh ? '手机号' : 'Phone' }}</span>
        <input v-model="phone" type="tel" class="text-input" placeholder="+8613800000000" />
      </label>
      <label class="field">
        <span class="field-label">{{ zh ? '验证码' : 'OTP code' }}</span>
        <input v-model="otp" type="text" class="text-input" />
      </label>
      <label class="field">
        <span class="field-label">{{ zh ? '角色' : 'Role' }}</span>
        <select v-model="role" class="text-input">
          <option v-for="item in ROLES" :key="item" :value="item">{{ item }}</option>
        </select>
      </label>
      <p v-if="loginError" class="warn-line">{{ loginError }}</p>
      <button type="button" class="primary-button" :disabled="signingIn || !phone.trim()" @click="onLogin">
        {{ signingIn ? (zh ? '登录中…' : 'Signing in…') : zh ? '进入核实台' : 'Enter the desk' }}
      </button>
    </section>

    <template v-else>
      <div class="toolbar">
        <span class="toolbar-note">{{ zh ? '金额由人工核实，系统不自动计费' : 'Amounts are verified by people, never auto-charged' }}</span>
        <button type="button" class="ghost-button" :disabled="loading" @click="refresh">
          {{ zh ? '刷新' : 'Refresh' }}
        </button>
      </div>

      <p v-if="loadError" class="warn-line">{{ loadError }}</p>
      <p v-else-if="proofs.length === 0" class="muted-line">
        {{ zh ? '还没有家长提交凭证。' : 'No proofs submitted yet.' }}
      </p>

      <ul v-else class="proof-list">
        <li v-for="proof in proofs" :key="proof.id" class="proof-card">
          <div class="proof-top">
            <span class="proof-minutes">{{ proof.requested_minutes }} {{ zh ? '分钟' : 'min' }}</span>
            <span class="status-pill" :class="`status-pill--${proof.status}`">{{ statusLabel(proof.status) }}</span>
          </div>
          <p class="proof-meta">
            {{ proof.school_id }} · {{ proof.created_at?.slice(5, 16).replace('T', ' ') }}
          </p>
          <p class="proof-meta mono">{{ zh ? '编号' : 'Ref' }} {{ proof.id }}</p>
          <p class="proof-meta mono">
            {{ zh ? '文件校验' : 'Checksum' }} {{ proof.checksum_sha256 ? proof.checksum_sha256.slice(0, 12) : '—' }}
          </p>

          <template v-if="proof.status === 'pending'">
            <label class="field">
              <span class="field-label">{{ zh ? '驳回原因（仅驳回时填写）' : 'Rejection reason (reject only)' }}</span>
              <input v-model="rejectDrafts[proof.id]" type="text" class="text-input" />
            </label>
            <div class="proof-actions">
              <button
                type="button"
                class="primary-button"
                :disabled="actingId === proof.id"
                @click="decide(proof, true)"
              >
                {{ zh ? '批准入账' : 'Approve' }}
              </button>
              <button
                type="button"
                class="ghost-button"
                :disabled="actingId === proof.id"
                @click="decide(proof, false)"
              >
                {{ zh ? '驳回' : 'Reject' }}
              </button>
            </div>
          </template>
          <p v-else-if="proof.reviewed_at" class="proof-meta">
            {{ zh ? '处理时间' : 'Reviewed' }} {{ proof.reviewed_at.slice(5, 16).replace('T', ' ') }}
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
