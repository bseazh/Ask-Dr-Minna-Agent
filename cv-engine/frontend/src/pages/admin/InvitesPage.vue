<script setup lang="ts">
// WP2 step 8 admin invite management: generate the school's active code,
// browse codes with remaining quota and masked redeemers, and disable a code.
// Ops-only endpoints — parents/reviewers get a 403 from the API.
import { computed, onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import {
  createInvite,
  disableInvite,
  listInvites,
  type InviteRow,
} from '../../services/adminInvites'
import { getAdminToken, type AdminApiError } from '../../services/adminKnowledge'

const { t } = useI18n()

const SCHOOL_OPTIONS = ['sz_pilot', 'sz_pilot_b', 'bj_demo', 'mo_pilot'] as const

const rows = ref<InviteRow[]>([])
const loading = ref(false)
const listError = ref('')
const rowMessage = ref('')
const rowError = ref('')
const actingCode = ref('')

const formSchool = ref<string>('sz_pilot')
const formQuota = ref('5')
const formTtl = ref('30')
const creating = ref(false)
const freshCode = ref('')

const quotaError = computed(() => {
  const n = Number(formQuota.value)
  if (!Number.isInteger(n) || n < 1) return t('admin.invites.errQuota')
  return ''
})

onMounted(() => {
  if (getAdminToken()) void refresh()
})

async function refresh(): Promise<void> {
  loading.value = true
  listError.value = ''
  try {
    const list = await listInvites()
    rows.value = list.invites
  } catch (error) {
    const apiError = error as AdminApiError
    listError.value =
      apiError.status === 401
        ? t('u.sessionExpired')
        : t('admin.invites.errList', { msg: apiError.message })
  } finally {
    loading.value = false
  }
}

async function generate(): Promise<void> {
  if (creating.value || quotaError.value) return
  creating.value = true
  rowError.value = ''
  rowMessage.value = ''
  freshCode.value = ''
  try {
    const created = await createInvite({
      schoolId: formSchool.value,
      maxUses: Number(formQuota.value),
      ttlDays: Number(formTtl.value),
    })
    freshCode.value = created.code
    rowMessage.value = t('admin.invites.createdOk', { code: created.code })
    await refresh()
  } catch (error) {
    const apiError = error as AdminApiError
    rowError.value =
      apiError.status === 403
        ? t('admin.invites.errForbidden')
        : t('admin.invites.errAction', { msg: apiError.message })
  } finally {
    creating.value = false
  }
}

async function disable(row: InviteRow): Promise<void> {
  if (actingCode.value) return
  actingCode.value = row.code
  rowError.value = ''
  rowMessage.value = ''
  freshCode.value = ''
  try {
    await disableInvite(row.code)
    rowMessage.value = t('admin.invites.disabledOk', { code: row.code })
    await refresh()
  } catch (error) {
    const apiError = error as AdminApiError
    rowError.value =
      apiError.status === 403
        ? t('admin.invites.errForbidden')
        : t('admin.invites.errAction', { msg: apiError.message })
  } finally {
    actingCode.value = ''
  }
}

function expiryLabel(row: InviteRow): string {
  return row.expires_at ? row.expires_at.slice(0, 10) : t('admin.invites.neverExpires')
}

function redeemersLabel(row: InviteRow): string {
  if (row.redeemed_by.length === 0) return '—'
  return row.redeemed_by.map(r => r.phone_masked ?? '—').join('、')
}
</script>

<template>
  <div class="invites-page">
    <section class="panel">
      <h2 class="panel-title">{{ t('admin.invites.formTitle') }}</h2>
      <p class="panel-note">{{ t('admin.invites.formNote') }}</p>
      <div class="create-form">
        <label class="form-field">
          <span class="form-label">{{ t('admin.invites.formSchool') }}</span>
          <select v-model="formSchool" class="field-input">
            <option v-for="school in SCHOOL_OPTIONS" :key="school" :value="school">{{ school }}</option>
          </select>
        </label>
        <label class="form-field">
          <span class="form-label">{{ t('admin.invites.formQuota') }}</span>
          <input v-model="formQuota" type="number" min="1" class="field-input quota-input" />
        </label>
        <label class="form-field">
          <span class="form-label">{{ t('admin.invites.formTtl') }}</span>
          <input v-model="formTtl" type="number" min="0" class="field-input quota-input" />
        </label>
        <button type="button" class="primary-button" :disabled="creating || Boolean(quotaError)" @click="generate">
          {{ t('admin.invites.createAction') }}
        </button>
      </div>
      <p v-if="quotaError" class="warn-line">{{ quotaError }}</p>
      <p v-if="freshCode" class="ok-line">{{ t('admin.invites.freshCode', { code: freshCode }) }}</p>
    </section>

    <section class="panel">
      <p v-if="listError" class="warn-line">{{ listError }}</p>
      <p v-else-if="loading" class="muted-line">{{ t('u.loading') }}</p>
      <p v-else-if="rows.length === 0" class="muted-line">{{ t('admin.invites.empty') }}</p>

      <div v-else class="table-wrap">
        <table class="wb-table">
          <thead>
            <tr>
              <th scope="col" class="col-code">{{ t('admin.invites.colCode') }}</th>
              <th scope="col" class="col-school">{{ t('admin.invites.colSchool') }}</th>
              <th scope="col" class="col-status">{{ t('admin.invites.colStatus') }}</th>
              <th scope="col" class="col-quota">{{ t('admin.invites.colQuota') }}</th>
              <th scope="col" class="col-redeemed">{{ t('admin.invites.colRedeemedBy') }}</th>
              <th scope="col" class="col-expires">{{ t('admin.invites.colExpires') }}</th>
              <th scope="col" class="col-actions">{{ t('admin.invites.colActions') }}</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="row in rows" :key="row.id">
              <td>
                <span class="code-cell" :class="{ 'code-cell--fresh': row.code === freshCode }">
                  {{ row.code }}
                </span>
              </td>
              <td class="cell-clip" :title="row.school_id">{{ row.school_id }}</td>
              <td>
                <span class="tag" :class="row.status === 'active' ? 'tag--green' : 'tag--red'">
                  {{ row.status === 'active' ? t('admin.invites.statusActive') : t('admin.invites.statusDisabled') }}
                </span>
              </td>
              <td>{{ t('admin.invites.quotaCell', { used: row.used_count, total: row.max_uses }) }}</td>
              <td class="muted-cell">{{ redeemersLabel(row) }}</td>
              <td class="muted-cell">{{ expiryLabel(row) }}</td>
              <td>
                <button
                  v-if="row.status === 'active'"
                  type="button"
                  class="chip-button"
                  :disabled="actingCode === row.code"
                  @click="disable(row)"
                >
                  {{ t('admin.invites.disableAction') }}
                </button>
                <span v-else class="muted-cell">—</span>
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
.invites-page {
  display: grid;
  gap: 18px;
}

.panel {
  border: 1px solid var(--color-admin-border);
  border-radius: 16px;
  background: var(--color-admin-surface);
  padding: 20px 22px;
}

.panel-title {
  margin: 0 0 4px;
  font-size: 15px;
  color: var(--color-admin-heading);
}

.panel-note {
  margin: 0 0 12px;
  font-size: 12.5px;
  color: var(--color-admin-text-muted);
}

.create-form {
  display: flex;
  flex-wrap: wrap;
  align-items: flex-end;
  gap: 12px;
}

.form-field {
  display: grid;
  gap: 4px;
}

.form-label {
  font-size: 12px;
  color: var(--color-admin-text-secondary);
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

.quota-input {
  width: 96px;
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

.table-wrap {
  border: 1px solid var(--color-admin-border-soft);
  border-radius: 14px;
  overflow-x: auto;
}

/* Round 3 column widths: code/school/quota/redeem/expiry columns fixed-ish
   with nowrap so cells stop touching their neighbours; school cell ellipsizes
   with the full id on its title attribute. */
.col-code {
  min-width: 130px;
}

.col-school {
  width: 120px;
}

.col-status {
  width: 96px;
}

.col-quota,
.col-redeemed,
.col-expires {
  white-space: nowrap;
}

.cell-clip {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.code-cell {
  font-weight: 600;
  color: var(--color-admin-heading);
  letter-spacing: 0.06em;
}

.code-cell--fresh {
  color: var(--color-success);
  text-decoration: underline;
}

.chip-button {
  border: 1px solid var(--color-admin-border);
  border-radius: 999px;
  background: var(--color-admin-surface);
  padding: 5px 12px;
  font-size: 12px;
  font-family: inherit;
  color: var(--color-admin-danger);
  cursor: pointer;
  white-space: nowrap;
}

.chip-button:hover:not(:disabled) {
  border-color: var(--color-admin-danger);
}

.chip-button:disabled {
  opacity: 0.5;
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
