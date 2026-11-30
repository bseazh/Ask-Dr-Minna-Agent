<script setup lang="ts">
// Pilot school aggregates (Spec 07 M13). Numbers only by contract: the backend
// response carries no phone numbers and no conversation content, and this page
// renders exactly those counters.
import { computed, onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { adminLogin, clearAdminToken, getAdminToken, type AdminApiError, type AdminRole } from '../../services/adminKnowledge'
import {
  fetchSchoolsSummary,
  type SchoolSummaryRow,
  type SafetyApiError,
  type SchoolsSummary,
} from '../../services/safetyAdmin'

const { locale } = useI18n()
const zh = computed(() => locale.value.startsWith('zh'))

const ROLES: AdminRole[] = ['ops', 'reviewer']

const signedIn = ref(false)
const phone = ref('')
const otp = ref('123456')
const role = ref<AdminRole>('ops')
const signingIn = ref(false)
const loginError = ref('')

const summary = ref<SchoolsSummary | null>(null)
const loading = ref(false)
const loadError = ref('')

const rows = computed<{ school_id: string; row: SchoolSummaryRow }[]>(() => {
  const schools = summary.value?.schools ?? {}
  return Object.keys(schools)
    .sort()
    .map(school_id => ({ school_id, row: schools[school_id] }))
})

const columns = computed<{ key: keyof SchoolSummaryRow; zh: string; en: string }[]>(() => [
  { key: 'parent_count', zh: '家长数', en: 'Parents' },
  { key: 'session_count', zh: '会话数', en: 'Sessions' },
  { key: 'billable_seconds', zh: '计费秒数', en: 'Billable s' },
  { key: 'manual_topup_seconds', zh: '人工入账秒数', en: 'Manual top-up s' },
  { key: 'manual_topup_count', zh: '人工入账笔数', en: 'Top-ups' },
  { key: 'open_alert_count', zh: '未认领告警', en: 'Open alerts' },
])

const minutes = (seconds: number): number => Math.round(seconds / 60)

onMounted(async () => {
  if (getAdminToken()) {
    signedIn.value = true
    await refresh()
  }
})

async function onLogin(): Promise<void> {
  if (signingIn.value) return
  signingIn.value = true
  loginError.value = ''
  try {
    await adminLogin(phone.value.trim(), otp.value.trim(), role.value)
    signedIn.value = true
    await refresh()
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
  clearAdminToken()
  signedIn.value = false
  summary.value = null
}

async function refresh(): Promise<void> {
  loading.value = true
  loadError.value = ''
  try {
    summary.value = await fetchSchoolsSummary()
  } catch (error) {
    const apiError = error as SafetyApiError
    loadError.value =
      apiError.status === 401
        ? zh.value ? '登录状态已失效，请重新登录。' : 'Session expired, please sign in again.'
        : zh.value ? `汇总加载失败：${apiError.message}` : `Failed to load the summary: ${apiError.message}`
  } finally {
    loading.value = false
  }
}
</script>

<template>
  <main class="desk-page">
    <header class="desk-header">
      <div>
        <p class="desk-mark">Dr Minna · {{ zh ? '试点学校' : 'Pilot schools' }}</p>
        <h1 class="desk-title">{{ zh ? '学校汇总' : 'School summary' }}</h1>
      </div>
      <button v-if="signedIn" type="button" class="ghost-button" @click="signOut">
        {{ zh ? '退出' : 'Sign out' }}
      </button>
    </header>

    <section v-if="!signedIn" class="card">
      <h2 class="card-title">{{ zh ? '运营登录' : 'Ops sign-in' }}</h2>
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
        {{ signingIn ? (zh ? '登录中…' : 'Signing in…') : zh ? '查看汇总' : 'View summary' }}
      </button>
    </section>

    <template v-else>
      <p class="privacy-note">
        {{ zh
          ? '本页只显示学校维度的汇总数字，不含任何家长或孩子的个人信息。'
          : 'This page shows school-level counters only, with no parent or child personal data.' }}
      </p>

      <div class="toolbar">
        <span class="toolbar-note">
          {{ summary ? `${zh ? '生成于' : 'Generated'} ${summary.generated_at.slice(11, 19)} UTC` : '' }}
        </span>
        <button type="button" class="ghost-button" :disabled="loading" @click="refresh">
          {{ zh ? '刷新' : 'Refresh' }}
        </button>
      </div>

      <p v-if="loadError" class="warn-line">{{ loadError }}</p>
      <p v-else-if="rows.length === 0" class="muted-line">{{ zh ? '还没有可汇总的数据。' : 'No data to aggregate yet.' }}</p>

      <div v-else class="table-wrap">
        <table class="summary-table">
          <thead>
            <tr>
              <th scope="col">{{ zh ? '学校' : 'School' }}</th>
              <th v-for="col in columns" :key="col.key" scope="col">{{ zh ? col.zh : col.en }}</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="entry in rows" :key="entry.school_id">
              <th scope="row">{{ entry.school_id }}</th>
              <td v-for="col in columns" :key="col.key">{{ entry.row[col.key] }}</td>
            </tr>
          </tbody>
        </table>
      </div>

      <section v-if="rows.length > 0" class="card-list">
        <article v-for="entry in rows" :key="`card-${entry.school_id}`" class="school-card">
          <h2 class="school-name">{{ entry.school_id }}</h2>
          <dl class="school-metrics">
            <div v-for="col in columns" :key="col.key" class="metric">
              <dt>{{ zh ? col.zh : col.en }}</dt>
              <dd>
                {{ col.key === 'billable_seconds' || col.key === 'manual_topup_seconds'
                  ? `${minutes(entry.row[col.key])} ${zh ? '分钟' : 'min'}`
                  : entry.row[col.key] }}
              </dd>
            </div>
          </dl>
        </article>
      </section>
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

.privacy-note {
  margin: 0 0 12px;
  border: 1px solid #dfe5d9;
  border-left-width: 3px;
  border-left-color: #3d5d49;
  border-radius: 12px;
  background: #fffdf5;
  padding: 10px 12px;
  font-size: 12px;
  line-height: 1.7;
  color: #6b7a6f;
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

.table-wrap {
  overflow-x: auto;
  border: 1px solid #dfe5d9;
  border-radius: 14px;
  background: #fffdf5;
}

.summary-table {
  width: 100%;
  min-width: 560px;
  border-collapse: collapse;
  font-size: 12px;
}

.summary-table th,
.summary-table td {
  border-bottom: 1px solid #eef0e6;
  padding: 8px 10px;
  text-align: right;
  white-space: nowrap;
}

.summary-table thead th {
  font-family: 'Azeret Mono', ui-monospace, monospace;
  font-size: 10px;
  letter-spacing: 0.06em;
  text-transform: uppercase;
  color: #6b7a6f;
  font-weight: 500;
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

.card-list {
  margin-top: 16px;
  display: grid;
  gap: 10px;
}

.school-card {
  border: 1px solid #dfe5d9;
  border-radius: 16px;
  background: #fffdf5;
  padding: 14px 16px;
}

.school-name {
  margin: 0;
  font-size: 16px;
  font-weight: 600;
  color: #294d39;
}

.school-metrics {
  margin: 10px 0 0;
  display: grid;
  gap: 6px;
}

.metric {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 8px;
}

.metric dt {
  font-size: 12px;
  color: #6b7a6f;
}

.metric dd {
  margin: 0;
  font-family: 'Azeret Mono', ui-monospace, monospace;
  font-size: 13px;
  color: #294d39;
}

.muted-line,
.warn-line {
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

.primary-button {
  width: 100%;
  border: none;
  border-radius: 999px;
  padding: 12px 16px;
  font-size: 14px;
  font-family: inherit;
  color: #fffdf5;
  background: #3d5d49;
  cursor: pointer;
}

.primary-button:disabled {
  opacity: 0.55;
}
</style>
