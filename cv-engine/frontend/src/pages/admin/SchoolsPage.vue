<script setup lang="ts">
// Pilot school aggregates (Spec 07 M13) in the Wave 6 workbench shell.
// Numbers only by contract: the backend response carries no phone numbers and
// no conversation content, and this page renders exactly those counters.
// WP6.1 (P11): adds the per-school alert-threshold knob (blank = ops default
// 3), the strictly-above flag, and a one-click CSV export of the same numbers.
import { computed, onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { getAdminToken } from '../../services/adminKnowledge'
import {
  fetchSchoolsSummary,
  fetchSchoolsSummaryCsv,
  setSchoolAlertThreshold,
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

// WP6.1 (P11): per-school threshold drafts (blank = reset to the default 3),
// the save round-trip and the CSV download. `type="number"` inputs hand the
// v-model a real number, so the draft type is string | number.
const thresholdDrafts = ref<Record<string, string | number>>({})
const savingSchool = ref<string | null>(null)
const thresholdNote = ref('')
const thresholdError = ref('')
const exporting = ref(false)

function syncDrafts(): void {
  const drafts: Record<string, string | number> = {}
  for (const entry of rows.value) {
    drafts[entry.school_id] = entry.row.alert_threshold
  }
  thresholdDrafts.value = drafts
}

async function refresh(): Promise<void> {
  loading.value = true
  loadError.value = ''
  try {
    summary.value = await fetchSchoolsSummary()
    syncDrafts()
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

async function saveThreshold(schoolId: string): Promise<void> {
  if (savingSchool.value) return
  thresholdNote.value = ''
  thresholdError.value = ''
  const raw = String(thresholdDrafts.value[schoolId] ?? '').trim()
  let value: number | null
  if (raw === '') {
    value = null // blank resets to the backend default (3)
  } else {
    const parsed = Number(raw)
    if (!Number.isInteger(parsed) || parsed < 1) {
      thresholdError.value = t('admin.schools.thresholdInvalid')
      return
    }
    value = parsed
  }
  savingSchool.value = schoolId
  try {
    const result = await setSchoolAlertThreshold(schoolId, value)
    thresholdNote.value =
      value === null
        ? t('admin.schools.thresholdReset')
        : t('admin.schools.thresholdSaved', { school: schoolId, n: result.effective_threshold })
    await refresh()
  } catch (error) {
    const apiError = error as SafetyApiError
    thresholdError.value = t('admin.schools.thresholdErr', { msg: apiError.message })
  } finally {
    savingSchool.value = null
  }
}

async function exportCsv(): Promise<void> {
  if (exporting.value) return
  exporting.value = true
  try {
    const csv = await fetchSchoolsSummaryCsv()
    const blob = new Blob([csv], { type: 'text/csv;charset=utf-8' })
    const url = URL.createObjectURL(blob)
    const anchor = document.createElement('a')
    anchor.href = url
    anchor.download = 'school-summary.csv'
    anchor.click()
    URL.revokeObjectURL(url)
  } catch (error) {
    const apiError = error as SafetyApiError
    loadError.value = t('admin.schools.errExport', { msg: apiError.message })
  } finally {
    exporting.value = false
  }
}

onMounted(async () => {
  if (getAdminToken()) {
    await refresh()
  }
})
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

      <p class="privacy-note threshold-hint">{{ t('admin.schools.thresholdHint') }}</p>

      <div class="panel-actions">
        <button
          type="button"
          class="ghost-button"
          data-testid="schools-export-csv"
          :disabled="exporting || loading"
          @click="exportCsv"
        >
          {{ exporting ? t('admin.schools.exportingCsv') : t('admin.schools.exportCsv') }}
        </button>
      </div>

      <p v-if="thresholdNote" class="ok-line" data-testid="schools-threshold-note">{{ thresholdNote }}</p>
      <p v-if="thresholdError" class="warn-line" data-testid="schools-threshold-error">{{ thresholdError }}</p>

      <p v-if="loadError" class="warn-line">{{ loadError }}</p>
      <p v-else-if="loading && !summary" class="muted-line">{{ t('u.loading') }}</p>
      <p v-else-if="rows.length === 0" class="muted-line">{{ t('admin.schools.empty') }}</p>

      <div v-else class="table-wrap">
        <table class="summary-table">
          <thead>
            <tr>
              <th scope="col">{{ t('admin.schools.colSchool') }}</th>
              <th v-for="col in COLUMN_KEYS" :key="col.key" scope="col">{{ t(col.label) }}</th>
              <th scope="col">{{ t('admin.schools.colThreshold') }}</th>
              <th scope="col">{{ t('admin.schools.colOverBadge') }}</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="entry in rows" :key="entry.school_id">
              <th scope="row">
                {{ entry.school_id }}
                <span v-if="entry.row.over_threshold" class="over-badge" data-testid="schools-over-badge">
                  {{ t('admin.schools.overBadge') }}
                </span>
              </th>
              <td v-for="col in COLUMN_KEYS" :key="col.key">
                {{ col.key === 'billable_seconds' || col.key === 'manual_topup_seconds'
                  ? `${minutes(entry.row[col.key])} ${t('u.minutes')}`
                  : entry.row[col.key] }}
              </td>
              <td>
                <span class="threshold-cell">
                  <input
                    v-model="thresholdDrafts[entry.school_id]"
                    class="threshold-input"
                    type="number"
                    min="1"
                    :placeholder="t('admin.schools.thresholdPlaceholder')"
                    :aria-label="`${t('admin.schools.colThreshold')} ${entry.school_id}`"
                    :data-testid="`schools-threshold-${entry.school_id}`"
                  >
                  <button
                    type="button"
                    class="ghost-button threshold-save"
                    :disabled="savingSchool === entry.school_id"
                    @click="saveThreshold(entry.school_id)"
                  >
                    {{ savingSchool === entry.school_id
                      ? t('admin.schools.thresholdSaving')
                      : t('admin.schools.thresholdSave') }}
                  </button>
                </span>
              </td>
              <td>
                <span :class="entry.row.over_threshold ? 'over-flag over-flag--hit' : 'over-flag'">
                  {{ entry.row.over_threshold ? t('admin.schools.overBadge') : '—' }}
                </span>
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
  gap: 18px;
}

.page-tabs {
  display: inline-flex;
  gap: 6px;
  border: 1px solid var(--color-admin-border);
  border-radius: 999px;
  background: var(--color-admin-surface);
  padding: 4px;
  justify-self: start;
}

.page-tab {
  border-radius: 999px;
  padding: 7px 18px;
  font-size: 13px;
  color: var(--color-admin-text-secondary);
  text-decoration: none;
}

.page-tab--active {
  background: var(--color-success);
  color: var(--color-admin-surface);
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
  border: 1px solid var(--color-admin-border);
  border-radius: 16px;
  background: var(--color-admin-surface);
  padding: 16px 20px 14px;
  position: relative;
  overflow: hidden;
}

.kpi-card::before {
  content: '';
  position: absolute;
  inset: 0 auto 0 0;
  width: 4px;
  background: var(--color-success);
}

.kpi-card--amber::before {
  background: var(--color-admin-amber);
}

.kpi-card--blue::before {
  background: var(--color-admin-info);
}

.kpi-value {
  font-size: 26px;
  font-weight: 600;
  color: var(--color-admin-heading);
  line-height: 1.15;
}

.kpi-label {
  font-size: 12.5px;
  color: var(--color-admin-text-secondary);
}

.privacy-note {
  margin: 0;
  border: 1px solid var(--color-admin-border);
  border-left-width: 3px;
  border-left-color: var(--color-success);
  border-radius: 12px;
  background: var(--color-admin-surface);
  padding: 10px 14px;
  font-size: 12.5px;
  line-height: 1.7;
  color: var(--color-admin-text-secondary);
}

.panel {
  border: 1px solid var(--color-admin-border);
  border-radius: 16px;
  background: var(--color-admin-surface);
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
  color: var(--color-admin-heading);
}

.panel-sub {
  margin: 4px 0 0;
  font-size: 12px;
  color: var(--color-admin-text-muted);
}

.table-wrap {
  margin-top: 10px;
  border: 1px solid var(--color-admin-border-soft);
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
  border-bottom: 1px solid var(--color-admin-row-line);
  padding: 10px 14px;
  text-align: right;
  white-space: nowrap;
}

.summary-table thead th {
  font-family: 'Azeret Mono', ui-monospace, monospace;
  font-size: 10.5px;
  letter-spacing: 0.06em;
  text-transform: uppercase;
  color: var(--color-admin-text-secondary);
  font-weight: 500;
  background: var(--color-admin-thead-bg);
}

.summary-table tbody th {
  text-align: left;
  color: var(--color-admin-heading);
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
  color: var(--color-admin-danger);
}

.muted-line {
  margin: 8px 0 0;
  font-size: 12.5px;
  color: var(--color-admin-text-muted);
}

.ghost-button {
  border: 1px solid var(--color-admin-border);
  border-radius: 999px;
  background: var(--color-admin-surface);
  padding: 8px 14px;
  font-size: 12px;
  font-family: inherit;
  color: var(--color-admin-btn-text);
  cursor: pointer;
}

.ghost-button:disabled {
  opacity: 0.5;
}

.threshold-hint {
  margin-top: 10px;
}

.panel-actions {
  display: flex;
  justify-content: flex-end;
  margin-top: 10px;
}

.ok-line {
  margin: 10px 0 0;
  font-size: 12.5px;
  line-height: 1.7;
  color: var(--color-success);
}

.over-badge {
  display: inline-block;
  margin-left: 8px;
  border-radius: 999px;
  background: var(--color-admin-amber);
  color: var(--color-admin-surface);
  font-size: 10.5px;
  font-weight: 600;
  padding: 2px 8px;
  vertical-align: 1px;
}

.threshold-cell {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}

.threshold-input {
  width: 76px;
  border: 1px solid var(--color-admin-border);
  border-radius: 10px;
  background: var(--color-admin-surface);
  padding: 6px 8px;
  font-size: 12.5px;
  font-family: inherit;
  color: var(--color-admin-heading);
  text-align: right;
}

.threshold-input:focus {
  outline: none;
  border-color: var(--color-success);
}

.threshold-save {
  padding: 6px 12px;
}

.over-flag {
  color: var(--color-admin-text-muted);
}

.over-flag--hit {
  color: var(--color-admin-amber);
  font-weight: 600;
}
</style>
