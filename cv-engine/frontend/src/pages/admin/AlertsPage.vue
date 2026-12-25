<script setup lang="ts">
// On-call safety alert desk (Spec 07 M14) in the Wave 6 full-width workbench
// shell. Urgent tier first (WP6.2b Q-6 — the backend pre-sorts), then newest;
// open incidents highlighted, claim / archive actions, tier filter chips,
// 10s polling. An alert only leaves the open state here — the parent-facing
// badge stays honest until someone really presses the claim button.
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { getAdminToken } from '../../services/adminKnowledge'
import {
  fetchAlerts,
  updateAlert,
  type AlertList,
  type AlertStatusValue,
  type AlertTierValue,
  type SafetyAlert,
  type SafetyApiError,
} from '../../services/safetyAdmin'

const { t } = useI18n()

const POLL_MS = 10000

// --- desk state ---
const alerts = ref<SafetyAlert[]>([])
const loading = ref(false)
const loadError = ref('')
const actingId = ref('')
const noteDrafts = ref<Record<string, string>>({})
const actionMessage = ref('')
const actionError = ref('')
// '' = all tiers; otherwise one of AlertTierValue (WP6.2b tier filter).
const tierFilter = ref<'' | AlertTierValue>('')
let pollTimer: ReturnType<typeof setInterval> | null = null

const counts = computed(() => {
  const open = alerts.value.filter(alert => alert.status === 'open').length
  const acknowledged = alerts.value.filter(alert => alert.status === 'acknowledged').length
  const resolved = alerts.value.filter(alert => alert.status === 'resolved').length
  return { open, acknowledged, resolved }
})

// Urgent rows arrive pre-sorted from the backend; the filter narrows client-side.
const visibleAlerts = computed(() =>
  tierFilter.value === ''
    ? alerts.value
    : alerts.value.filter(alert => alert.tier === tierFilter.value),
)

const tierLabel = (tier: string): string =>
  ({
    urgent: t('admin.alerts.tierUrgent'),
    followup: t('admin.alerts.tierFollowup'),
    watch: t('admin.alerts.tierWatch'),
  })[tier] ?? tier

const TIER_FILTERS: Array<{ value: '' | AlertTierValue; key: string }> = [
  { value: '', key: 'admin.alerts.tierAll' },
  { value: 'urgent', key: 'admin.alerts.tierUrgent' },
  { value: 'followup', key: 'admin.alerts.tierFollowup' },
  { value: 'watch', key: 'admin.alerts.tierWatch' },
]

const statusLabel = (status: AlertStatusValue): string =>
  ({
    open: t('admin.alerts.statusOpen'),
    acknowledged: t('admin.alerts.statusAcknowledged'),
    resolved: t('admin.alerts.statusResolved'),
  })[status]

const sourceLabel = (source: string): string =>
  source === 'brain_internal' ? t('admin.alerts.sourceGuardrail') : t('admin.alerts.sourceParent')

const REASON_KEYS: Record<string, string> = {
  self_harm_or_abuse: 'admin.alerts.reasonSelfHarm',
  child_at_risk: 'admin.alerts.reasonChildAtRisk',
  medical_emergency: 'admin.alerts.reasonMedical',
  weapons_or_violence: 'admin.alerts.reasonWeapons',
  other: 'admin.alerts.reasonOther',
}

const reasonLabel = (code: string): string => {
  const key = REASON_KEYS[code]
  return key ? t(key) : code
}

function startPolling(): void {
  if (pollTimer !== null) return
  pollTimer = setInterval(() => {
    void refresh()
  }, POLL_MS)
}

function stopPolling(): void {
  if (pollTimer !== null) {
    clearInterval(pollTimer)
    pollTimer = null
  }
}

onMounted(async () => {
  if (getAdminToken()) {
    await refresh()
    startPolling()
  }
})

onBeforeUnmount(stopPolling)

async function refresh(): Promise<void> {
  loading.value = true
  loadError.value = ''
  try {
    const list: AlertList = await fetchAlerts()
    alerts.value = list.alerts
  } catch (error) {
    const apiError = error as SafetyApiError
    loadError.value =
      apiError.status === 401
        ? t('u.sessionExpired')
        : t('admin.alerts.errLoad', { msg: apiError.message })
  } finally {
    loading.value = false
  }
}

async function act(alert: SafetyAlert, status: Exclude<AlertStatusValue, 'open'>): Promise<void> {
  if (actingId.value) return
  actingId.value = alert.id
  actionError.value = ''
  actionMessage.value = ''
  try {
    const note = (noteDrafts.value[alert.id] ?? '').trim()
    const result = await updateAlert(alert.id, status, note)
    const claimed = result.alert.delivery_confirmed
    actionMessage.value =
      status === 'acknowledged'
        ? t('admin.alerts.claimedMsg', { id: result.alert.id, flag: claimed ? t('admin.alerts.yes') : t('admin.alerts.no') })
        : t('admin.alerts.archivedMsg', { id: result.alert.id })
    noteDrafts.value = { ...noteDrafts.value, [alert.id]: '' }
    await refresh()
  } catch (error) {
    const apiError = error as SafetyApiError
    actionError.value = t('admin.alerts.errAction', { msg: apiError.message })
  } finally {
    actingId.value = ''
  }
}

function timeLabel(alert: SafetyAlert): string {
  return alert.created_at?.slice(5, 16).replace('T', ' ') ?? '—'
}
</script>

<template>
  <div class="alerts-page">
    <!-- KPI cards -->
    <section class="kpi-row">
      <article class="kpi-card kpi-card--red">
        <span class="kpi-value">{{ counts.open }}</span>
        <span class="kpi-label">{{ t('admin.alerts.kpiOpen') }}</span>
      </article>
      <article class="kpi-card kpi-card--amber">
        <span class="kpi-value">{{ counts.acknowledged }}</span>
        <span class="kpi-label">{{ t('admin.alerts.kpiClaimed') }}</span>
      </article>
      <article class="kpi-card kpi-card--green">
        <span class="kpi-value">{{ counts.resolved }}</span>
        <span class="kpi-label">{{ t('admin.alerts.kpiResolved') }}</span>
      </article>
    </section>

    <section class="panel">
      <div class="panel-head">
        <div>
          <h2 class="panel-title">{{ t('admin.alerts.title') }}</h2>
          <p class="panel-sub">{{ t('admin.alerts.autoRefreshNote') }}</p>
        </div>
        <button type="button" class="ghost-button" :disabled="loading" @click="refresh">
          {{ t('u.refresh') }}
        </button>
      </div>

      <p v-if="loadError" class="warn-line">{{ loadError }}</p>
      <p v-else-if="loading && alerts.length === 0" class="muted-line">{{ t('u.loading') }}</p>
      <p v-else-if="alerts.length === 0" class="muted-line">
        {{ t('admin.alerts.empty') }}
      </p>

      <div v-else class="table-wrap">
        <div class="tier-chips" role="group" :aria-label="t('admin.alerts.filterLabel')">
          <button
            v-for="chip in TIER_FILTERS"
            :key="chip.key"
            type="button"
            class="tier-chip"
            :class="{ 'tier-chip--active': tierFilter === chip.value }"
            @click="tierFilter = chip.value"
          >
            {{ t(chip.key) }}
          </button>
        </div>
        <table class="alerts-table">
          <thead>
            <tr>
              <th scope="col">{{ t('admin.alerts.colTime') }}</th>
              <th scope="col">{{ t('admin.alerts.colSource') }}</th>
              <th scope="col">{{ t('admin.alerts.colReason') }}</th>
              <th scope="col">{{ t('admin.alerts.colTier') }}</th>
              <th scope="col">{{ t('admin.alerts.colSchool') }}</th>
              <th scope="col">{{ t('admin.alerts.colStatus') }}</th>
              <th scope="col">{{ t('admin.alerts.colHandle') }}</th>
            </tr>
          </thead>
          <tbody>
            <tr v-if="alerts.length > 0 && visibleAlerts.length === 0">
              <td colspan="7" class="muted-line">{{ t('admin.alerts.tierEmpty') }}</td>
            </tr>
            <tr v-for="alert in visibleAlerts" :key="alert.id" :class="{ 'row-open': alert.status === 'open' }">
              <td class="time-cell">{{ timeLabel(alert) }}</td>
              <td>{{ sourceLabel(alert.source) }}</td>
              <td class="reason-cell">
                <span class="reason-main">{{ reasonLabel(alert.trigger_category) }}</span>
                <span class="ref-cell time-cell">{{ t('admin.alerts.ref') }} {{ alert.id }}</span>
              </td>
              <td>
                <span class="tier-pill" :class="`tier-pill--${alert.tier}`">{{ tierLabel(alert.tier) }}</span>
              </td>
              <td>{{ alert.school_id }}</td>
              <td>
                <span class="status-pill" :class="`status-pill--${alert.status}`">{{ statusLabel(alert.status) }}</span>
                <span v-if="alert.handled_by" class="handler-line">
                  {{ t('admin.alerts.claimedBy') }} {{ alert.handled_by.slice(0, 12) }}
                </span>
              </td>
              <td class="handle-cell">
                <template v-if="alert.status === 'open'">
                  <input
                    v-model="noteDrafts[alert.id]"
                    type="text"
                    class="note-input"
                    :placeholder="t('admin.alerts.noteLabel')"
                    :aria-label="t('admin.alerts.noteLabel')"
                  />
                  <button
                    type="button"
                    class="primary-button"
                    :disabled="actingId === alert.id"
                    @click="act(alert, 'acknowledged')"
                  >
                    {{ t('admin.alerts.claim') }}
                  </button>
                </template>
                <button
                  v-if="alert.status !== 'resolved'"
                  type="button"
                  class="ghost-button"
                  :disabled="actingId === alert.id"
                  @click="act(alert, 'resolved')"
                >
                  {{ t('admin.alerts.archive') }}
                </button>
                <span v-if="alert.status === 'resolved' && alert.acknowledged_at" class="time-cell">
                  {{ alert.acknowledged_at.slice(5, 16).replace('T', ' ') }}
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
.alerts-page {
  display: grid;
  gap: 18px;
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

.kpi-card--red::before {
  background: var(--color-admin-danger-deep);
}

.kpi-card--amber::before {
  background: var(--color-admin-amber);
}

.kpi-card--green::before {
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

.tier-chips {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin: 4px 0 12px;
}

.tier-chip {
  border: 1px solid var(--color-admin-border);
  border-radius: 999px;
  background: var(--color-admin-surface);
  padding: 6px 14px;
  font-size: 12px;
  font-family: inherit;
  color: var(--color-admin-btn-text);
  cursor: pointer;
}

.tier-chip--active {
  border-color: var(--color-success);
  background: var(--color-success);
  color: var(--color-admin-surface);
  font-weight: 600;
}

.tier-pill {
  display: inline-block;
  border-radius: 999px;
  padding: 3px 10px;
  font-size: 12px;
  white-space: nowrap;
}

.tier-pill--urgent {
  background: var(--color-admin-danger-bg);
  color: var(--color-admin-danger);
}

.tier-pill--followup {
  background: var(--color-admin-followup-bg);
  color: var(--color-admin-followup-text);
}

.tier-pill--watch {
  background: var(--color-admin-watch-bg);
  color: var(--color-admin-text-secondary);
}

.table-wrap {
  margin-top: 10px;
  border: 1px solid var(--color-admin-border-soft);
  border-radius: 14px;
  overflow-x: auto;
}

.alerts-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 13px;
  min-width: 940px;
}

.alerts-table th,
.alerts-table td {
  border-bottom: 1px solid var(--color-admin-row-line);
  padding: 11px 14px;
  text-align: left;
  vertical-align: middle;
}

.alerts-table thead th {
  font-size: 10.5px;
  letter-spacing: 0.08em;
  text-transform: uppercase;
  color: var(--color-admin-text-secondary);
  font-weight: 500;
  background: var(--color-admin-thead-bg);
  white-space: nowrap;
}

.alerts-table tbody tr:last-child td {
  border-bottom: none;
}

.alerts-table tbody tr:hover {
  background: var(--color-admin-row-hover);
}

.row-open {
  background: var(--color-admin-rowopen-bg);
}

.row-open:hover {
  background: var(--color-admin-rowopen-hover);
}

.time-cell {
  font-size: 11.5px;
  color: var(--color-admin-text-secondary);
  white-space: nowrap;
}

.reason-cell {
  min-width: 200px;
}

.reason-main {
  display: block;
  font-weight: 600;
  color: var(--color-admin-heading);
}

.ref-cell {
  display: block;
  margin-top: 2px;
  word-break: break-all;
  white-space: normal;
}

.handler-line {
  display: block;
  margin-top: 4px;
  font-size: 11px;
  color: var(--color-admin-text-muted);
}

.status-pill {
  display: inline-block;
  border-radius: 999px;
  padding: 3px 10px;
  font-size: 12px;
}

.status-pill--open {
  background: var(--color-admin-danger-bg);
  color: var(--color-admin-danger);
}

.status-pill--acknowledged {
  background: var(--color-admin-ok-bg);
  color: var(--color-admin-ok);
}

.status-pill--resolved {
  background: var(--color-admin-neutral-bg);
  color: var(--color-admin-neutral-text);
}

.handle-cell {
  min-width: 300px;
}

.handle-cell .primary-button,
.handle-cell .ghost-button {
  margin-right: 8px;
}

.note-input {
  width: 200px;
  border: 1px solid var(--color-admin-border);
  border-radius: 10px;
  background: var(--color-admin-surface-soft);
  padding: 8px 10px;
  font-family: inherit;
  font-size: 12.5px;
  color: var(--color-admin-heading);
  margin-right: 8px;
  box-sizing: border-box;
  outline: none;
}

.note-input:focus {
  border-color: var(--color-success);
}

.primary-button {
  border: none;
  border-radius: 999px;
  padding: 8px 16px;
  font-size: 12.5px;
  font-family: inherit;
  font-weight: 600;
  color: var(--color-admin-surface);
  background: var(--color-success);
  cursor: pointer;
}

.primary-button:disabled {
  opacity: 0.55;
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

.ok-line {
  margin: 12px 0 0;
  font-size: 12.5px;
  color: var(--color-admin-ok);
}
</style>
