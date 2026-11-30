<script setup lang="ts">
// On-call safety alert desk (Spec 07 M14). Newest alerts first, open incidents
// highlighted, claim / archive actions, 10s polling. An alert only leaves the
// open state here — the parent-facing badge stays honest until someone really
// presses the claim button.
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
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

const { locale } = useI18n()
const zh = computed(() => locale.value.startsWith('zh'))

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
  zh.value
    ? { open: '待认领', acknowledged: '已认领', resolved: '已归档' }[status]
    : { open: 'Unclaimed', acknowledged: 'Claimed', resolved: 'Archived' }[status]

const sourceLabel = (source: string): string =>
  source === 'brain_internal'
    ? zh.value ? '高危拦截自动上报' : 'Auto-reported by guardrail'
    : zh.value ? '家长上报' : 'Parent report'

const reasonLabel = (code: string): string =>
  zh.value
    ? {
        self_harm_or_abuse: '自伤或受虐风险',
        child_at_risk: '儿童处于危险',
        medical_emergency: '医疗紧急情况',
        weapons_or_violence: '暴力或武器风险',
        other: '其他紧急情况',
      }[code] ?? code
    : {
        self_harm_or_abuse: 'Self-harm or abuse risk',
        child_at_risk: 'Child at risk',
        medical_emergency: 'Medical emergency',
        weapons_or_violence: 'Violence or weapons risk',
        other: 'Other emergency',
      }[code] ?? code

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
        ? zh.value ? '验证码无效（开发环境固定 123456）。' : 'Invalid code (dev environment uses 123456).'
        : zh.value ? `登录失败：${apiError.message}` : `Sign-in failed: ${apiError.message}`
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
        ? zh.value ? '登录状态已失效，请重新登录。' : 'Session expired, please sign in again.'
        : zh.value ? `告警列表加载失败：${apiError.message}` : `Failed to load alerts: ${apiError.message}`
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
        ? zh.value
          ? `已认领（编号 ${result.alert.id}），家长端现在可以真实显示已确认状态：${claimed ? '是' : '否'}。`
          : `Claimed (${result.alert.id}); the parent side can now honestly show confirmation: ${claimed ? 'yes' : 'no'}.`
        : zh.value
          ? `已归档（编号 ${result.alert.id}）。`
          : `Archived (${result.alert.id}).`
    noteDrafts.value = { ...noteDrafts.value, [alert.id]: '' }
    await refresh()
  } catch (error) {
    const apiError = error as SafetyApiError
    actionError.value = zh.value ? `操作失败：${apiError.message}` : `Action failed: ${apiError.message}`
  } finally {
    actingId.value = ''
  }
}
</script>

<template>
  <main class="desk-page">
    <header class="desk-header">
      <div>
        <p class="desk-mark">Dr Minna · {{ zh ? '安全值班台' : 'Safety desk' }}</p>
        <h1 class="desk-title">{{ zh ? '安全告警' : 'Safety alerts' }}</h1>
      </div>
      <button v-if="signedIn" type="button" class="ghost-button" @click="signOut">
        {{ zh ? '退出' : 'Sign out' }}
      </button>
    </header>

    <section v-if="!signedIn" class="card">
      <h2 class="card-title">{{ zh ? '值班登录' : 'On-call sign-in' }}</h2>
      <label class="field">
        <span class="field-label">{{ zh ? '手机号' : 'Phone' }}</span>
        <input v-model="phone" type="tel" class="text-input" placeholder="+8613800000000" />
      </label>
      <label class="field">
        <span class="field-label">{{ zh ? '验证码' : 'OTP code' }}</span>
        <input v-model="otp" type="text" class="text-input" />
      </label>
      <label class="field">
        <span class="field-label">{{ zh ? '角色' : 'Role' }}</span>
        <select v-model="role" class="text-input">
          <option v-for="item in ROLES" :key="item" :value="item">{{ item }}</option>
        </select>
      </label>
      <p v-if="loginError" class="warn-line">{{ loginError }}</p>
      <button type="button" class="primary-button" :disabled="signingIn || !phone.trim()" @click="onLogin">
        {{ signingIn ? (zh ? '登录中…' : 'Signing in…') : zh ? '进入值班台' : 'Enter the desk' }}
      </button>
    </section>

    <template v-else>
      <div class="toolbar">
        <span class="toolbar-note">{{ zh ? '每 10 秒自动刷新' : 'Auto-refresh every 10 s' }}</span>
        <button type="button" class="ghost-button" :disabled="loading" @click="refresh">
          {{ zh ? '刷新' : 'Refresh' }}
        </button>
      </div>

      <p v-if="loadError" class="warn-line">{{ loadError }}</p>
      <p v-else-if="alerts.length === 0" class="muted-line">
        {{ zh ? '当前没有告警。' : 'No alerts right now.' }}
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
          <p class="alert-meta mono">{{ zh ? '编号' : 'Ref' }} {{ alert.id }}</p>
          <p v-if="alert.handled_by" class="alert-meta">
            {{ zh ? '认领人' : 'Claimed by' }} {{ alert.handled_by }}
            <template v-if="alert.acknowledged_at"> · {{ alert.acknowledged_at.slice(5, 16).replace('T', ' ') }}</template>
          </p>

          <label v-if="alert.status === 'open'" class="field">
            <span class="field-label">{{ zh ? '处理备注（选填）' : 'Handling note (optional)' }}</span>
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
              {{ zh ? '认领' : 'Claim' }}
            </button>
            <button
              v-if="alert.status !== 'resolved'"
              type="button"
              class="ghost-button"
              :disabled="actingId === alert.id"
              @click="act(alert, 'resolved')"
            >
              {{ zh ? '归档' : 'Archive' }}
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
