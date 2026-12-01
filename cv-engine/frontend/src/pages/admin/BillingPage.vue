<script setup lang="ts">
// Ops billing desk (Spec 07 M12) in the Wave 6 workbench shell: verify
// submitted transfer proofs at full width with KPI cards and a wide table.
// Approving credits the ledger atomically server-side; a duplicate decision
// answers 409 and this page answers with a calm line instead of an error wall.
import { computed, onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { getAdminToken } from '../../services/adminKnowledge'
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

const proofs = ref<PaymentProof[]>([])
const loading = ref(false)
const loadError = ref('')
const actingId = ref('')
const rejectDrafts = ref<Record<string, string>>({})
const actionMessage = ref('')
const actionError = ref('')

const counts = computed(() => {
  const pending = proofs.value.filter(proof => proof.status === 'pending')
  const approved = proofs.value.filter(proof => proof.status === 'approved')
  const rejected = proofs.value.filter(proof => proof.status === 'rejected')
  return {
    pending: pending.length,
    approved: approved.length,
    rejected: rejected.length,
    pendingMinutes: pending.reduce((sum, proof) => sum + proof.requested_minutes, 0),
  }
})

const statusLabel = (status: ProofStatus): string =>
  ({
    pending: t('admin.billing.statusPending'),
    approved: t('admin.billing.statusApproved'),
    rejected: t('admin.billing.statusRejected'),
  })[status]

onMounted(async () => {
  if (getAdminToken()) {
    await refresh()
  }
})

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

function timeLabel(proof: PaymentProof): string {
  return proof.created_at?.slice(5, 16).replace('T', ' ') ?? '—'
}
</script>

<template>
  <div class="billing-page">
    <nav class="page-tabs" :aria-label="t('admin.workbench.navBilling')">
      <router-link to="/admin/billing" class="page-tab page-tab--active">{{ t('admin.billing.tabProofs') }}</router-link>
      <router-link to="/admin/schools" class="page-tab">{{ t('admin.schools.title') }}</router-link>
    </nav>

    <section class="kpi-row">
      <article class="kpi-card kpi-card--amber">
        <span class="kpi-value">{{ counts.pending }}</span>
        <span class="kpi-label">{{ t('admin.billing.kpiPending', { minutes: counts.pendingMinutes }) }}</span>
      </article>
      <article class="kpi-card kpi-card--green">
        <span class="kpi-value">{{ counts.approved }}</span>
        <span class="kpi-label">{{ t('admin.billing.kpiApproved') }}</span>
      </article>
      <article class="kpi-card kpi-card--red">
        <span class="kpi-value">{{ counts.rejected }}</span>
        <span class="kpi-label">{{ t('admin.billing.kpiRejected') }}</span>
      </article>
    </section>

    <section class="panel">
      <div class="panel-head">
        <div>
          <h2 class="panel-title">{{ t('admin.billing.title') }}</h2>
          <p class="panel-sub">{{ t('admin.billing.toolbarNote') }}</p>
        </div>
        <button type="button" class="ghost-button" :disabled="loading" @click="refresh">
          {{ t('u.refresh') }}
        </button>
      </div>

      <p v-if="loadError" class="warn-line">{{ loadError }}</p>
      <p v-else-if="loading && proofs.length === 0" class="muted-line">{{ t('u.loading') }}</p>
      <p v-else-if="proofs.length === 0" class="muted-line">
        {{ t('admin.billing.empty') }}
      </p>

      <div v-else class="table-wrap">
        <table class="proofs-table">
          <thead>
            <tr>
              <th scope="col">{{ t('admin.alerts.colTime') }}</th>
              <th scope="col">{{ t('admin.billing.colMinutes') }}</th>
              <th scope="col">{{ t('admin.alerts.colSchool') }}</th>
              <th scope="col">{{ t('admin.billing.checksum') }}</th>
              <th scope="col">{{ t('admin.alerts.colStatus') }}</th>
              <th scope="col">{{ t('admin.billing.colDecide') }}</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="proof in proofs" :key="proof.id">
              <td class="mono-cell">
                {{ timeLabel(proof) }}
                <span class="ref-line">{{ t('admin.alerts.ref') }} {{ proof.id }}</span>
              </td>
              <td class="minutes-cell">{{ proof.requested_minutes }} {{ t('u.minutes') }}</td>
              <td>{{ proof.school_id }}</td>
              <td class="mono-cell checksum">{{ proof.checksum_sha256 ? proof.checksum_sha256.slice(0, 12) : '—' }}</td>
              <td><span class="status-pill" :class="`status-pill--${proof.status}`">{{ statusLabel(proof.status) }}</span></td>
              <td class="decide-cell">
                <template v-if="proof.status === 'pending'">
                  <input
                    v-model="rejectDrafts[proof.id]"
                    type="text"
                    class="note-input"
                    :placeholder="t('admin.billing.rejectReasonLabel')"
                    :aria-label="t('admin.billing.rejectReasonLabel')"
                  />
                  <button type="button" class="primary-button" :disabled="actingId === proof.id" @click="decide(proof, true)">
                    {{ t('admin.billing.approve') }}
                  </button>
                  <button type="button" class="ghost-button" :disabled="actingId === proof.id" @click="decide(proof, false)">
                    {{ t('admin.billing.reject') }}
                  </button>
                </template>
                <span v-else-if="proof.reviewed_at" class="mono-cell">
                  {{ t('admin.billing.reviewedAt') }} {{ proof.reviewed_at.slice(5, 16).replace('T', ' ') }}
                </span>
              </td>
            </tr>
          </tbody>
        </table>
      </div>

      <p v-if="actionMessage" class="ok-line">{{ actionMessage }}</p>
      <p v-if="actionError" class="warn-line">{{ actionError }}</p>
    </section>
  </div>
</template>

<style scoped>
.billing-page {
  display: grid;
  gap: 16px;
}

.page-tabs {
  display: inline-flex;
  gap: 6px;
  border: 1px solid #dfe5d9;
  border-radius: 999px;
  background: #fffdf5;
  padding: 4px;
  justify-self: start;
}

.page-tab {
  border-radius: 999px;
  padding: 7px 18px;
  font-size: 13px;
  color: #6b7a6f;
  text-decoration: none;
}

.page-tab--active {
  background: #2d6a4f;
  color: #fffdf5;
  font-weight: 600;
}

.kpi-row {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 14px;
}

.kpi-card {
  display: grid;
  gap: 4px;
  border: 1px solid #dfe5d9;
  border-radius: 16px;
  background: #fffdf5;
  padding: 16px 20px 14px;
  position: relative;
  overflow: hidden;
}

.kpi-card::before {
  content: '';
  position: absolute;
  inset: 0 auto 0 0;
  width: 4px;
  background: #2d6a4f;
}

.kpi-card--amber::before {
  background: #c98a2d;
}

.kpi-card--green::before {
  background: #40618e;
}

.kpi-card--red::before {
  background: #b0532f;
}

.kpi-value {
  font-size: 26px;
  font-weight: 600;
  color: #294d39;
  line-height: 1.15;
}

.kpi-label {
  font-size: 12.5px;
  color: #6b7a6f;
}

.panel {
  border: 1px solid #dfe5d9;
  border-radius: 16px;
  background: #fffdf5;
  padding: 20px 22px;
}

.panel-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 8px;
}

.panel-title {
  margin: 0;
  font-size: 15px;
  font-weight: 600;
  color: #294d39;
}

.panel-sub {
  margin: 4px 0 0;
  font-size: 12px;
  color: #7d8b80;
}

.table-wrap {
  margin-top: 10px;
  border: 1px solid #e2e8dd;
  border-radius: 14px;
  overflow-x: auto;
}

.proofs-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 13px;
  min-width: 900px;
}

.proofs-table th,
.proofs-table td {
  border-bottom: 1px solid #eceee0;
  padding: 11px 14px;
  text-align: left;
  vertical-align: middle;
}

.proofs-table thead th {
  font-family: 'Azeret Mono', ui-monospace, monospace;
  font-size: 10.5px;
  letter-spacing: 0.08em;
  text-transform: uppercase;
  color: #6b7a6f;
  font-weight: 500;
  background: #f4f6ec;
  white-space: nowrap;
}

.proofs-table tbody tr:last-child td {
  border-bottom: none;
}

.proofs-table tbody tr:hover {
  background: #fafbf3;
}

.mono-cell {
  font-family: 'Azeret Mono', ui-monospace, monospace;
  font-size: 11.5px;
  color: #6b7a6f;
  white-space: nowrap;
}

.ref-line {
  display: block;
  margin-top: 2px;
  word-break: break-all;
  white-space: normal;
}

.minutes-cell {
  font-size: 15px;
  font-weight: 600;
  color: #294d39;
  white-space: nowrap;
}

.checksum {
  word-break: break-all;
  white-space: normal;
}

.status-pill {
  display: inline-block;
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

.decide-cell {
  min-width: 380px;
}

.decide-cell .primary-button,
.decide-cell .ghost-button {
  margin-right: 8px;
}

.note-input {
  width: 210px;
  border: 1px solid #dfe5d9;
  border-radius: 10px;
  background: #fafbf6;
  padding: 8px 10px;
  font-family: inherit;
  font-size: 12.5px;
  color: #294d39;
  margin-right: 8px;
  box-sizing: border-box;
  outline: none;
}

.note-input:focus {
  border-color: #2d6a4f;
}

.primary-button {
  border: none;
  border-radius: 999px;
  padding: 8px 16px;
  font-size: 12.5px;
  font-family: inherit;
  font-weight: 600;
  color: #fffdf5;
  background: #2d6a4f;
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

.warn-line {
  margin: 12px 0 0;
  font-size: 12.5px;
  line-height: 1.7;
  color: #a4553f;
}

.muted-line {
  margin: 8px 0 0;
  font-size: 12.5px;
  color: #7d8b80;
}

.ok-line {
  margin: 12px 0 0;
  font-size: 12.5px;
  color: #3d6b4f;
}
</style>
