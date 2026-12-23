<script setup lang="ts">
// Parent sign-in & sign-up (WP2 step 9): photo + brand header, two tabs.
//  Tab 1 password login (default) - phone number + password; a forgot-
//      password hint points at the school's ops contact for a reset.
//  Tab 2 registration - exactly three fields: phone, password, school invite
//      code. The school comes from the invite code, not from the form.
// The demo quick-fill chips, the OTP tab and the staff entry are deleted
// (WP2 step 9: deleted code, not a switch) — as are the write-back wrappers
// sendSmsCode / verifySmsCode in parentAuth.ts.
import { computed, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import {
  parentPasswordLogin,
  registerParentAccount,
  setParentToken,
  type ParentApiError,
  type SmsVerifyResponse,
} from '../../services/parentAuth'
import { isWeakPassword } from '../../utils/passwordRules'
import portraitUrl from '../../assets/brand/dr-minna-portrait.jpg'

const { t } = useI18n()
const router = useRouter()
const route = useRoute()

// Disclaimer sheet: the footer line is clickable and opens the full copy.
const disclaimerOpen = ref(false)

type LoginMode = 'password' | 'register'
const mode = ref<LoginMode>('password')

const submitting = ref(false)
const errorMessage = ref('')
const infoMessage = ref('')

function switchMode(next: LoginMode) {
  if (mode.value === next) return
  mode.value = next
  errorMessage.value = ''
  infoMessage.value = ''
}

// --- shared helpers ---------------------------------------------------------

/** Strip spaces and dashes the parent may have typed while dictating. */
function digitsOnly(raw: string): string {
  return raw.replace(/[\s-]/g, '')
}

/**
 * Pasted full E.164 numbers are common: detect a leading +86/+852/+853 and
 * peel it off into the country-code dropdown instead of failing validation.
 */
function splitPastedE164(raw: string): { cc: string | null; digits: string } {
  const compact = digitsOnly(raw)
  for (const cc of ['+853', '+852', '+86']) {
    if (compact.startsWith(cc)) return { cc, digits: compact.slice(cc.length) }
  }
  return { cc: null, digits: compact }
}

function isMainlandMobile(digits: string): boolean {
  return /^1[3-9]\d{9}$/.test(digits)
}

function isHkMoMobile(digits: string): boolean {
  return /^\d{8}$/.test(digits)
}

function localPhoneValid(countryCode: string, digits: string): boolean {
  return countryCode === '+86' ? isMainlandMobile(digits) : isHkMoMobile(digits)
}

function enterApp(res: SmsVerifyResponse) {
  setParentToken(res.access_token)
  const redirect = typeof route.query.redirect === 'string' ? route.query.redirect : ''
  // Carry the redirect hint through the consent gate so the parent lands where
  // they were heading before being stopped; otherwise the home page.
  const target = res.needs_consent
    ? { path: '/consent', query: redirect ? { redirect } : {} }
    : redirect || '/parent'
  void router.push(target)
}

function friendlyError(error: unknown): string {
  const apiError = error as ParentApiError
  switch (apiError?.code) {
    case 'INVALID_CREDENTIALS':
      return t('parent.login.errBadCredentials')
    case 'ACCOUNT_SUSPENDED':
      return t('parent.login.errSuspended')
    case 'ACCOUNT_DELETING':
      return t('parent.login.errDeleting')
    case 'ACCOUNT_DELETED':
      return t('parent.login.errDeleted')
    case 'TOO_MANY_ATTEMPTS':
      return t('parent.login.errLocked')
    case 'INVALID_PHONE_FORMAT':
      return t('parent.login.errInvalidPhoneFormat')
    default:
      if (apiError?.status === 0) return t('u.netOffline')
      return t('parent.login.errDefault')
  }
}

// --- tab 1: password login --------------------------------------------------

const account = ref('')
const password = ref('')
const showPassword = ref(false)

async function submitPasswordLogin() {
  errorMessage.value = ''
  infoMessage.value = ''
  if (!account.value.trim()) {
    errorMessage.value = t('parent.login.errAccountRequired')
    return
  }
  if (!password.value) {
    errorMessage.value = t('parent.login.errPasswordRequired')
    return
  }
  submitting.value = true
  try {
    enterApp(await parentPasswordLogin(account.value.trim(), password.value))
  } catch (error) {
    errorMessage.value = friendlyError(error)
  } finally {
    submitting.value = false
  }
}

// --- tab 2: registration (three fields: phone / password / invite code) -----

const countryCode = ref<string>('+86')
const regPhone = ref('')
const regDigits = computed(() => digitsOnly(regPhone.value))
const regPhoneReady = computed(() => localPhoneValid(countryCode.value, regDigits.value))
const regPassword = ref('')
const regInvite = ref('')
const registering = ref(false)

const phoneFormatHint = computed(() =>
  countryCode.value === '+86'
    ? t('parent.login.phoneHint11')
    : t('parent.login.phoneHint8'),
)

function onRegPhoneInput() {
  const { cc, digits } = splitPastedE164(regPhone.value)
  if (cc) {
    countryCode.value = cc
    regPhone.value = digits
  }
}

async function onRegister() {
  errorMessage.value = ''
  infoMessage.value = ''
  if (!regPhoneReady.value) {
    errorMessage.value = t('parent.login.phoneSoftInvalid')
    return
  }
  if (isWeakPassword(regPassword.value)) {
    errorMessage.value = t('parent.login.errPasswordWeak')
    return
  }
  if (regInvite.value.trim().length < 8) {
    errorMessage.value = t('parent.login.inviteTooShort')
    return
  }
  registering.value = true
  try {
    enterApp(
      await registerParentAccount({
        phone: regDigits.value,
        country_code: countryCode.value,
        password: regPassword.value,
        invite_code: regInvite.value.trim(),
      }),
    )
  } catch (error) {
    errorMessage.value = friendlyRegisterError(error)
  } finally {
    registering.value = false
  }
}

function friendlyRegisterError(error: unknown): string {
  const apiError = error as ParentApiError
  switch (apiError?.code) {
    case 'INVALID_INVITE_CODE':
      return t('parent.login.errInviteInvalid')
    case 'INVITE_EXPIRED':
      return t('parent.login.errInviteExpired')
    case 'INVITE_EXHAUSTED':
      return t('parent.login.errInviteExhausted')
    case 'PHONE_ALREADY_REGISTERED':
      return t('parent.login.errPhoneRegistered')
    case 'PASSWORD_TOO_WEAK':
      return t('parent.login.errPasswordWeak')
    case 'INVALID_PHONE_FORMAT':
      return t('parent.login.errInvalidPhoneFormat')
    default:
      if (apiError?.status === 0) return t('u.netOffline')
      return t('parent.login.errRegisterDefault')
  }
}
</script>

<template>
  <main class="login-page">
    <div class="login-shell">
      <header class="brand-hero">
        <p class="brand-wordmark">Ask Dr Minna</p>
        <img class="brand-portrait" :src="portraitUrl" :alt="t('parent.login.portraitAlt')">
      </header>
      <section class="login-card">
      <h1 class="login-title">{{ t('parent.login.title') }}</h1>
      <p class="login-sub">{{ t('parent.login.subtitle') }}</p>

      <div class="mode-tabs" role="tablist" :aria-label="t('parent.login.modeAria')">
        <button
          type="button"
          role="tab"
          class="mode-tab"
          :class="{ 'mode-tab--active': mode === 'password' }"
          :aria-selected="mode === 'password'"
          @click="switchMode('password')"
        >
          {{ t('parent.login.tabPassword') }}
        </button>
        <button
          type="button"
          role="tab"
          class="mode-tab"
          :class="{ 'mode-tab--active': mode === 'register' }"
          :aria-selected="mode === 'register'"
          @click="switchMode('register')"
        >
          {{ t('parent.login.tabRegister') }}
        </button>
      </div>

      <!-- Tab 1: password login -->
      <form v-if="mode === 'password'" class="login-form" @submit.prevent="submitPasswordLogin">
        <label class="field">
          <span class="field-label">{{ t('parent.login.phoneLabel') }}</span>
          <input
            v-model="account"
            type="text"
            inputmode="tel"
            :placeholder="t('parent.login.accountPlaceholderPlain')"
            autocomplete="username"
            class="field-input"
          >
          <span class="field-hint">{{ t('parent.login.accountHintPlain') }}</span>
        </label>

        <label class="field">
          <span class="field-label">{{ t('parent.login.passwordLabel') }}</span>
          <div class="otp-row">
            <input
              v-model="password"
              :type="showPassword ? 'text' : 'password'"
              placeholder="••••••••"
              autocomplete="current-password"
              class="field-input"
            >
            <button
              type="button"
              class="send-code"
              :aria-label="t('parent.login.toggleVisibility')"
              @click="showPassword = !showPassword"
            >
              {{ showPassword ? t('parent.login.hide') : t('parent.login.show') }}
            </button>
          </div>
          <span class="field-hint">{{ t('parent.login.forgotHint') }}</span>
        </label>

        <p v-if="infoMessage" class="info-line">{{ infoMessage }}</p>
        <p v-if="errorMessage" class="error-line">{{ errorMessage }}</p>

        <button type="submit" :disabled="submitting" class="submit-button">
          {{ submitting ? t('u.signingIn') : t('parent.login.signIn') }}
        </button>

        <button type="button" class="register-invite" @click="switchMode('register')">
          {{ t('parent.login.registerInvite') }}
        </button>
      </form>

      <!-- Tab 2: registration — phone / password / invite code -->
      <form v-else class="login-form" @submit.prevent="onRegister">
        <label class="field">
          <span class="field-label">{{ t('parent.login.localPhoneLabel') }}</span>
          <div class="phone-combo">
            <select v-model="countryCode" class="cc-select" :aria-label="t('parent.login.ccLabel')">
              <option value="+86">{{ t('parent.login.ccMainland') }}</option>
              <option value="+852">{{ t('parent.login.ccHongKong') }}</option>
              <option value="+853">{{ t('parent.login.ccMacau') }}</option>
            </select>
            <input
              v-model="regPhone"
              type="tel"
              inputmode="numeric"
              :placeholder="countryCode === '+86'
                ? t('parent.login.phonePlaceholder11')
                : t('parent.login.phonePlaceholder8')"
              autocomplete="tel-national"
              class="field-input"
              @input="onRegPhoneInput"
            >
          </div>
          <span v-if="regDigits.length > 0 && !regPhoneReady" class="field-hint field-hint--warn">
            {{ phoneFormatHint }}
          </span>
        </label>

        <label class="field">
          <span class="field-label">{{ t('parent.login.passwordNewLabel') }}</span>
          <input
            v-model="regPassword"
            type="password"
            placeholder="••••••••"
            autocomplete="new-password"
            class="field-input"
          >
          <span class="field-hint">{{ t('parent.login.passwordNewHint') }}</span>
        </label>

        <label class="field">
          <span class="field-label">{{ t('parent.login.inviteLabel') }}</span>
          <input
            v-model="regInvite"
            type="text"
            maxlength="8"
            :placeholder="t('parent.login.invitePlaceholder')"
            class="field-input invite-input"
          >
          <span class="field-hint">{{ t('parent.login.inviteHint') }}</span>
        </label>

        <p v-if="infoMessage" class="info-line">{{ infoMessage }}</p>
        <p v-if="errorMessage" class="error-line">{{ errorMessage }}</p>

        <button type="submit" :disabled="registering" class="submit-button">
          {{ registering ? t('parent.login.registering') : t('parent.login.registerButton') }}
        </button>
      </form>

      <p class="disclaimer-footer">
        <button type="button" class="disclaimer-trigger" @click="disclaimerOpen = true">
          {{ t('parent.login.disclaimerFooter') }}
        </button>
      </p>

      <!-- Disclaimer & privacy sheet (the footer line opens it) -->
      <div v-if="disclaimerOpen" class="sheet-backdrop" @click.self="disclaimerOpen = false">
        <div class="disclaimer-sheet" role="dialog" aria-modal="true" :aria-label="t('parent.login.disclaimerTitle')">
          <p class="disclaimer-sheet-title">{{ t('parent.login.disclaimerTitle') }}</p>
          <p class="disclaimer-sheet-body">{{ t('parent.login.disclaimerBody') }}</p>
          <button type="button" class="submit-button" @click="disclaimerOpen = false">
            {{ t('u.close') }}
          </button>
        </div>
      </div>
      </section>
    </div>
  </main>
</template>

<style scoped>
.login-page {
  min-height: 100vh;
  display: flex;
  justify-content: center;
  padding: 24px 16px;
  background: var(--color-page);
  color: var(--color-body);
  font-family: 'Noto Serif SC', 'Songti SC', serif;
  box-sizing: border-box;
}

.login-shell {
  width: 100%;
  max-width: 400px;
}

/* Customer web mock (mobile-signin.png): serif wordmark top-left, then the
   organic-blob portrait filling the card width. */
.brand-hero {
  padding: 6px 4px 14px;
}

.brand-wordmark {
  margin: 0 0 10px;
  font-size: 30px;
  font-weight: 700;
  letter-spacing: 0.01em;
  color: var(--color-primary);
}

.brand-portrait {
  width: 100%;
  height: 300px;
  object-fit: cover;
  border-radius: 58% 42% 55% 45% / 48% 52% 48% 52%;
}

.login-card {
  background: var(--color-card);
  border: 1px solid var(--color-border);
  border-radius: 22px;
  padding: 22px 18px 20px;
  margin-top: 16px;
}

.login-title {
  margin: 0 0 6px;
  font-size: 22px;
  color: var(--color-heading);
  font-weight: 600;
}

.login-sub {
  margin: 0 0 16px;
  font-size: 13px;
  line-height: 1.6;
  color: var(--color-secondary);
}

.mode-tabs {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 4px;
  border: 1px solid var(--color-border);
  border-radius: 999px;
  background: var(--color-panel);
  padding: 4px;
  margin-bottom: 16px;
}

.mode-tab {
  border: none;
  border-radius: 999px;
  background: transparent;
  padding: 8px 6px;
  font-family: inherit;
  font-size: 12.5px;
  color: var(--color-secondary);
  cursor: pointer;
  white-space: nowrap;
}

.mode-tab--active {
  background: var(--color-primary);
  color: var(--color-card);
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
  font-size: 12px;
  color: var(--color-secondary);
}

.field-input {
  width: 100%;
  border: 1px solid var(--color-border);
  border-radius: 12px;
  background: var(--color-card);
  padding: 10px 12px;
  font-family: inherit;
  font-size: 14px;
  color: var(--color-heading);
  box-sizing: border-box;
  outline: none;
}

.field-input:focus {
  border-color: var(--color-primary);
}

.invite-input {
  font-family: 'Azeret Mono', ui-monospace, monospace;
  letter-spacing: 0.14em;
  text-transform: uppercase;
}

.field-hint {
  display: block;
  margin-top: 5px;
  font-size: 11px;
  color: var(--color-secondary);
}

.field-hint--warn {
  color: var(--color-warn);
}

.phone-combo {
  display: flex;
  gap: 8px;
}

.cc-select {
  flex: none;
  width: 132px;
  border: 1px solid var(--color-border);
  border-radius: 12px;
  background: var(--color-card);
  padding: 10px 8px;
  font-family: inherit;
  font-size: 13px;
  color: var(--color-heading);
  outline: none;
}

.cc-select:focus {
  border-color: var(--color-primary);
}

.otp-row {
  display: flex;
  gap: 8px;
}

.send-code {
  flex: none;
  border: 1px solid var(--color-primary);
  border-radius: 12px;
  background: transparent;
  color: var(--color-primary);
  font-family: inherit;
  font-size: 13px;
  padding: 10px 12px;
  cursor: pointer;
  white-space: nowrap;
}

.info-line {
  margin: 0;
  font-size: 12px;
  color: var(--color-body);
}

.error-line {
  margin: 0;
  font-size: 12px;
  color: var(--color-urgent);
}

.submit-button {
  width: 100%;
  border: none;
  border-radius: 999px;
  padding: 12px 16px;
  font-size: 15px;
  font-family: inherit;
  color: var(--color-card);
  background: var(--color-primary);
  cursor: pointer;
}

.submit-button:disabled {
  opacity: 0.45;
}

.submit-button:active {
  background: var(--color-primary-active);
}

.register-invite {
  border: none;
  background: transparent;
  font-family: inherit;
  font-size: 12.5px;
  color: var(--color-body);
  text-decoration: underline;
  text-underline-offset: 3px;
  padding: 0;
  justify-self: start;
  cursor: pointer;
}

.disclaimer-footer {
  margin: 14px 0 0;
  font-size: 11px;
  line-height: 1.6;
  color: var(--color-secondary);
}

.disclaimer-trigger {
  border: none;
  background: transparent;
  padding: 0;
  font-family: inherit;
  font-size: 11px;
  color: var(--color-secondary);
  text-decoration: underline;
  text-underline-offset: 3px;
  cursor: pointer;
}

.disclaimer-trigger:hover {
  color: var(--color-primary);
}

.sheet-backdrop {
  position: fixed;
  inset: 0;
  z-index: 80;
  background: rgba(27, 43, 34, 0.32);
  display: grid;
  place-items: center;
  padding: 20px;
}

.disclaimer-sheet {
  width: 100%;
  max-width: 380px;
  border: 1px solid var(--color-border);
  border-radius: 18px;
  background: var(--color-card);
  padding: 20px 18px;
  box-shadow: 0 24px 60px rgba(27, 67, 50, 0.24);
  box-sizing: border-box;
}

.disclaimer-sheet-title {
  margin: 0 0 10px;
  font-size: 15px;
  font-weight: 700;
  color: var(--color-heading);
}

.disclaimer-sheet-body {
  margin: 0 0 14px;
  font-size: 12.5px;
  line-height: 1.8;
  color: var(--color-body);
}
</style>
