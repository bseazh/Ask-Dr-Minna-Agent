<script setup lang="ts">
// On-call safety alert desk (Spec 07 M14). Newest alerts first, open incidents
// highlighted, claim / archive actions, 10s polling. An alert only leaves the
// open state here — the parent-facing badge stays honest until someone really
// presses the claim button.
import { onBeforeUnmount, onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { adminLogin, clearAdminToken, getAdminToken, type AdminApiError, type AdminRole } from '../../services/adminKnowledge'
import {
  fetchAlerts,
  updateAlert,
  type AlertList,
  type AlertStatusValue,
  type SafetyAlert,
  type SafetyApiError,
} from '../../services/safetyAdmin'

const { t } = useI18n()

const ROLES: AdminRole[] = ['ops', 'reviewer']
const POLL_MS = 10000

// --- sign-in state ---
const signedIn = ref(false)
const phone = ref('')
const otp = ref('123456')
const role = ref<AdminRole>('ops')
const signingIn = ref(false)
const loginError = ref('')

// --- desk state ---
const alerts = ref<SafetyAlert[]>([])
const loading = ref(false)
const loadError = ref('')
const actingId = ref('')
const noteDrafts = ref<Record<string, string>>({})
const actionMessage = ref('')
const actionError = ref('')
let pollTimer: ReturnType<typeof setInterval> | null = null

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
    signedIn.value = true
    await refresh()
    startPolling()
  }
})

onBeforeUnmount(stopPolling)

async function onLogin(): Promise<void> {
  if (signingIn.value) return
  signingIn.value = true
  loginError.value = ''
  try {
    await adminLogin(phone.value.trim(), otp.value.trim(), role.value)
    signedIn.value = true
    await refresh()
    startPolling()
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
  stopPolling()
  clearAdminToken()
  signedIn.value = false
  alerts.value = []
}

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
</script>

<template>
  <main class="desk-page">
    <header class="desk-header">
      <div>
        <p class="desk-mark">Dr Minna · {{ t('admin.alerts.deskMark') }}</p>
        <h1 class="desk-title">{{ t('admin.alerts.title') }}</h1>
      </div>
      <button v-if="signedIn" type="button" class="ghost-button" @click="signOut">
        {{ t('admin.alerts.signOut') }}
      </button>
    </header>

    <section v-if="!signedIn" class="card">
      <h2 class="card-title">{{ t('admin.alerts.signInTitle') }}</h2>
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
        {{ signingIn ? t('admin.alerts.signingIn') : t('admin.alerts.enterDesk') }}
      </button>
    </section>

    <template v-else>
      <div class="toolbar">
        <span class="toolbar-note">{{ t('admin.alerts.autoRefreshNote') }}</span>
        <button type="button" class="ghost-button" :disabled="loading" @click="refresh">
          {{ t('u.refresh') }}
        </button>
      </div>

      <p v-if="loadError" class="warn-line">{{ loadError }}</p>
      <p v-else-if="alerts.length === 0" class="muted-line">
        {{ t('admin.alerts.empty') }}
      </p>

      <ul v-else class="alert-list">
        <li
          v-for="alert in alerts"
          :key="alert.id"
          class="alert-card"
          :class="{ 'alert-card--open': alert.status === 'open' }"
        >
          <div class="alert-top">
            <span class="status-pill" :class="`status-pill--${alert.status}`">{{ statusLabel(alert.status) }}</span>
            <span class="alert-reason">{{ reasonLabel(alert.trigger_category) }}</span>
          </div>
          <p class="alert-meta">
            {{ sourceLabel(alert.source) }} · {{ alert.school_id }} · {{ alert.created_at?.slice(5, 16).replace('T', ' ') }}
          </p>
          <p class="alert-meta mono">{{ t('admin.alerts.ref') }} {{ alert.id }}</p>
          <p v-if="alert.handled_by" class="alert-meta">
            {{ t('admin.alerts.claimedBy') }} {{ alert.handled_by }}
            <template v-if="alert.acknowledged_at"> · {{ alert.acknowledged_at.slice(5, 16).replace('T', ' ') }}</template>
          </p>

          <label v-if="alert.status === 'open'" class="field">
            <span class="field-label">{{ t('admin.alerts.noteLabel') }}</span>
            <input v-model="noteDrafts[alert.id]" type="text" class="text-input" />
          </label>

          <div class="alert-actions">
            <button
              v-if="alert.status === 'open'"
              type="button"
              class="primary-button"
              :disabled="actingId === alert.id"
              @click="act(alert, 'acknowledged')"
            >
              {{ t('admin.alerts.claim') }}
            </button>
            <button
              v-if="alert.status !== 'resolved'"
              type="button"
              class="ghost-button"
              :disabled="actingId === alert.id"
              @click="act(alert, 'resolved')"
            >
              {{ t('admin.alerts.archive') }}
            </button>
          </div>
        </li>
      </ul>

      <p v-if="actionMessage" class="ok-line">{{ actionMessage }}</p>
      <p v-if="actionError" class="warn-line">{{ actionError }}</p>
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

.alert-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: grid;
  gap: 10px;
}

.alert-card {
  border: 1px solid #dfe5d9;
  border-radius: 16px;
  background: #fffdf5;
  padding: 14px 16px;
}

.alert-card--open {
  border-color: #e2c3ac;
  background: #fbf1e6;
}

.alert-top {
  display: flex;
  align-items: center;
  gap: 10px;
}

.alert-reason {
  font-size: 15px;
  font-weight: 600;
  color: #294d39;
}

.alert-meta {
  margin: 8px 0 0;
  font-size: 12px;
  color: #6b7a6f;
}

.alert-meta.mono,
.mono {
  font-family: 'Azeret Mono', ui-monospace, monospace;
  font-size: 11px;
  word-break: break-all;
}

.alert-actions {
  display: flex;
  gap: 10px;
  margin-top: 12px;
}

.primary-button {
  flex: 1;
  border: none;
  border-radius: 999px;
  padding: 11px 16px;
  font-size: 14px;
  font-family: inherit;
  color: #fffdf5;
  background: #3d5d49;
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

.status-pill {
  border-radius: 999px;
  padding: 3px 10px;
  font-size: 12px;
}

.status-pill--open {
  background: #f5e7e0;
  color: #a4553f;
}

.status-pill--acknowledged {
  background: #e6efe4;
  color: #3d6b4f;
}

.status-pill--resolved {
  background: #f1eee0;
  color: #7a6f4e;
}

.muted-line,
.warn-line,
.ok-line {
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

.ok-line {
  color: #3d6b4f;
}
</style>
