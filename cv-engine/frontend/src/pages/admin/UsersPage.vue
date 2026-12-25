<script setup lang="ts">
// Wave 6 admin user management: search, school/role/status filters, role
// changes, enable/disable, password reset and the manual minute grant — all
// backed by the real /admin/users endpoints.
import { computed, onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import {
  adjustUserMinutes,
  listUsers,
  resetUserPassword,
  updateUser,
  type AdminUserRow,
} from '../../services/adminUsers'
import { getAdminToken, type AdminApiError } from '../../services/adminKnowledge'
import { isWeakPassword } from '../../utils/passwordRules'

const { t } = useI18n()

const ROLE_OPTIONS = ['parent', 'uploader', 'reviewer', 'ops'] as const
const STATUS_OPTIONS = ['active', 'suspended'] as const
const SCHOOL_OPTIONS = ['sz_pilot', 'sz_pilot_b', 'bj_demo'] as const

const rows = ref<AdminUserRow[]>([])
const total = ref(0)
const loading = ref(false)
const listError = ref('')

const query = ref('')
const filterRole = ref('')
const filterSchool = ref('')
const filterStatus = ref('')
// S1: masked phones by default; ops may reveal the full E.164 (?reveal=true).
const reveal = ref(false)

// per-row pending edits
const roleDrafts = ref<Record<string, string>>({})
const minutesDrafts = ref<Record<string, string>>({})
const actingId = ref('')
const rowMessage = ref('')
const rowError = ref('')

const hasActiveFilter = computed(() =>
  Boolean(query.value.trim() || filterRole.value || filterSchool.value || filterStatus.value),
)

const summary = computed(() => {
  const parents = rows.value.filter(row => row.role === 'parent').length
  const suspended = rows.value.filter(row => row.status !== 'active').length
  return { parents, suspended }
})

onMounted(() => {
  if (getAdminToken()) void refresh()
})

async function refresh(): Promise<void> {
  loading.value = true
  listError.value = ''
  try {
    const list = await listUsers({
      q: query.value.trim(),
      role: filterRole.value,
      schoolId: filterSchool.value,
      status: filterStatus.value,
      reveal: reveal.value,
    })
    rows.value = list.users
    total.value = list.total
    const nextRoles: Record<string, string> = {}
    for (const row of list.users) nextRoles[row.id] = row.role
    roleDrafts.value = nextRoles
  } catch (error) {
    const apiError = error as AdminApiError
    if (apiError.status === 401) {
      listError.value = t('u.sessionExpired')
    } else if (apiError.status === 403) {
      // Only ops may reveal; fall back to the masked list.
      reveal.value = false
      listError.value = t('admin.users.errForbidden')
    } else {
      listError.value = t('admin.users.errList', { msg: apiError.message })
    }
  } finally {
    loading.value = false
  }
}

async function toggleReveal(): Promise<void> {
  if (reveal.value) {
    reveal.value = false
    await refresh()
    return
  }
  reveal.value = true
  await refresh()
}

function balanceLabel(seconds: number): string {
  return `${Math.round(seconds / 60)} ${t('u.minutes')}`
}

// F14 / C-3: executed deletes leave a `deleted` tombstone account — the row
// stays visible for audit, but its lifecycle actions are gone.
function statusLabel(status: string): string {
  if (status === 'active') return t('admin.users.active')
  if (status === 'deleted') return t('admin.users.deleted')
  return t('admin.users.suspended')
}

async function applyRole(row: AdminUserRow): Promise<void> {
  const role = roleDrafts.value[row.id]
  if (!role || role === row.role) return
  await act(row.id, () => updateUser(row.id, { role }), t('admin.users.roleChanged', { role }))
}

async function toggleStatus(row: AdminUserRow): Promise<void> {
  const next = row.status === 'active' ? 'suspended' : 'active'
  await act(row.id, () => updateUser(row.id, { status: next }), t('admin.users.statusChanged', { status: next }))
}

async function resetPassword(row: AdminUserRow): Promise<void> {
  // WP2 step 9: no pre-filled default password; enforce the same strength
  // rule as registration (>=8 chars with letters and digits).
  const password = window.prompt(t('admin.users.resetPrompt', { id: row.id }), '')
  if (!password) return
  if (isWeakPassword(password)) {
    rowError.value = t('admin.users.errWeakPassword')
    return
  }
  await act(row.id, () => resetUserPassword(row.id, password), t('admin.users.resetDone'))
}

async function grantMinutes(row: AdminUserRow): Promise<void> {
  const raw = (minutesDrafts.value[row.id] ?? '').trim()
  if (!raw) return
  const delta = Number(raw)
  if (!Number.isFinite(delta) || delta === 0) {
    rowError.value = t('admin.users.errMinutes')
    return
  }
  await act(
    row.id,
    () => adjustUserMinutes(row.id, Math.round(delta), 'admin_manual_grant'),
    t('admin.users.minutesDone', { delta: Math.round(delta) }),
  )
  minutesDrafts.value = { ...minutesDrafts.value, [row.id]: '' }
}

async function act(userId: string, action: () => Promise<unknown>, okMessage: string): Promise<void> {
  if (actingId.value) return
  actingId.value = userId
  rowError.value = ''
  rowMessage.value = ''
  try {
    await action()
    rowMessage.value = okMessage
    await refresh()
  } catch (error) {
    const apiError = error as AdminApiError
    rowError.value =
      apiError.status === 403
        ? t('admin.users.errForbidden')
        : t('admin.users.errAction', { msg: apiError.message })
  } finally {
    actingId.value = ''
  }
}
</script>

<template>
  <div class="users-page">
    <section class="kpi-row">
      <article class="kpi-card">
        <span class="kpi-value">{{ total }}</span>
        <span class="kpi-label">{{ t('admin.users.kpiTotal') }}</span>
      </article>
      <article class="kpi-card kpi-card--amber">
        <span class="kpi-value">{{ summary.parents }}</span>
        <span class="kpi-label">{{ t('admin.users.kpiParents') }}</span>
      </article>
      <article class="kpi-card kpi-card--blue">
        <span class="kpi-value">{{ summary.suspended }}</span>
        <span class="kpi-label">{{ t('admin.users.kpiSuspended') }}</span>
      </article>
    </section>

    <section class="panel">
      <div class="toolbar">
        <div class="toolbar-filters">
          <input
            v-model="query"
            type="search"
            class="field-input search-input"
            :placeholder="t('admin.users.searchPlaceholder')"
            @keydown.enter="refresh"
          />
          <select v-model="filterSchool" class="field-input" :aria-label="t('admin.users.filterSchool')">
            <option value="">{{ t('admin.users.filterSchoolAll') }}</option>
            <option v-for="school in SCHOOL_OPTIONS" :key="school" :value="school">{{ school }}</option>
          </select>
          <select v-model="filterRole" class="field-input" :aria-label="t('admin.users.filterRole')">
            <option value="">{{ t('admin.users.filterRoleAll') }}</option>
            <option v-for="role in ROLE_OPTIONS" :key="role" :value="role">{{ role }}</option>
          </select>
          <select v-model="filterStatus" class="field-input" :aria-label="t('admin.users.filterStatus')">
            <option value="">{{ t('admin.users.filterStatusAll') }}</option>
            <option v-for="status in STATUS_OPTIONS" :key="status" :value="status">{{ status }}</option>
          </select>
          <button type="button" class="primary-button" :disabled="loading" @click="refresh">
            {{ t('admin.users.searchAction') }}
          </button>
          <button type="button" class="ghost-button" :disabled="loading" @click="toggleReveal">
            {{ reveal ? t('admin.users.hideFullPhone') : t('admin.users.revealFullPhone') }}
          </button>
          <button v-if="hasActiveFilter" type="button" class="ghost-button" @click="query = ''; filterRole = ''; filterSchool = ''; filterStatus = ''; refresh()">
            {{ t('admin.users.clearFilters') }}
          </button>
        </div>
      </div>

      <p v-if="listError" class="warn-line">{{ listError }}</p>
      <p v-else-if="loading" class="muted-line">{{ t('u.loading') }}</p>
      <p v-else-if="rows.length === 0" class="muted-line">{{ t('admin.users.empty') }}</p>

      <div v-else class="table-wrap">
        <table class="wb-table">
          <thead>
            <tr>
              <th scope="col" class="col-user">{{ t('admin.users.colUser') }}</th>
              <th scope="col" class="col-school">{{ t('admin.users.colSchool') }}</th>
              <th scope="col" class="col-role">{{ t('admin.users.colRole') }}</th>
              <th scope="col" class="col-status">{{ t('admin.users.colStatus') }}</th>
              <th scope="col" class="col-balance">{{ t('admin.users.colBalance') }}</th>
              <th scope="col" class="col-created">{{ t('admin.users.colCreated') }}</th>
              <th scope="col" class="col-actions">{{ t('admin.users.colActions') }}</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="row in rows" :key="row.id">
              <td>
                <span class="row-title" :title="row.phone_masked || ''">{{ row.phone_masked || '—' }}</span>
                <span class="row-sub" :title="row.id">{{ row.id }}</span>
              </td>
              <td class="cell-clip" :title="row.school_id">{{ row.school_id }}</td>
              <td>
                <div class="role-cell">
                  <select v-model="roleDrafts[row.id]" class="field-input role-select" :aria-label="t('admin.users.colRole')">
                    <option v-for="role in ROLE_OPTIONS" :key="role" :value="role">{{ role }}</option>
                  </select>
                  <button
                    v-if="roleDrafts[row.id] && roleDrafts[row.id] !== row.role"
                    type="button"
                    class="chip-button chip-button--solid"
                    :disabled="actingId === row.id"
                    @click="applyRole(row)"
                  >
                    {{ t('admin.users.applyRole') }}
                  </button>
                </div>
              </td>
              <td>
                <span class="tag" :class="row.status === 'active' ? 'tag--green' : 'tag--red'">
                  {{ statusLabel(row.status) }}
                </span>
              </td>
              <td>{{ balanceLabel(row.balance_seconds) }}</td>
              <td class="muted-cell">{{ row.created_at?.slice(0, 10) }}</td>
              <td>
                <div class="action-cell">
                  <template v-if="row.status !== 'deleted'">
                    <button type="button" class="chip-button" :disabled="actingId === row.id" @click="toggleStatus(row)">
                      {{ row.status === 'active' ? t('admin.users.suspend') : t('admin.users.activate') }}
                    </button>
                    <button type="button" class="chip-button" :disabled="actingId === row.id" @click="resetPassword(row)">
                      {{ t('admin.users.resetPassword') }}
                    </button>
                    <span class="grant-cell">
                      <input
                        v-model="minutesDrafts[row.id]"
                        type="number"
                        class="field-input minutes-input"
                        :placeholder="t('admin.users.minutesPlaceholder')"
                        :aria-label="t('admin.users.grantMinutes')"
                      />
                      <button
                        type="button"
                        class="chip-button chip-button--solid"
                        :disabled="actingId === row.id || !(minutesDrafts[row.id] ?? '').trim()"
                        @click="grantMinutes(row)"
                      >
                        {{ t('admin.users.grantMinutes') }}
                      </button>
                    </span>
                  </template>
                  <span v-else class="muted-cell">—</span>
                </div>
              </td>
            </tr>
          </tbody>
        </table>
      </div>

      <p v-if="rowMessage" class="ok-line">{{ rowMessage }}</p>
      <p v-if="rowError" class="warn-line">{{ rowError }}</p>
    </section>
  </div>
</template>

<style scoped>
.users-page {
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

.search-input {
  min-width: 240px;
  flex: 1;
}

.toolbar-filters .field-input:not(.search-input) {
  width: 150px;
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

.table-wrap {
  border: 1px solid var(--color-admin-border-soft);
  border-radius: 14px;
  overflow-x: auto;
}

/* Round 3 column widths: account column wide, control/date columns fixed-ish
   with nowrap so cells stop touching their neighbours. Full text stays
   available via the title attribute. */
.col-user {
  min-width: 170px;
}

.col-school {
  width: 110px;
}

.col-role {
  min-width: 130px;
}

.col-status {
  width: 92px;
}

.col-balance,
.col-created {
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

.role-cell {
  display: flex;
  align-items: center;
  gap: 6px;
}

.role-select {
  width: 118px;
}

.action-cell {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
}

.grant-cell {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}

.minutes-input {
  width: 84px;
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

</style>
