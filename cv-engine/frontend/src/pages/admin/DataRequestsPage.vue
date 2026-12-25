<script setup lang="ts">
// F14 / C-3 (Task 11): the ops data-requests worklist. Parents submit
// delete/export requests; ops accepts them here and — for deletes — executes
// the hard purge through an explicit second-confirmation dialog. ONLY the
// dialog's confirm button sends `confirm: true`; the server refuses anything
// else with 409 CONFIRM_REQUIRED before touching data.
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import {
  acceptDataRequest,
  executeDataRequest,
  exportDataRequest,
  listDataRequests,
  type DataRequestRow,
} from '../../services/adminRequests'
import { getAdminToken, type AdminApiError } from '../../services/adminKnowledge'

const { t } = useI18n()

const rows = ref<DataRequestRow[]>([])
const loading = ref(false)
const listError = ref('')
const filterStatus = ref('')

// Action result note (accept / execute / export) — one element, two tones.
const note = ref('')
const noteOk = ref(true)
const actingId = ref('')

// The second-confirmation dialog (C-3): which accepted delete is pending.
const pendingRow = ref<DataRequestRow | null>(null)
const confirmBusy = ref(false)

const summary = computed(() => {
  const pending = rows.value.filter(row => row.status === 'submitted').length
  const accepted = rows.value.filter(row => row.status === 'accepted').length
  return { pending, accepted }
})

const visibleRows = computed(() =>
  filterStatus.value ? rows.value.filter(row => row.status === filterStatus.value) : rows.value,
)

function statusLabel(row: DataRequestRow): string {
  if (row.status === 'submitted') return t('admin.requests.statusSubmitted')
  if (row.status === 'accepted') return t('admin.requests.statusAccepted')
  // purged delete requests leave a deleted account behind (C-3 tombstone);
  // a purged anything-else reads as plain completed.
  if (row.status === 'purged') {
    return row.request_type === 'delete'
      ? t('admin.requests.statusDeleted')
      : t('admin.requests.statusCompleted')
  }
  return row.status
}

function statusClass(row: DataRequestRow): string {
  if (row.status === 'submitted') return 'tag--amber'
  if (row.status === 'accepted') return 'tag--blue'
  if (row.status === 'purged') return row.request_type === 'delete' ? 'tag--red' : 'tag--grey'
  return 'tag--grey'
}

function typeLabel(row: DataRequestRow): string {
  return row.request_type === 'export'
    ? t('admin.requests.typeExport')
    : t('admin.requests.typeDelete')
}

function setNote(message: string, ok: boolean): void {
  note.value = message
  noteOk.value = ok
}

onMounted(() => {
  document.addEventListener('keydown', onKeydown)
  if (getAdminToken()) void refresh()
})

onUnmounted(() => {
  document.removeEventListener('keydown', onKeydown)
})

function onKeydown(event: KeyboardEvent): void {
  if (event.key === 'Escape') closeDialog()
}

async function refresh(): Promise<void> {
  if (loading.value) return
  loading.value = true
  listError.value = ''
  try {
    const list = await listDataRequests()
    rows.value = list.requests
  } catch (error) {
    const apiError = error as AdminApiError
    if (apiError.status === 401) {
      listError.value = t('u.sessionExpired')
    } else if (apiError.status === 403) {
      listError.value = t('admin.requests.errForbidden')
    } else {
      listError.value = t('admin.requests.errList', { msg: apiError.message })
    }
  } finally {
    loading.value = false
  }
}

async function act(id: string, action: () => Promise<unknown>, okMessage: string): Promise<void> {
  if (actingId.value) return
  actingId.value = id
  setNote('', true)
  try {
    await action()
    setNote(okMessage, true)
    await refresh()
  } catch (error) {
    const apiError = error as AdminApiError
    if (apiError.status === 403) {
      setNote(t('admin.requests.errForbidden'), false)
    } else if (apiError.status === 401) {
      setNote(t('u.sessionExpired'), false)
    } else {
      setNote(t('admin.requests.errAction', { msg: apiError.message }), false)
    }
  } finally {
    actingId.value = ''
  }
}

async function acceptRequest(row: DataRequestRow): Promise<void> {
  await act(row.id, () => acceptDataRequest(row.id), t('admin.requests.acceptedOk'))
}

// The row button only OPENS the dialog — the execute call happens solely from
// the dialog's confirm button (single path to `confirm: true`).
function openExecuteDialog(row: DataRequestRow): void {
  pendingRow.value = row
}

function closeDialog(): void {
  if (confirmBusy.value) return
  pendingRow.value = null
}

async function confirmExecute(): Promise<void> {
  const row = pendingRow.value
  if (!row || confirmBusy.value) return
  confirmBusy.value = true
  setNote('', true)
  try {
    const result = await executeDataRequest(row.id, true)
    setNote(t('admin.requests.executedOk', { n: result.proof_files_removed }), true)
    pendingRow.value = null
    await refresh()
  } catch (error) {
    const apiError = error as AdminApiError
    if (apiError.status === 403) {
      setNote(t('admin.requests.errForbidden'), false)
    } else if (apiError.status === 401) {
      setNote(t('u.sessionExpired'), false)
    } else {
      setNote(t('admin.requests.errAction', { msg: apiError.message }), false)
    }
  } finally {
    confirmBusy.value = false
  }
}

async function downloadExport(row: DataRequestRow): Promise<void> {
  await act(row.id, async () => {
    const payload = await exportDataRequest(row.id)
    // The endpoint answers a structured JSON copy; hand it to the browser as
    // a file so "download export" downloads.
    const blob = new Blob([JSON.stringify(payload, null, 2)], { type: 'application/json' })
    const url = URL.createObjectURL(blob)
    const link = document.createElement('a')
    link.href = url
    link.download = `export-${row.user_id}-${row.id}.json`
    document.body.appendChild(link)
    link.click()
    link.remove()
    URL.revokeObjectURL(url)
  }, t('admin.requests.exportOk'))
}
</script>

<template>
  <div class="requests-page">
    <p class="page-subtitle">{{ t('admin.requests.subtitle') }}</p>

    <section class="kpi-row">
      <article class="kpi-card">
        <span class="kpi-value">{{ rows.length }}</span>
        <span class="kpi-label">{{ t('admin.requests.kpiTotal') }}</span>
      </article>
      <article class="kpi-card kpi-card--amber">
        <span class="kpi-value">{{ summary.pending }}</span>
        <span class="kpi-label">{{ t('admin.requests.kpiPending') }}</span>
      </article>
      <article class="kpi-card kpi-card--blue">
        <span class="kpi-value">{{ summary.accepted }}</span>
        <span class="kpi-label">{{ t('admin.requests.kpiAccepted') }}</span>
      </article>
    </section>

    <section class="panel">
      <div class="toolbar">
        <div class="toolbar-filters">
          <select v-model="filterStatus" class="field-input" :aria-label="t('admin.requests.filterStatus')">
            <option value="">{{ t('admin.requests.filterStatusAll') }}</option>
            <option value="submitted">{{ t('admin.requests.statusSubmitted') }}</option>
            <option value="accepted">{{ t('admin.requests.statusAccepted') }}</option>
            <option value="purged">{{ t('admin.requests.statusDeleted') }}</option>
          </select>
          <button type="button" class="primary-button" :disabled="loading" @click="refresh">
            {{ t('admin.requests.refresh') }}
          </button>
        </div>
      </div>

      <p v-if="listError" class="warn-line">{{ listError }}</p>
      <p v-else-if="loading" class="muted-line">{{ t('u.loading') }}</p>
      <p v-else-if="visibleRows.length === 0" class="muted-line">{{ t('admin.requests.empty') }}</p>

      <div v-else class="table-wrap">
        <table class="wb-table">
          <thead>
            <tr>
              <th scope="col" class="col-parent">{{ t('admin.requests.colParent') }}</th>
              <th scope="col" class="col-type">{{ t('admin.requests.colType') }}</th>
              <th scope="col" class="col-status">{{ t('admin.requests.colStatus') }}</th>
              <th scope="col" class="col-requested">{{ t('admin.requests.colRequestedAt') }}</th>
              <th scope="col" class="col-actions">{{ t('admin.requests.colActions') }}</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="row in visibleRows" :key="row.id" :data-testid="`dr-row-${row.id}`">
              <td>
                <span class="row-title cv-mono" :title="row.user_id">{{ row.user_id }}</span>
                <span class="row-sub" :title="row.school_id">{{ row.school_id }}</span>
              </td>
              <td class="cell-clip" :title="typeLabel(row)">{{ typeLabel(row) }}</td>
              <td>
                <span class="tag" :class="statusClass(row)" :data-testid="`dr-status-${row.id}`">
                  {{ statusLabel(row) }}
                </span>
              </td>
              <td class="muted-cell">{{ row.requested_at?.slice(0, 10) }}</td>
              <td>
                <div class="action-cell">
                  <button
                    v-if="row.status === 'submitted'"
                    type="button"
                    class="chip-button chip-button--solid"
                    :data-testid="`dr-accept-${row.id}`"
                    :disabled="actingId === row.id"
                    @click="acceptRequest(row)"
                  >
                    {{ t('admin.requests.accept') }}
                  </button>
                  <button
                    v-if="row.status === 'accepted' && row.request_type === 'delete'"
                    type="button"
                    class="chip-button"
                    :data-testid="`dr-execute-${row.id}`"
                    :disabled="actingId === row.id"
                    @click="openExecuteDialog(row)"
                  >
                    {{ t('admin.requests.executeDelete') }}
                  </button>
                  <button
                    v-if="row.status === 'accepted' && row.request_type === 'export'"
                    type="button"
                    class="chip-button"
                    :data-testid="`dr-export-${row.id}`"
                    :disabled="actingId === row.id"
                    @click="downloadExport(row)"
                  >
                    {{ t('admin.requests.downloadExport') }}
                  </button>
                  <span v-if="row.status === 'purged'" class="muted-cell">—</span>
                </div>
              </td>
            </tr>
          </tbody>
        </table>
      </div>

      <p v-if="note" data-testid="dr-note" :class="noteOk ? 'ok-line' : 'warn-line'">{{ note }}</p>
    </section>

    <!-- C-3 second-confirmation dialog: backdrop click and Esc close it; only
         the confirm button inside executes. -->
    <div v-if="pendingRow" class="dialog-backdrop" @click.self="closeDialog">
      <div
        class="dialog-card"
        role="dialog"
        aria-modal="true"
        :aria-label="t('admin.requests.dialogTitle')"
        data-testid="dr-confirm-dialog"
      >
        <p class="dialog-title">{{ t('admin.requests.dialogTitle') }}</p>
        <p class="dialog-copy">{{ t('admin.requests.dialogBody') }}</p>
        <div class="dialog-actions">
          <button
            type="button"
            class="ghost-button"
            data-testid="dr-confirm-cancel"
            :disabled="confirmBusy"
            @click="closeDialog"
          >
            {{ t('admin.requests.cancel') }}
          </button>
          <button
            type="button"
            class="danger-button"
            data-testid="dr-confirm-execute"
            :disabled="confirmBusy"
            @click="confirmExecute"
          >
            {{ t('admin.requests.confirmExecute') }}
          </button>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.requests-page {
  display: grid;
  gap: 18px;
}

.page-subtitle {
  margin: 0;
  font-size: 12.5px;
  color: var(--color-admin-text-secondary);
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

.panel {
  border: 1px solid var(--color-admin-border);
  border-radius: 16px;
  background: var(--color-admin-surface);
  padding: 20px 22px;
}

.toolbar {
  margin-bottom: 14px;
}

.toolbar-filters {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 10px;
}

.field-input {
  border: 1px solid var(--color-admin-border);
  border-radius: 10px;
  background: var(--color-admin-surface-soft);
  padding: 9px 11px;
  font-family: inherit;
  font-size: 13px;
  color: var(--color-admin-heading);
  box-sizing: border-box;
  outline: none;
}

.field-input:focus {
  border-color: var(--color-success);
}

.primary-button {
  border: none;
  border-radius: 999px;
  padding: 10px 20px;
  font-size: 13.5px;
  font-family: inherit;
  font-weight: 600;
  color: var(--color-admin-surface);
  background: var(--color-success);
  cursor: pointer;
}

.primary-button:disabled {
  opacity: 0.45;
}

.ghost-button {
  border: 1px solid var(--color-admin-border);
  border-radius: 999px;
  background: var(--color-admin-surface);
  padding: 9px 16px;
  font-size: 12.5px;
  font-family: inherit;
  color: var(--color-admin-btn-text);
  cursor: pointer;
}

.ghost-button:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}

.table-wrap {
  border: 1px solid var(--color-admin-border-soft);
  border-radius: 14px;
  overflow-x: auto;
}

/* Round 3 column widths: account column wide, type/status/date columns
   fixed-ish with nowrap so cells stop touching their neighbours. Full text
   stays available via the title attribute. */
.col-parent {
  min-width: 200px;
}

.col-type {
  width: 150px;
}

.col-status {
  width: 110px;
}

.col-requested {
  white-space: nowrap;
}

.cell-clip {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.row-title {
  display: block;
  font-weight: 600;
  color: var(--color-admin-heading);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.row-sub {
  display: block;
  margin-top: 2px;
  font-size: 11px;
  color: var(--color-admin-text-muted);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.action-cell {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
}

.chip-button {
  border: 1px solid var(--color-admin-border);
  border-radius: 999px;
  background: var(--color-admin-surface);
  padding: 5px 12px;
  font-size: 12px;
  font-family: inherit;
  color: var(--color-admin-btn-text);
  cursor: pointer;
  white-space: nowrap;
}

.chip-button:hover:not(:disabled) {
  border-color: var(--color-success);
}

.chip-button:disabled {
  opacity: 0.5;
}

.chip-button--solid {
  background: var(--color-success);
  border-color: var(--color-success);
  color: var(--color-admin-surface);
}

.tag {
  display: inline-block;
  border-radius: 999px;
  padding: 3px 10px;
  font-size: 11.5px;
  white-space: nowrap;
}

.tag--green {
  background: var(--color-admin-ok-bg);
  color: var(--color-admin-ok);
}

.tag--amber {
  background: var(--color-admin-amber-bg);
  color: var(--color-admin-amber-text);
}

.tag--blue {
  background: var(--color-admin-info-bg);
  color: var(--color-admin-info);
}

.tag--grey {
  background: var(--color-admin-grey-bg);
  color: var(--color-admin-text-secondary);
}

.tag--red {
  background: var(--color-admin-danger-bg);
  color: var(--color-admin-danger);
}

.muted-cell {
  color: var(--color-admin-text-muted);
  font-size: 12px;
}

.warn-line {
  margin: 12px 0 0;
  font-size: 12.5px;
  color: var(--color-admin-danger);
}

.muted-line {
  margin: 8px 0 0;
  font-size: 12.5px;
  color: var(--color-admin-text-muted);
}

.ok-line {
  margin: 12px 0 0;
  font-size: 12.5px;
  color: var(--color-admin-ok);
}

/* ---- the C-3 confirmation dialog (ParentHeader withdraw-sheet pattern) ---- */
.dialog-backdrop {
  position: fixed;
  inset: 0;
  z-index: 90;
  background: rgba(27, 43, 34, 0.32);
  display: grid;
  place-items: center;
  padding: 20px;
}

.dialog-card {
  width: 100%;
  max-width: 380px;
  border: 1px solid var(--color-admin-border);
  border-radius: 20px;
  background: var(--color-admin-surface);
  padding: 20px 18px;
  box-shadow: 0 24px 60px rgba(27, 67, 50, 0.24);
  box-sizing: border-box;
}

.dialog-title {
  margin: 0 0 12px;
  font-size: 16px;
  font-weight: 700;
  color: var(--color-admin-heading);
}

.dialog-copy {
  margin: 0;
  font-size: 13px;
  line-height: 1.7;
  color: var(--color-admin-text-dialog);
}

.dialog-actions {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
  margin-top: 16px;
}

.danger-button {
  border: none;
  border-radius: 999px;
  padding: 9px 18px;
  font-size: 13px;
  font-family: inherit;
  font-weight: 600;
  color: var(--color-admin-surface);
  background: var(--color-admin-danger);
  cursor: pointer;
}

.danger-button:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}
</style>
