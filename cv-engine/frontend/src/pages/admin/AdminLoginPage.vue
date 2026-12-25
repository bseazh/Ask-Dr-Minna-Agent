<script setup lang="ts">
// Wave 6 admin workbench sign-in: account (username or phone) + password.
// Successful login lands on the requested workbench page, defaulting to the
// upload center. WP2 step 9 removed the demo chips and the written-down
// credentials — accounts are seeded at startup / via bootstrap_staff.py.
import { ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import { adminPasswordLogin, getAdminToken, type AdminApiError } from '../../services/adminKnowledge'

const { t } = useI18n()
const router = useRouter()
const route = useRoute()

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
              placeholder=""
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
  background: var(--color-admin-login-page);
  color: var(--color-admin-login-text);
  font-family: 'Noto Serif SC', 'Songti SC', serif;
  box-sizing: border-box;
}

.login-panel {
  display: grid;
  grid-template-columns: minmax(280px, 380px) minmax(320px, 420px);
  width: 100%;
  max-width: 860px;
  background: var(--color-admin-deep);
  border-radius: 22px;
  overflow: hidden;
  box-shadow: 0 24px 60px rgba(27, 67, 50, 0.25);
}

.panel-side {
  padding: 36px 30px;
  color: var(--color-admin-login-side-text);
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
  color: var(--color-admin-login-side-title);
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
  background: var(--color-success-on-dark);
}

.panel-form {
  background: var(--color-admin-surface);
  padding: 36px 34px 30px;
}

.form-mark {
  margin: 0 0 8px;
  font-family: 'Azeret Mono', ui-monospace, monospace;
  font-size: 11px;
  letter-spacing: 0.18em;
  text-transform: uppercase;
  color: var(--color-admin-text-muted);
}

.form-title {
  margin: 0 0 20px;
  font-size: 21px;
  color: var(--color-admin-heading);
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
  color: var(--color-admin-text-secondary);
}

.field-input {
  width: 100%;
  border: 1px solid var(--color-admin-border);
  border-radius: 12px;
  background: var(--color-admin-surface-soft);
  padding: 10px 12px;
  font-family: inherit;
  font-size: 14px;
  color: var(--color-admin-heading);
  box-sizing: border-box;
  outline: none;
}

.field-input:focus {
  border-color: var(--color-success);
}

.password-row {
  display: flex;
  gap: 8px;
}

.toggle-visibility {
  flex: none;
  border: 1px solid var(--color-admin-border);
  border-radius: 12px;
  background: var(--color-admin-surface-soft);
  color: var(--color-admin-btn-text);
  font-family: inherit;
  font-size: 12.5px;
  padding: 10px 12px;
  cursor: pointer;
}

.error-line {
  margin: 0;
  font-size: 12.5px;
  color: var(--color-admin-login-error);
}

.ok-line {
  margin: 0 0 12px;
  font-size: 13px;
  color: var(--color-admin-login-ok);
}

.submit-button {
  width: 100%;
  border: none;
  border-radius: 999px;
  padding: 12px 16px;
  font-size: 15px;
  font-family: inherit;
  color: var(--color-admin-surface);
  background: var(--color-success);
  cursor: pointer;
}

.submit-button:disabled {
  opacity: 0.5;
}

.submit-button:active {
  background: var(--color-admin-deep);
}

.link-button {
  border: none;
  background: transparent;
  font-family: inherit;
  font-size: 12.5px;
  color: var(--color-admin-text-body);
  text-decoration: underline;
  text-underline-offset: 3px;
  padding: 0;
  justify-self: start;
  cursor: pointer;
}
</style>
