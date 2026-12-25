<script setup lang="ts">
// WP6.2b (P6/Q-5): per-school pilot configuration desk. Ops sets the pilot
// window (dates travel together), the parent-account cap, and the pause
// switch. Pausing / expiry only gates NEW admits and queue promotion —
// ongoing conversations are never cut, so the copy here says so explicitly.
// School ids come from the aggregates summary; each school's config is then
// fetched (and saved) through the whole-document PUT endpoint.
import { computed, onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { getAdminToken } from '../../services/adminKnowledge'
import {
  fetchSchoolPilot,
  fetchSchoolsSummary,
  updateSchoolPilot,
  type SafetyApiError,
  type SchoolPilotConfig,
} from '../../services/safetyAdmin'

const { t } = useI18n()

const configs = ref<SchoolPilotConfig[]>([])
const loading = ref(false)
const loadError = ref('')
const savingSchool = ref<string | null>(null)
const note = ref('')
const noteError = ref('')

// Per-school form drafts. Dates stay as raw strings ('' = unset); the PUT
// normalises '' -> null so an untouched pair stays unconfigured.
interface PilotDraft {
  started: string
  ends: string
  cap: string
  paused: boolean
}
const drafts = ref<Record<string, PilotDraft>>({})

function draftFor(schoolId: string): PilotDraft {
  return drafts.value[schoolId]
}

function syncDrafts(): void {
  const next: Record<string, PilotDraft> = {}
  for (const config of configs.value) {
    next[config.school_id] = {
      started: config.pilot_started_at ?? '',
      ends: config.pilot_ends_at ?? '',
      cap: config.member_cap === null ? '' : String(config.member_cap),
      paused: config.paused,
    }
  }
  drafts.value = next
}

const sortedConfigs = computed(() =>
  [...configs.value].sort((a, b) => a.school_id.localeCompare(b.school_id)),
)

/** Cap usage line, e.g. "3 / 5" or just the headcount when uncapped. */
function capUsage(config: SchoolPilotConfig): string {
  return config.member_cap === null
    ? String(config.parent_count)
    : `${config.parent_count} / ${config.member_cap}`
}

async function refresh(): Promise<void> {
  loading.value = true
  loadError.value = ''
  try {
    const summary = await fetchSchoolsSummary()
    const schoolIds = Object.keys(summary.schools).sort()
    configs.value = await Promise.all(schoolIds.map(id => fetchSchoolPilot(id)))
    syncDrafts()
  } catch (error) {
    const apiError = error as SafetyApiError
    loadError.value =
      apiError.status === 401
        ? t('u.sessionExpired')
        : t('admin.pilot.errLoad', { msg: apiError.message })
  } finally {
    loading.value = false
  }
}

// Local pre-checks mirror the backend 422s so ops sees the message before a
// round trip; the backend stays the authority.
function validate(draft: PilotDraft): string {
  if ((draft.started === '') !== (draft.ends === '')) {
    return t('admin.pilot.errWindowRequired')
  }
  if (draft.started !== '' && draft.ends <= draft.started) {
    return t('admin.pilot.errWindowInvalid')
  }
  if (draft.cap.trim() !== '') {
    const cap = Number(draft.cap)
    if (!Number.isInteger(cap) || cap < 1) return t('admin.pilot.errCapInvalid')
  }
  return ''
}

const CODE_KEYS: Record<string, string> = {
  INVALID_PILOT_DATE: 'admin.pilot.errInvalidDate',
  PILOT_WINDOW_REQUIRED: 'admin.pilot.errWindowRequired',
  INVALID_PILOT_WINDOW: 'admin.pilot.errWindowInvalid',
  INVALID_MEMBER_CAP: 'admin.pilot.errCapInvalid',
}

async function save(config: SchoolPilotConfig): Promise<void> {
  if (savingSchool.value) return
  note.value = ''
  noteError.value = ''
  const draft = drafts.value[config.school_id]
  const localError = validate(draft)
  if (localError) {
    noteError.value = localError
    return
  }
  savingSchool.value = config.school_id
  try {
    const saved = await updateSchoolPilot(config.school_id, {
      pilot_started_at: draft.started === '' ? null : draft.started,
      pilot_ends_at: draft.ends === '' ? null : draft.ends,
      member_cap: draft.cap.trim() === '' ? null : Number(draft.cap),
      paused: draft.paused,
    })
    const idx = configs.value.findIndex(c => c.school_id === config.school_id)
    if (idx >= 0) configs.value[idx] = saved
    note.value = t('admin.pilot.saved', { school: config.school_id })
    syncDrafts()
  } catch (error) {
    const apiError = error as SafetyApiError
    const key = apiError.code ? CODE_KEYS[apiError.code] : undefined
    noteError.value = key
      ? t(key)
      : t('admin.pilot.errSave', { msg: apiError.message })
  } finally {
    savingSchool.value = null
  }
}

onMounted(async () => {
  if (getAdminToken()) {
    await refresh()
  }
})
</script>

<template>
  <div class="pilot-page">
    <section class="panel">
      <div class="panel-head">
        <div>
          <h2 class="panel-title">{{ t('admin.pilot.title') }}</h2>
          <p class="panel-sub">{{ t('admin.pilot.subtitle') }}</p>
        </div>
        <button type="button" class="ghost-button" :disabled="loading" @click="refresh">
          {{ t('u.refresh') }}
        </button>
      </div>

      <p class="privacy-note">{{ t('admin.pilot.gateNote') }}</p>

      <p v-if="note" class="ok-line" data-testid="pilot-note">{{ note }}</p>
      <p v-if="noteError" class="warn-line" data-testid="pilot-error">{{ noteError }}</p>

      <p v-if="loadError" class="warn-line">{{ loadError }}</p>
      <p v-else-if="loading && configs.length === 0" class="muted-line">{{ t('u.loading') }}</p>
      <p v-else-if="sortedConfigs.length === 0" class="muted-line">{{ t('admin.pilot.empty') }}</p>

      <div v-else class="card-list">
        <article
          v-for="config in sortedConfigs"
          :key="config.school_id"
          class="pilot-card"
          :data-testid="`pilot-card-${config.school_id}`"
        >
          <header class="card-head">
            <div>
              <h3 class="card-school">{{ config.school_name || config.school_id }}</h3>
              <span class="card-id">{{ config.school_id }}</span>
            </div>
            <span
              class="state-pill"
              :class="draftFor(config.school_id)?.paused ? 'state-pill--paused' : 'state-pill--open'"
            >
              {{ draftFor(config.school_id)?.paused
                ? t('admin.pilot.pausedBadge')
                : t('admin.pilot.openBadge') }}
            </span>
          </header>

          <div class="form-grid">
            <label class="field">
              <span class="field-label">{{ t('admin.pilot.colStart') }}</span>
              <input
                v-model="draftFor(config.school_id)!.started"
                type="date"
                class="field-input"
                :data-testid="`pilot-start-${config.school_id}`"
                :aria-label="t('admin.pilot.colStart')"
              >
            </label>
            <label class="field">
              <span class="field-label">{{ t('admin.pilot.colEnd') }}</span>
              <input
                v-model="draftFor(config.school_id)!.ends"
                type="date"
                class="field-input"
                :data-testid="`pilot-end-${config.school_id}`"
                :aria-label="t('admin.pilot.colEnd')"
              >
            </label>
            <label class="field">
              <span class="field-label">{{ t('admin.pilot.colCap') }}</span>
              <input
                v-model="draftFor(config.school_id)!.cap"
                type="number"
                min="1"
                class="field-input"
                :placeholder="t('admin.pilot.capPlaceholder')"
                :data-testid="`pilot-cap-${config.school_id}`"
                :aria-label="t('admin.pilot.colCap')"
              >
              <span class="field-hint">
                {{ t('admin.pilot.capUsage') }} {{ capUsage(config) }}
              </span>
            </label>
            <label class="field field--toggle">
              <span class="field-label">{{ t('admin.pilot.colPaused') }}</span>
              <span class="toggle-line">
                <input
                  v-model="draftFor(config.school_id)!.paused"
                  type="checkbox"
                  class="toggle-box"
                  :data-testid="`pilot-paused-${config.school_id}`"
                  :aria-label="t('admin.pilot.colPaused')"
                >
                <span class="toggle-text">{{ draftFor(config.school_id)!.paused
                  ? t('admin.pilot.pausedBadge')
                  : t('admin.pilot.openBadge') }}</span>
              </span>
              <span class="field-hint">{{ t('admin.pilot.pausedHint') }}</span>
            </label>
          </div>

          <footer class="card-foot">
            <button
              type="button"
              class="primary-button"
              :data-testid="`pilot-save-${config.school_id}`"
              :disabled="savingSchool === config.school_id"
              @click="save(config)"
            >
              {{ savingSchool === config.school_id
                ? t('admin.pilot.saving')
                : t('admin.pilot.save') }}
            </button>
          </footer>
        </article>
      </div>
    </section>
  </div>
</template>

<style scoped>
.pilot-page {
  display: grid;
  gap: 18px;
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

.privacy-note {
  margin: 8px 0 0;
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

.card-list {
  margin-top: 14px;
  display: grid;
  gap: 14px;
}

.pilot-card {
  border: 1px solid var(--color-admin-border-soft);
  border-radius: 14px;
  background: var(--color-admin-surface);
  padding: 16px 18px;
}

.card-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
}

.card-school {
  margin: 0;
  font-size: 14px;
  font-weight: 600;
  color: var(--color-admin-heading);
}

.card-id {
  display: block;
  margin-top: 2px;
  font-size: 11px;
  color: var(--color-admin-text-muted);
  word-break: break-all;
}

.state-pill {
  border-radius: 999px;
  padding: 3px 10px;
  font-size: 12px;
  white-space: nowrap;
}

.state-pill--open {
  background: var(--color-admin-ok-bg);
  color: var(--color-admin-ok);
}

.state-pill--paused {
  background: var(--color-admin-danger-bg);
  color: var(--color-admin-danger);
}

.form-grid {
  margin-top: 14px;
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(180px, 1fr));
  gap: 12px 16px;
}

.field {
  display: grid;
  gap: 4px;
  align-content: start;
}

.field-label {
  font-size: 11px;
  letter-spacing: 0.06em;
  text-transform: uppercase;
  color: var(--color-admin-text-secondary);
}

.field-input {
  border: 1px solid var(--color-admin-border);
  border-radius: 10px;
  background: var(--color-admin-surface-soft);
  padding: 8px 10px;
  font-size: 12.5px;
  font-family: inherit;
  color: var(--color-admin-heading);
  box-sizing: border-box;
}

.field-input:focus {
  outline: none;
  border-color: var(--color-success);
}

.field-hint {
  font-size: 11px;
  color: var(--color-admin-text-muted);
}

.toggle-line {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 8px 0;
}

.toggle-box {
  width: 16px;
  height: 16px;
  accent-color: var(--color-success);
}

.toggle-text {
  font-size: 12.5px;
  color: var(--color-admin-heading);
}

.card-foot {
  margin-top: 14px;
  display: flex;
  justify-content: flex-end;
}

.primary-button {
  border: none;
  border-radius: 999px;
  padding: 8px 18px;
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

.ok-line {
  margin: 10px 0 0;
  font-size: 12.5px;
  color: var(--color-success);
}

.warn-line {
  margin: 10px 0 0;
  font-size: 12.5px;
  line-height: 1.7;
  color: var(--color-admin-danger);
}

.muted-line {
  margin: 8px 0 0;
  font-size: 12.5px;
  color: var(--color-admin-text-muted);
}
</style>
