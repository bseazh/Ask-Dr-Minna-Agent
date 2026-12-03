<script setup lang="ts">
// Parent sign-in & sign-up (Spec 14 track 2): three tabs on one card.
//  Tab 1 password login (default) - accepts an 11-digit mainland number, an
//      8-digit HK/MO number, a full +86... E.164, or a demo account name
//      (parent / vip); no rigid E.164 gate anymore, the backend normalizes.
//  Tab 2 phone registration - country-code dropdown (+86/+852/+853), local
//      digits with live length validation, school picker, password + confirm,
//      dev OTP badge with one-tap fill; POST /auth/register then /consent.
//  Tab 3 OTP login - same country-code combo; the frontend assembles the
//      E.164 for sms/send so older backends keep working too.
// Quick-fill chips at the card bottom seed parent / vip and sign in directly.
import { computed, onUnmounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import {
  parentPasswordLogin,
  registerParentAccount,
  sendSmsCode,
  setParentToken,
  verifySmsCode,
  type ParentApiError,
  type SmsVerifyResponse,
} from '../../services/parentAuth'

const { t } = useI18n()
const router = useRouter()
const route = useRoute()

// Wave 11: demo-account passwords, quick-fill chips and the 123456 OTP hint
// disappear from the public release by setting VITE_SHOW_DEMO_HINTS=false —
// no code change needed before going live.
const showDemoHints = import.meta.env.VITE_SHOW_DEMO_HINTS !== 'false'

// Disclaimer sheet: the footer line is clickable and opens the full copy.
const disclaimerOpen = ref(false)

type LoginMode = 'password' | 'register' | 'otp'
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

function toE164(countryCode: string, digits: string): string {
  return `${countryCode}${digits}`
}

const DEMO_PASSWORD = 'Minna2026!'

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
    case 'INVALID_OTP':
      return t('parent.login.errInvalidOtp')
    case 'SMS_BACKEND_UNAVAILABLE':
      return t('parent.login.errSmsUnavailable')
    case 'WECHAT_BACKEND_UNAVAILABLE':
      return t('parent.login.errWechatUnavailable')
    case 'INVALID_CREDENTIALS':
      return t('parent.login.errBadCredentials')
    case 'ACCOUNT_SUSPENDED':
      return t('parent.login.errSuspended')
    case 'INVALID_PHONE_FORMAT':
      return t('parent.login.errInvalidPhoneFormat')
    case 'PASSWORD_TOO_SHORT':
      return t('parent.login.errPasswordShort')
    case 'PHONE_ALREADY_REGISTERED':
      return t('parent.login.errPhoneRegistered')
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

/** Demo-account chips: switch to the password tab, seed the form, sign in. */
async function quickFill(demoAccount: string, demoPassword: string) {
  mode.value = 'password'
  account.value = demoAccount
  password.value = demoPassword
  await submitPasswordLogin()
}

// --- tab 2: phone registration ---------------------------------------------

const countryCode = ref<string>('+86')
const regPhone = ref('')
const regDigits = computed(() => digitsOnly(regPhone.value))
const regPhoneReady = computed(() => localPhoneValid(countryCode.value, regDigits.value))
const schoolId = ref('sz_pilot')

function onRegPhoneInput() {
  const { cc, digits } = splitPastedE164(regPhone.value)
  if (cc) {
    countryCode.value = cc
    regPhone.value = digits
  }
}
const regPassword = ref('')
const regConfirm = ref('')
const regOtp = ref('')
const registering = ref(false)

const confirmMismatch = computed(
  () => regConfirm.value.length > 0 && regConfirm.value !== regPassword.value,
)

const phoneFormatHint = computed(() =>
  countryCode.value === '+86'
    ? t('parent.login.phoneHint11')
    : t('parent.login.phoneHint8'),
)

async function onRegister() {
  errorMessage.value = ''
  infoMessage.value = ''
  if (!regPhoneReady.value) {
    errorMessage.value = t('parent.login.phoneSoftInvalid')
    return
  }
  if (regPassword.value.length < 6) {
    errorMessage.value = t('parent.login.errPasswordShort')
    return
  }
  if (regConfirm.value !== regPassword.value) {
    errorMessage.value = t('parent.login.confirmMismatch')
    return
  }
  if (regOtp.value.trim().length < 4) {
    errorMessage.value = t('parent.login.otpTooShort')
    return
  }
  registering.value = true
  try {
    enterApp(
      await registerParentAccount({
        phone: regDigits.value,
        country_code: countryCode.value,
        password: regPassword.value,
        otp_code: regOtp.value.trim(),
        school_id: schoolId.value,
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
    case 'INVALID_OTP':
      return t('parent.login.errInvalidOtpRegister')
    case 'PHONE_ALREADY_REGISTERED':
      return t('parent.login.errPhoneRegistered')
    case 'PASSWORD_TOO_SHORT':
      return t('parent.login.errPasswordShort')
    case 'INVALID_PHONE_FORMAT':
      return t('parent.login.errInvalidPhoneFormat')
    default:
      if (apiError?.status === 0) return t('u.netOffline')
      return t('parent.login.errRegisterDefault')
  }
}

// --- tab 3: OTP login -------------------------------------------------------

const otpCountry = ref<string>('+86')
const otpPhone = ref('')
const otpDigits = computed(() => digitsOnly(otpPhone.value))
const otpPhoneReady = computed(() => localPhoneValid(otpCountry.value, otpDigits.value))
const otp = ref('')
const sending = ref(false)
const resendIn = ref(0)

function onOtpPhoneInput() {
  const { cc, digits } = splitPastedE164(otpPhone.value)
  if (cc) {
    otpCountry.value = cc
    otpPhone.value = digits
  }
}

let resendTimer: ReturnType<typeof setInterval> | null = null

function startResendCountdown() {
  resendIn.value = 60
  if (resendTimer) clearInterval(resendTimer)
  resendTimer = setInterval(() => {
    resendIn.value -= 1
    if (resendIn.value <= 0 && resendTimer) {
      clearInterval(resendTimer)
      resendTimer = null
    }
  }, 1000)
}

onUnmounted(() => {
  if (resendTimer) clearInterval(resendTimer)
})

async function onSendCode() {
  errorMessage.value = ''
  infoMessage.value = ''
  if (!otpPhoneReady.value) {
    errorMessage.value = t('parent.login.phoneSoftInvalid')
    return
  }
  sending.value = true
  try {
    await sendSmsCode(toE164(otpCountry.value, otpDigits.value))
    infoMessage.value = t('parent.login.otpSent')
    startResendCountdown()
  } catch (error) {
    errorMessage.value = friendlyError(error)
  } finally {
    sending.value = false
  }
}

async function onOtpLogin() {
  errorMessage.value = ''
  infoMessage.value = ''
  if (!otpPhoneReady.value) {
    errorMessage.value = t('parent.login.phoneSoftInvalid')
    return
  }
  if (otp.value.trim().length < 4) {
    errorMessage.value = t('parent.login.otpTooShort')
    return
  }
  submitting.value = true
  try {
    enterApp(await verifySmsCode(toE164(otpCountry.value, otpDigits.value), otp.value.trim()))
  } catch (error) {
    errorMessage.value = friendlyError(error)
  } finally {
    submitting.value = false
  }
}
</script>

<template>
  <main class="login-page">
    <section class="login-card">
      <p class="page-mark">Ask Dr Minna</p>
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
        <button
          type="button"
          role="tab"
          class="mode-tab"
          :class="{ 'mode-tab--active': mode === 'otp' }"
          :aria-selected="mode === 'otp'"
          @click="switchMode('otp')"
        >
          {{ t('parent.login.tabOtp') }}
        </button>
      </div>

      <!-- Tab 1: password login (demo account names also accepted) -->
      <form v-if="mode === 'password'" class="login-form" @submit.prevent="submitPasswordLogin">
        <label class="field">
          <span class="field-label">{{ t('parent.login.accountLabel') }}</span>
          <input
            v-model="account"
            type="text"
            inputmode="tel"
            :placeholder="showDemoHints ? t('parent.login.accountPlaceholder') : t('parent.login.accountPlaceholderPlain')"
            autocomplete="username"
            class="field-input"
          >
          <span class="field-hint">{{ showDemoHints ? t('parent.login.accountHint') : t('parent.login.accountHintPlain') }}</span>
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

      <!-- Tab 2: phone registration -->
      <form v-else-if="mode === 'register'" class="login-form" @submit.prevent="onRegister">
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
          <span class="field-label">{{ t('parent.login.schoolLabel') }}</span>
          <select v-model="schoolId" class="field-input school-select">
            <option value="sz_pilot">{{ t('parent.login.schoolSz') }}</option>
            <option value="mo_pilot">{{ t('parent.login.schoolMo') }}</option>
          </select>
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
          <span class="field-label">{{ t('parent.login.confirmLabel') }}</span>
          <input
            v-model="regConfirm"
            type="password"
            placeholder="••••••••"
            autocomplete="new-password"
            class="field-input"
          >
          <span v-if="confirmMismatch" class="field-hint field-hint--warn">
            {{ t('parent.login.confirmMismatch') }}
          </span>
        </label>

        <label class="field">
          <span class="field-label">{{ t('u.otpCode') }}</span>
          <div class="otp-row">
            <input
              v-model="regOtp"
              type="text"
              inputmode="numeric"
              maxlength="6"
              :placeholder="showDemoHints ? '123456' : '······'"
              autocomplete="one-time-code"
              class="field-input"
            >
            <button
              v-if="showDemoHints"
              type="button"
              class="send-code"
              @click="regOtp = '123456'"
            >
              {{ t('parent.login.otpFill') }}
            </button>
          </div>
          <span v-if="showDemoHints" class="dev-badge">{{ t('parent.login.otpBadge') }}</span>
        </label>

        <p v-if="infoMessage" class="info-line">{{ infoMessage }}</p>
        <p v-if="errorMessage" class="error-line">{{ errorMessage }}</p>

        <button type="submit" :disabled="registering" class="submit-button">
          {{ registering ? t('parent.login.registering') : t('parent.login.registerButton') }}
        </button>
      </form>

      <!-- Tab 3: OTP login -->
      <form v-else class="login-form" @submit.prevent="onOtpLogin">
        <label class="field">
          <span class="field-label">{{ t('parent.login.localPhoneLabel') }}</span>
          <div class="phone-combo">
            <select v-model="otpCountry" class="cc-select" :aria-label="t('parent.login.ccLabel')">
              <option value="+86">{{ t('parent.login.ccMainland') }}</option>
              <option value="+852">{{ t('parent.login.ccHongKong') }}</option>
              <option value="+853">{{ t('parent.login.ccMacau') }}</option>
            </select>
            <input
              v-model="otpPhone"
              type="tel"
              inputmode="numeric"
              :placeholder="otpCountry === '+86'
                ? t('parent.login.phonePlaceholder11')
                : t('parent.login.phonePlaceholder8')"
              autocomplete="tel-national"
              class="field-input"
              @input="onOtpPhoneInput"
            >
          </div>
          <span v-if="otpDigits.length > 0 && !otpPhoneReady" class="field-hint field-hint--warn">
            {{ phoneFormatHint }}
          </span>
        </label>

        <label class="field">
          <span class="field-label">{{ t('u.otpCode') }}</span>
          <div class="otp-row">
            <input
              v-model="otp"
              type="text"
              inputmode="numeric"
              maxlength="6"
              :placeholder="showDemoHints ? '123456' : '······'"
              autocomplete="one-time-code"
              class="field-input"
            >
            <button
              type="button"
              :disabled="sending || resendIn > 0"
              class="send-code"
              @click="onSendCode"
            >
              {{ resendIn > 0 ? `${resendIn}s` : t('parent.login.sendCode') }}
            </button>
          </div>
          <span v-if="showDemoHints" class="dev-badge">{{ t('parent.login.otpBadge') }}</span>
        </label>

        <p v-if="infoMessage" class="info-line">{{ infoMessage }}</p>
        <p v-if="errorMessage" class="error-line">{{ errorMessage }}</p>

        <button type="submit" :disabled="submitting" class="submit-button">
          {{ submitting ? t('u.signingIn') : t('parent.login.signIn') }}
        </button>
      </form>

      <!-- Demo-account quick fill + staff entry (hidden on the public release) -->
      <div v-if="showDemoHints" class="quick-fill">
        <p class="quick-mark">{{ t('parent.login.quickFillMark') }}</p>
        <div class="quick-chips">
          <button type="button" class="chip" @click="quickFill('parent', DEMO_PASSWORD)">
            {{ t('parent.login.quickParent') }}
          </button>
          <button type="button" class="chip" @click="quickFill('vip', DEMO_PASSWORD)">
            {{ t('parent.login.quickVip') }}
          </button>
        </div>
        <div class="quick-foot">
          <router-link class="admin-entry" to="/admin/login">
            {{ t('parent.login.adminEntry') }}
          </router-link>
        </div>
      </div>

      <p class="disclaimer-footer">
        <button type="button" class="disclaimer-trigger" @click="disclaimerOpen = true">
          {{ t('parent.login.disclaimerFooter') }}
        </button>
      </p>

      <!-- Disclaimer & privacy sheet (Wave 11: the footer line opens it) -->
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
  </main>
</template>

<style scoped>
.login-page {
  min-height: 100vh;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 24px 16px;
  background: #f7f6ee;
  color: #2b4b3a;
  font-family: 'Noto Serif SC', 'Songti SC', serif;
  box-sizing: border-box;
}

.login-card {
  width: 100%;
  max-width: 400px;
  background: #fffdf5;
  border: 1px solid #dfe5d9;
  border-radius: 18px;
  padding: 22px 18px 20px;
}

.page-mark {
  margin: 0 0 10px;
  font-family: 'Azeret Mono', ui-monospace, monospace;
  font-size: 11px;
  letter-spacing: 0.18em;
  text-transform: uppercase;
  color: #7d8b80;
}

.login-title {
  margin: 0 0 6px;
  font-size: 22px;
  color: #294d39;
  font-weight: 600;
}

.login-sub {
  margin: 0 0 16px;
  font-size: 13px;
  line-height: 1.6;
  color: #6b7a6f;
}

.mode-tabs {
  display: grid;
  grid-template-columns: 1fr 1fr 1fr;
  gap: 4px;
  border: 1px solid #dfe5d9;
  border-radius: 999px;
  background: #f4f6ec;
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
  color: #6b7a6f;
  cursor: pointer;
  white-space: nowrap;
}

.mode-tab--active {
  background: #2d6a4f;
  color: #fffdf5;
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
  border-color: #3d5d49;
}

.field-hint {
  display: block;
  margin-top: 5px;
  font-size: 11px;
  color: #7d8b80;
}

.field-hint--warn {
  color: #a8743f;
}

.phone-combo {
  display: flex;
  gap: 8px;
}

.cc-select {
  flex: none;
  width: 132px;
  border: 1px solid #dfe5d9;
  border-radius: 12px;
  background: #fafbf6;
  padding: 10px 8px;
  font-family: inherit;
  font-size: 13px;
  color: #294d39;
  outline: none;
}

.cc-select:focus {
  border-color: #3d5d49;
}

.school-select {
  appearance: auto;
}

.otp-row {
  display: flex;
  gap: 8px;
}

.send-code {
  flex: none;
  border: 1px solid #3d5d49;
  border-radius: 12px;
  background: transparent;
  color: #3d5d49;
  font-family: inherit;
  font-size: 13px;
  padding: 10px 12px;
  cursor: pointer;
  white-space: nowrap;
}

.send-code:disabled {
  opacity: 0.45;
  cursor: default;
}

.dev-badge {
  display: inline-block;
  margin-top: 6px;
  border: 1px dashed #b9c7bb;
  border-radius: 999px;
  background: #f2f6ea;
  padding: 4px 10px;
  font-family: 'Azeret Mono', ui-monospace, monospace;
  font-size: 11px;
  color: #55705c;
}

.info-line {
  margin: 0;
  font-size: 12px;
  color: #2e594a;
}

.error-line {
  margin: 0;
  font-size: 12px;
  color: #a8433f;
}

.submit-button {
  width: 100%;
  border: none;
  border-radius: 999px;
  padding: 12px 16px;
  font-size: 15px;
  font-family: inherit;
  color: #fffdf5;
  background: #3d5d49;
  cursor: pointer;
}

.submit-button:disabled {
  opacity: 0.45;
}

.submit-button:active {
  background: #2f4d3a;
}

.register-invite {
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

.quick-fill {
  margin-top: 18px;
  border-top: 1px solid #e6ebe0;
  padding-top: 12px;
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

.quick-foot {
  margin-top: 8px;
  display: flex;
  justify-content: flex-end;
}

.admin-entry {
  font-size: 11px;
  color: #7d8b80;
  text-decoration: none;
  border-bottom: 1px dotted #a9b6ac;
  padding-bottom: 1px;
}

.admin-entry:hover {
  color: #3d5d49;
}

.disclaimer-footer {
  margin: 14px 0 0;
  font-size: 11px;
  line-height: 1.6;
  color: #7d8b80;
}

.disclaimer-trigger {
  border: none;
  background: transparent;
  padding: 0;
  font-family: inherit;
  font-size: 11px;
  color: #7d8b80;
  text-decoration: underline;
  text-underline-offset: 3px;
  cursor: pointer;
}

.disclaimer-trigger:hover {
  color: #3d5d49;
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
  border: 1px solid #dfe5d9;
  border-radius: 18px;
  background: #fffdf5;
  padding: 20px 18px;
  box-shadow: 0 24px 60px rgba(27, 67, 50, 0.24);
  box-sizing: border-box;
}

.disclaimer-sheet-title {
  margin: 0 0 10px;
  font-size: 15px;
  font-weight: 700;
  color: #294d39;
}

.disclaimer-sheet-body {
  margin: 0 0 14px;
  font-size: 12.5px;
  line-height: 1.8;
  color: #445c4e;
}
</style>
