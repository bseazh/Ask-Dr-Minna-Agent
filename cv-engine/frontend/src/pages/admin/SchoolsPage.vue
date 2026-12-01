<script setup lang="ts">
// Pilot school aggregates (Spec 07 M13) in the Wave 6 workbench shell.
// Numbers only by contract: the backend response carries no phone numbers and
// no conversation content, and this page renders exactly those counters.
import { computed, onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { getAdminToken } from '../../services/adminKnowledge'
import {
  fetchSchoolsSummary,
  type SchoolSummaryRow,
  type SafetyApiError,
  type SchoolsSummary,
} from '../../services/safetyAdmin'

const { t } = useI18n()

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

const totals = computed(() => {
  const list = rows.value
  const sum = (key: keyof SchoolSummaryRow): number =>
    list.reduce((acc, entry) => acc + Number(entry.row[key] ?? 0), 0)
  return {
    parents: sum('parent_count'),
    sessions: sum('session_count'),
    billableMinutes: Math.round(sum('billable_seconds') / 60),
    openAlerts: sum('open_alert_count'),
  }
})

const minutes = (seconds: number): number => Math.round(seconds / 60)

onMounted(async () => {
  if (getAdminToken()) {
    await refresh()
  }
})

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
  <div class="schools-page">
    <nav class="page-tabs" :aria-label="t('admin.workbench.navBilling')">
      <router-link to="/admin/billing" class="page-tab">{{ t('admin.billing.tabProofs') }}</router-link>
      <router-link to="/admin/schools" class="page-tab page-tab--active">{{ t('admin.schools.title') }}</router-link>
    </nav>

    <section class="kpi-row">
      <article class="kpi-card">
        <span class="kpi-value">{{ totals.parents }}</span>
        <span class="kpi-label">{{ t('admin.schools.kpiParents') }}</span>
      </article>
      <article class="kpi-card kpi-card--amber">
        <span class="kpi-value">{{ totals.sessions }}</span>
        <span class="kpi-label">{{ t('admin.schools.kpiSessions') }}</span>
      </article>
      <article class="kpi-card kpi-card--blue">
        <span class="kpi-value">{{ totals.billableMinutes }}</span>
        <span class="kpi-label">{{ t('admin.schools.kpiBillable') }}</span>
      </article>
    </section>

    <p class="privacy-note">
      {{ t('admin.schools.privacyNote') }}
    </p>

    <section class="panel">
      <div class="panel-head">
        <div>
          <h2 class="panel-title">{{ t('admin.schools.title') }}</h2>
          <p v-if="summary" class="panel-sub">
            {{ t('admin.schools.generatedAt') }} {{ summary.generated_at.slice(11, 19) }} UTC
          </p>
        </div>
        <button type="button" class="ghost-button" :disabled="loading" @click="refresh">
          {{ t('u.refresh') }}
        </button>
      </div>

      <p v-if="loadError" class="warn-line">{{ loadError }}</p>
      <p v-else-if="loading && !summary" class="muted-line">{{ t('u.loading') }}</p>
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
              <td v-for="col in COLUMN_KEYS" :key="col.key">
                {{ col.key === 'billable_seconds' || col.key === 'manual_topup_seconds'
                  ? `${minutes(entry.row[col.key])} ${t('u.minutes')}`
                  : entry.row[col.key] }}
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>
  </div>
</template>

<style scoped>
.schools-page {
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

.kpi-card--blue::before {
  background: #40618e;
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

.privacy-note {
  margin: 0;
  border: 1px solid #dfe5d9;
  border-left-width: 3px;
  border-left-color: #2d6a4f;
  border-radius: 12px;
  background: #fffdf5;
  padding: 10px 14px;
  font-size: 12.5px;
  line-height: 1.7;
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

.summary-table {
  width: 100%;
  min-width: 760px;
  border-collapse: collapse;
  font-size: 13px;
}

.summary-table th,
.summary-table td {
  border-bottom: 1px solid #eceee0;
  padding: 10px 14px;
  text-align: right;
  white-space: nowrap;
}

.summary-table thead th {
  font-family: 'Azeret Mono', ui-monospace, monospace;
  font-size: 10.5px;
  letter-spacing: 0.06em;
  text-transform: uppercase;
  color: #6b7a6f;
  font-weight: 500;
  background: #f4f6ec;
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
</style>
