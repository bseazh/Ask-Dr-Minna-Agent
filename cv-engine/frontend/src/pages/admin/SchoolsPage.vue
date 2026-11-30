<script setup lang="ts">
// Pilot school aggregates (Spec 07 M13). Numbers only by contract: the backend
// response carries no phone numbers and no conversation content, and this page
// renders exactly those counters.
import { computed, onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { adminLogin, clearAdminToken, getAdminToken, type AdminApiError, type AdminRole } from '../../services/adminKnowledge'
import {
  fetchSchoolsSummary,
  type SchoolSummaryRow,
  type SafetyApiError,
  type SchoolsSummary,
} from '../../services/safetyAdmin'

const { t } = useI18n()

const ROLES: AdminRole[] = ['ops', 'reviewer']

const signedIn = ref(false)
const phone = ref('')
const otp = ref('123456')
const role = ref<AdminRole>('ops')
const signingIn = ref(false)
const loginError = ref('')

const summary = ref<SchoolsSummary | null>(null)
const loading = ref(false)
const loadError = ref('')

const rows = computed<{ school_id: string; row: SchoolSummaryRow }[]>(() => {
  const schools = summary.value?.schools ?? {}
  return Object.keys(schools)
    .sort()
    .map(school_id => ({ school_id, row: schools[school_id] }))
})

const COLUMN_KEYS: { key: keyof SchoolSummaryRow; label: string }[] = [
  { key: 'parent_count', label: 'admin.schools.colParents' },
  { key: 'session_count', label: 'admin.schools.colSessions' },
  { key: 'billable_seconds', label: 'admin.schools.colBillable' },
  { key: 'manual_topup_seconds', label: 'admin.schools.colTopupSeconds' },
  { key: 'manual_topup_count', label: 'admin.schools.colTopupCount' },
  { key: 'open_alert_count', label: 'admin.schools.colOpenAlerts' },
]

const minutes = (seconds: number): number => Math.round(seconds / 60)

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
  summary.value = null
}

async function refresh(): Promise<void> {
  loading.value = true
  loadError.value = ''
  try {
    summary.value = await fetchSchoolsSummary()
  } catch (error) {
    const apiError = error as SafetyApiError
    loadError.value =
      apiError.status === 401
        ? t('u.sessionExpired')
        : t('admin.schools.errLoad', { msg: apiError.message })
  } finally {
    loading.value = false
  }
}
</script>

<template>
  <main class="desk-page">
    <header class="desk-header">
      <div>
        <p class="desk-mark">Dr Minna · {{ t('admin.schools.deskMark') }}</p>
        <h1 class="desk-title">{{ t('admin.schools.title') }}</h1>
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
        {{ signingIn ? t('admin.alerts.signingIn') : t('admin.schools.viewSummary') }}
      </button>
    </section>

    <template v-else>
      <p class="privacy-note">
        {{ t('admin.schools.privacyNote') }}
      </p>

      <div class="toolbar">
        <span class="toolbar-note">
          {{ summary ? `${t('admin.schools.generatedAt')} ${summary.generated_at.slice(11, 19)} UTC` : '' }}
        </span>
        <button type="button" class="ghost-button" :disabled="loading" @click="refresh">
          {{ t('u.refresh') }}
        </button>
      </div>

      <p v-if="loadError" class="warn-line">{{ loadError }}</p>
      <p v-else-if="rows.length === 0" class="muted-line">{{ t('admin.schools.empty') }}</p>

      <div v-else class="table-wrap">
        <table class="summary-table">
          <thead>
            <tr>
              <th scope="col">{{ t('admin.schools.colSchool') }}</th>
              <th v-for="col in COLUMN_KEYS" :key="col.key" scope="col">{{ t(col.label) }}</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="entry in rows" :key="entry.school_id">
              <th scope="row">{{ entry.school_id }}</th>
              <td v-for="col in COLUMN_KEYS" :key="col.key">{{ entry.row[col.key] }}</td>
            </tr>
          </tbody>
        </table>
      </div>

      <section v-if="rows.length > 0" class="card-list">
        <article v-for="entry in rows" :key="`card-${entry.school_id}`" class="school-card">
          <h2 class="school-name">{{ entry.school_id }}</h2>
          <dl class="school-metrics">
            <div v-for="col in COLUMN_KEYS" :key="col.key" class="metric">
              <dt>{{ t(col.label) }}</dt>
              <dd>
                {{ col.key === 'billable_seconds' || col.key === 'manual_topup_seconds'
                  ? `${minutes(entry.row[col.key])} ${t('u.minutes')}`
                  : entry.row[col.key] }}
              </dd>
            </div>
          </dl>
        </article>
      </section>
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

.privacy-note {
  margin: 0 0 12px;
  border: 1px solid #dfe5d9;
  border-left-width: 3px;
  border-left-color: #3d5d49;
  border-radius: 12px;
  background: #fffdf5;
  padding: 10px 12px;
  font-size: 12px;
  line-height: 1.7;
  color: #6b7a6f;
}

.toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 12px;
}

.toolbar-note {
  font-family: 'Azeret Mono', ui-monospace, monospace;
  font-size: 11px;
  color: #7d8b80;
}

.table-wrap {
  overflow-x: auto;
  border: 1px solid #dfe5d9;
  border-radius: 14px;
  background: #fffdf5;
}

.summary-table {
  width: 100%;
  min-width: 560px;
  border-collapse: collapse;
  font-size: 12px;
}

.summary-table th,
.summary-table td {
  border-bottom: 1px solid #eef0e6;
  padding: 8px 10px;
  text-align: right;
  white-space: nowrap;
}

.summary-table thead th {
  font-family: 'Azeret Mono', ui-monospace, monospace;
  font-size: 10px;
  letter-spacing: 0.06em;
  text-transform: uppercase;
  color: #6b7a6f;
  font-weight: 500;
}

.summary-table tbody th {
  text-align: left;
  color: #294d39;
  font-weight: 600;
}

.summary-table tbody tr:last-child th,
.summary-table tbody tr:last-child td {
  border-bottom: none;
}

.card-list {
  margin-top: 16px;
  display: grid;
  gap: 10px;
}

.school-card {
  border: 1px solid #dfe5d9;
  border-radius: 16px;
  background: #fffdf5;
  padding: 14px 16px;
}

.school-name {
  margin: 0;
  font-size: 16px;
  font-weight: 600;
  color: #294d39;
}

.school-metrics {
  margin: 10px 0 0;
  display: grid;
  gap: 6px;
}

.metric {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 8px;
}

.metric dt {
  font-size: 12px;
  color: #6b7a6f;
}

.metric dd {
  margin: 0;
  font-family: 'Azeret Mono', ui-monospace, monospace;
  font-size: 13px;
  color: #294d39;
}

.muted-line,
.warn-line {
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

.primary-button {
  width: 100%;
  border: none;
  border-radius: 999px;
  padding: 12px 16px;
  font-size: 14px;
  font-family: inherit;
  color: #fffdf5;
  background: #3d5d49;
  cursor: pointer;
}

.primary-button:disabled {
  opacity: 0.55;
}
</style>
