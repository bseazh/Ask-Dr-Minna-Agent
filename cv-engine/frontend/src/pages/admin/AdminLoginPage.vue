<script setup lang="ts">
// Wave 6 admin workbench sign-in: account + password (default demo account
// admin / MinnaAdmin2026!). Successful login lands on the requested workbench
// page, defaulting to the knowledge desk.
import { ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import { adminPasswordLogin, getAdminToken, type AdminApiError } from '../../services/adminKnowledge'

const { t } = useI18n()
const router = useRouter()
const route = useRoute()

// Wave 11: the demo credentials hint and one-tap chips can be switched off
// for the public release with VITE_SHOW_DEMO_HINTS=false — zero code changes.
const showDemoHints = import.meta.env.VITE_SHOW_DEMO_HINTS !== 'false'

const account = ref('')
const password = ref('')
const showPassword = ref(false)
const signingIn = ref(false)
const errorMessage = ref('')

function friendlyError(error: unknown): string {
  const apiError = error as AdminApiError
  if (apiError?.code === 'INVALID_CREDENTIALS') return t('admin.login.errInvalidCredentials')
  if (apiError?.code === 'ACCOUNT_SUSPENDED') return t('admin.login.errSuspended')
  if (apiError?.status === 0) return t('u.netOffline')
  return t('admin.login.errDefault', { msg: apiError?.message ?? '' })
}

async function onLogin(): Promise<void> {
  if (signingIn.value) return
  errorMessage.value = ''
  if (!account.value.trim() || !password.value) {
    errorMessage.value = t('admin.login.errMissing')
    return
  }
  signingIn.value = true
  try {
    await adminPasswordLogin(account.value.trim(), password.value)
    // Spec 16 M-B2: the upload center is the default landing workbench.
    const redirect = typeof route.query.redirect === 'string' ? route.query.redirect : ''
    void router.push(redirect.startsWith('/admin') ? redirect : '/admin/upload')
  } catch (error) {
    errorMessage.value = friendlyError(error)
  } finally {
    signingIn.value = false
  }
}

function goParentLogin(): void {
  void router.push('/login')
}

// Wave 8-B demo chips: seed the form and sign in with one tap. Bypasses the
// inline validation since the chips always carry complete credentials.
async function quickFill(chipAccount: string, chipPassword: string): Promise<void> {
  if (signingIn.value) return
  account.value = chipAccount
  password.value = chipPassword
  await onLogin()
}
</script>

<template>
  <main class="admin-login-page">
    <section class="login-panel">
      <div class="panel-side">
        <p class="side-mark">Ask Dr Minna</p>
        <h2 class="side-title">{{ t('admin.login.sideTitle') }}</h2>
        <p class="side-copy">{{ t('admin.login.sideCopy') }}</p>
        <ul class="side-list">
          <li>{{ t('admin.login.sidePoint1') }}</li>
          <li>{{ t('admin.login.sidePoint2') }}</li>
          <li>{{ t('admin.login.sidePoint3') }}</li>
        </ul>
      </div>

      <div class="panel-form">
        <p class="form-mark">{{ t('admin.login.formMark') }}</p>
        <h1 class="form-title">{{ t('admin.login.title') }}</h1>

        <template v-if="getAdminToken()">
          <p class="ok-line">{{ t('admin.login.alreadySignedIn') }}</p>
          <button type="button" class="submit-button" @click="router.push('/admin/upload')">
            {{ t('admin.login.enterWorkbench') }}
          </button>
        </template>

        <form v-else class="login-form" @submit.prevent="onLogin">
          <label class="field">
            <span class="field-label">{{ t('admin.login.accountLabel') }}</span>
            <input
              v-model="account"
              type="text"
              autocomplete="username"
              :placeholder="showDemoHints ? 'admin' : ''"
              class="field-input"
            >
          </label>

          <label class="field">
            <span class="field-label">{{ t('admin.login.passwordLabel') }}</span>
            <div class="password-row">
              <input
                v-model="password"
                :type="showPassword ? 'text' : 'password'"
                autocomplete="current-password"
                :placeholder="t('admin.login.passwordPlaceholder')"
                class="field-input"
              >
              <button type="button" class="toggle-visibility" @click="showPassword = !showPassword">
                {{ showPassword ? t('admin.login.hide') : t('admin.login.show') }}
              </button>
            </div>
          </label>

          <p v-if="errorMessage" class="error-line">{{ errorMessage }}</p>

          <button type="submit" :disabled="signingIn" class="submit-button">
            {{ signingIn ? t('u.signingIn') : t('admin.login.signIn') }}
          </button>

          <p v-if="showDemoHints" class="dev-hint">{{ t('admin.login.devHint') }}</p>

          <div v-if="showDemoHints" class="quick-fill">
            <p class="quick-mark">{{ t('admin.login.quickFillMark') }}</p>
            <div class="quick-chips">
              <button type="button" class="chip" @click="quickFill('admin', 'MinnaAdmin2026!')">
                {{ t('admin.login.quickAdmin') }}
              </button>
              <button type="button" class="chip" @click="quickFill('reviewer', 'MinnaReview2026!')">
                {{ t('admin.login.quickReviewer') }}
              </button>
            </div>
          </div>

          <button type="button" class="link-button" @click="goParentLogin">
            {{ t('admin.login.parentEntry') }}
          </button>
        </form>
      </div>
    </section>
  </main>
</template>

<style scoped>
.admin-login-page {
  min-height: 100vh;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 32px 20px;
  background: #f2f4ec;
  color: #2b4b3a;
  font-family: 'Noto Serif SC', 'Songti SC', serif;
  box-sizing: border-box;
}

.login-panel {
  display: grid;
  grid-template-columns: minmax(280px, 380px) minmax(320px, 420px);
  width: 100%;
  max-width: 860px;
  background: #1b4332;
  border-radius: 22px;
  overflow: hidden;
  box-shadow: 0 24px 60px rgba(27, 67, 50, 0.25);
}

.panel-side {
  padding: 36px 30px;
  color: #e8f0e6;
  display: flex;
  flex-direction: column;
}

.side-mark {
  margin: 0 0 14px;
  font-family: 'Azeret Mono', ui-monospace, monospace;
  font-size: 11px;
  letter-spacing: 0.18em;
  text-transform: uppercase;
  color: rgba(232, 240, 230, 0.65);
}

.side-title {
  margin: 0 0 10px;
  font-size: 24px;
  line-height: 1.3;
  color: #fdfdf8;
  font-weight: 600;
}

.side-copy {
  margin: 0 0 18px;
  font-size: 13px;
  line-height: 1.7;
  color: rgba(232, 240, 230, 0.8);
}

.side-list {
  margin: auto 0 0;
  padding: 0;
  list-style: none;
  display: grid;
  gap: 8px;
  font-size: 12.5px;
  color: rgba(232, 240, 230, 0.78);
}

.side-list li {
  padding-left: 16px;
  position: relative;
}

.side-list li::before {
  content: '';
  position: absolute;
  left: 0;
  top: 0.55em;
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: #74c69d;
}

.panel-form {
  background: #fffdf5;
  padding: 36px 34px 30px;
}

.form-mark {
  margin: 0 0 8px;
  font-family: 'Azeret Mono', ui-monospace, monospace;
  font-size: 11px;
  letter-spacing: 0.18em;
  text-transform: uppercase;
  color: #7d8b80;
}

.form-title {
  margin: 0 0 20px;
  font-size: 21px;
  color: #294d39;
  font-weight: 600;
}

.login-form {
  display: grid;
  gap: 14px;
}

.field {
  display: block;
}

.field-label {
  display: block;
  margin-bottom: 5px;
  font-size: 12.5px;
  color: #6b7a6f;
}

.field-input {
  width: 100%;
  border: 1px solid #dfe5d9;
  border-radius: 12px;
  background: #fafbf6;
  padding: 10px 12px;
  font-family: inherit;
  font-size: 14px;
  color: #294d39;
  box-sizing: border-box;
  outline: none;
}

.field-input:focus {
  border-color: #2d6a4f;
}

.password-row {
  display: flex;
  gap: 8px;
}

.toggle-visibility {
  flex: none;
  border: 1px solid #dfe5d9;
  border-radius: 12px;
  background: #fafbf6;
  color: #3d5d49;
  font-family: inherit;
  font-size: 12.5px;
  padding: 10px 12px;
  cursor: pointer;
}

.error-line {
  margin: 0;
  font-size: 12.5px;
  color: #a8433f;
}

.ok-line {
  margin: 0 0 12px;
  font-size: 13px;
  color: #2e594a;
}

.submit-button {
  width: 100%;
  border: none;
  border-radius: 999px;
  padding: 12px 16px;
  font-size: 15px;
  font-family: inherit;
  color: #fffdf5;
  background: #2d6a4f;
  cursor: pointer;
}

.submit-button:disabled {
  opacity: 0.5;
}

.submit-button:active {
  background: #1b4332;
}

.dev-hint {
  margin: 0;
  font-family: 'Azeret Mono', ui-monospace, monospace;
  font-size: 11px;
  color: #7d8b80;
}

.quick-fill {
  border-top: 1px solid #e6ebe0;
  padding-top: 10px;
}

.quick-mark {
  margin: 0 0 8px;
  font-size: 11px;
  color: #7d8b80;
}

.quick-chips {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}

.chip {
  border: 1px solid #c9d6cb;
  border-radius: 999px;
  background: #f4f8ef;
  color: #3d5d49;
  font-family: inherit;
  font-size: 12px;
  padding: 7px 12px;
  cursor: pointer;
}

.chip:hover {
  background: #eaf1e3;
}

.chip:active {
  background: #dfe9d6;
}

.link-button {
  border: none;
  background: transparent;
  font-family: inherit;
  font-size: 12.5px;
  color: #445c4e;
  text-decoration: underline;
  text-underline-offset: 3px;
  padding: 0;
  justify-self: start;
  cursor: pointer;
}
</style>
