<script setup lang="ts">
// WP6.2c (P10/Q-12): ops evaluation-data desk. One row per school with the
// aggregate counters of the session流水 — parent/session counts, billable
// seconds, alerts and distinct survey participants. Conversation content and
// parent identifiers never appear here or in the CSV export (which is
// de-identified and writes an `eval_data_export` audit line server-side).
import { onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { getAdminToken } from '../../services/adminKnowledge'
import {
  fetchEvalData,
  fetchEvalDataCsv,
  type SafetyApiError,
  type SchoolEvalRow,
} from '../../services/safetyAdmin'

const { t } = useI18n()

const rows = ref<SchoolEvalRow[]>([])
const loading = ref(false)
const loadError = ref('')
const exporting = ref(false)
const exportNote = ref('')
const exportError = ref('')

const sortedRows = ref<SchoolEvalRow[]>([])

function sortRows(): void {
  sortedRows.value = [...rows.value].sort((a, b) => a.school_id.localeCompare(b.school_id))
}

async function refresh(): Promise<void> {
  loading.value = true
  loadError.value = ''
  try {
    const data = await fetchEvalData()
    rows.value = data.schools
    sortRows()
  } catch (error) {
    const apiError = error as SafetyApiError
    loadError.value =
      apiError.status === 401
        ? t('u.sessionExpired')
        : t('admin.evalData.errLoad', { msg: apiError.message })
  } finally {
    loading.value = false
  }
}

async function downloadCsv(): Promise<void> {
  if (exporting.value) return // in-flight guard: a second click must not fire a second export
  exporting.value = true
  exportError.value = ''
  exportNote.value = ''
  try {
    const csv = await fetchEvalDataCsv()
    const blob = new Blob([csv], { type: 'text/csv;charset=utf-8' })
    const url = URL.createObjectURL(blob)
    const link = document.createElement('a')
    link.href = url
    link.download = 'eval-data.csv'
    link.click()
    URL.revokeObjectURL(url)
    exportNote.value = t('admin.evalData.exportDone')
  } catch (error) {
    const apiError = error as SafetyApiError
    exportError.value =
      apiError.status === 401 ? t('u.sessionExpired') : t('admin.evalData.exportFailed')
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
  <div class="eval-page">
    <section class="panel">
      <div class="panel-head">
        <div>
          <h2 class="panel-title">{{ t('admin.evalData.title') }}</h2>
          <p class="panel-sub">{{ t('admin.evalData.subtitle') }}</p>
        </div>
        <div class="panel-actions">
          <button type="button" class="ghost-button" :disabled="loading" @click="refresh">
            {{ t('u.refresh') }}
          </button>
          <button
            type="button"
            class="primary-button"
            data-testid="eval-export"
            :disabled="loading || exporting"
            @click="downloadCsv"
          >
            {{ t('admin.evalData.export') }}
          </button>
        </div>
      </div>

      <p class="privacy-note">{{ t('admin.evalData.privacyNote') }}</p>

      <p v-if="exportNote" class="ok-line" data-testid="eval-note">{{ exportNote }}</p>
      <p v-if="exportError" class="warn-line" data-testid="eval-export-error">{{ exportError }}</p>

      <p v-if="loadError" class="warn-line">{{ loadError }}</p>
      <p v-else-if="loading && sortedRows.length === 0" class="muted-line">{{ t('u.loading') }}</p>
      <p v-else-if="sortedRows.length === 0" class="muted-line">{{ t('admin.evalData.empty') }}</p>

      <div v-else class="table-scroll">
        <table class="eval-table" data-testid="eval-table">
          <thead>
            <tr>
              <th>{{ t('admin.evalData.colSchool') }}</th>
              <th class="num">{{ t('admin.evalData.colParents') }}</th>
              <th class="num">{{ t('admin.evalData.colSessions') }}</th>
              <th class="num">{{ t('admin.evalData.colBillable') }}</th>
              <th class="num">{{ t('admin.evalData.colAlerts') }}</th>
              <th class="num">{{ t('admin.evalData.colSurvey') }}</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="row in sortedRows" :key="row.school_id" :data-testid="`eval-row-${row.school_id}`">
              <td>
                <span class="school-name">{{ row.school_name || row.school_id }}</span>
                <span class="school-id">{{ row.school_id }}</span>
              </td>
              <td class="num">{{ row.parent_count }}</td>
              <td class="num">{{ row.session_count }}</td>
              <td class="num">{{ row.billable_seconds }}</td>
              <td class="num">{{ row.alert_count }}</td>
              <td class="num">{{ row.survey_participants }}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>
  </div>
</template>

<style scoped>
.eval-page {
  display: grid;
  gap: 16px;
}

.panel {
  border: 1px solid var(--color-border);
  border-radius: 16px;
  background: var(--color-card);
  padding: 18px 20px;
  display: grid;
  gap: 12px;
}

.panel-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 14px;
  flex-wrap: wrap;
}

.panel-title {
  margin: 0;
  font-size: 17px;
  font-weight: 700;
  color: var(--color-heading);
}

.panel-sub {
  margin: 4px 0 0;
  font-size: 13px;
  color: var(--color-secondary);
}

.panel-actions {
  display: flex;
  gap: 8px;
}

.privacy-note {
  margin: 0;
  font-size: 12.5px;
  line-height: 1.6;
  color: var(--color-secondary);
}

.ok-line {
  margin: 0;
  font-size: 12.5px;
  color: var(--color-primary);
}

.warn-line,
.muted-line {
  margin: 0;
  font-size: 12.5px;
}

.warn-line {
  color: var(--color-urgent);
}

.muted-line {
  color: var(--color-secondary);
}

.table-scroll {
  overflow-x: auto;
}

.eval-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 13px;
  min-width: 720px;
}

.eval-table th,
.eval-table td {
  border-bottom: 1px solid var(--color-border);
  padding: 9px 12px;
  text-align: left;
  color: var(--color-body);
}

.eval-table th {
  font-size: 12px;
  font-weight: 700;
  color: var(--color-secondary);
  white-space: nowrap;
}

.eval-table .num {
  text-align: right;
  font-variant-numeric: tabular-nums;
}

.school-name {
  display: block;
  font-weight: 600;
  color: var(--color-heading);
}

.school-id {
  display: block;
  font-size: 11.5px;
  color: var(--color-secondary);
}

.ghost-button,
.primary-button {
  border-radius: 999px;
  font-family: inherit;
  font-size: 13px;
  font-weight: 600;
  padding: 8px 16px;
  cursor: pointer;
}

.ghost-button {
  border: 1px solid var(--color-border);
  background: var(--color-card);
  color: var(--color-body);
}

.primary-button {
  border: none;
  background: var(--color-primary);
  color: var(--color-card);
}

.ghost-button:disabled,
.primary-button:disabled {
  opacity: 0.6;
  cursor: not-allowed;
}
</style>
