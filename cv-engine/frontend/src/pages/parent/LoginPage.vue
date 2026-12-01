<script setup lang="ts">
// Parent phone login (Spec 02 M1) with the Wave 6 dual-mode panel:
// Tab 1 phone + SMS OTP (dev backend uses the fixed code 123456, default tab
// so existing flows keep working), Tab 2 phone + password sharing the admin
// `/auth/password/login` endpoint with the E.164 phone as `account`.
import { onUnmounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import {
  parentPasswordLogin,
  sendSmsCode,
  setParentToken,
  verifySmsCode,
  type ParentApiError,
  type SmsVerifyResponse,
} from '../../services/parentAuth'

const { t } = useI18n()
const router = useRouter()
const route = useRoute()

type LoginMode = 'otp' | 'password'
const mode = ref<LoginMode>('otp')

const phone = ref('')
const otp = ref('')
const password = ref('')
const showPassword = ref(false)
const sending = ref(false)
const submitting = ref(false)
const resendIn = ref(0)
const errorMessage = ref('')
const infoMessage = ref('')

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

function switchMode(next: LoginMode) {
  if (mode.value === next) return
  mode.value = next
  errorMessage.value = ''
  infoMessage.value = ''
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
    default:
      if (apiError?.status === 0) return t('u.netOffline')
      return t('parent.login.errDefault')
  }
}

function isE164(phone: string): boolean {
  return /^\+[1-9]\d{6,14}$/.test(phone.trim())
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

async function onSendCode() {
  errorMessage.value = ''
  infoMessage.value = ''
  if (!isE164(phone.value)) {
    errorMessage.value = t('parent.login.phoneInvalid')
    return
  }
  sending.value = true
  try {
    await sendSmsCode(phone.value.trim())
    infoMessage.value = t('parent.login.otpSent')
    startResendCountdown()
  } catch (error) {
    errorMessage.value = friendlyError(error)
  } finally {
    sending.value = false
  }
}

async function onLogin() {
  errorMessage.value = ''
  infoMessage.value = ''
  if (!isE164(phone.value)) {
    errorMessage.value = t('parent.login.phoneInvalid')
    return
  }
  submitting.value = true
  try {
    if (mode.value === 'otp') {
      if (otp.value.trim().length < 4) {
        errorMessage.value = t('parent.login.otpTooShort')
        return
      }
      enterApp(await verifySmsCode(phone.value.trim(), otp.value.trim()))
    } else {
      if (!password.value) {
        errorMessage.value = t('parent.login.errPasswordRequired')
        return
      }
      enterApp(await parentPasswordLogin(phone.value.trim(), password.value))
    }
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
          :class="{ 'mode-tab--active': mode === 'otp' }"
          :aria-selected="mode === 'otp'"
          @click="switchMode('otp')"
        >
          {{ t('parent.login.tabOtp') }}
        </button>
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
      </div>

      <form class="login-form" @submit.prevent="onLogin">
        <label class="field">
          <span class="field-label">{{ t('parent.login.phoneLabel') }}</span>
          <input
            v-model="phone"
            type="tel"
            inputmode="tel"
            placeholder="+8613800138000"
            autocomplete="tel"
            class="field-input"
          >
        </label>

        <template v-if="mode === 'otp'">
          <label class="field">
            <span class="field-label">{{ t('u.otpCode') }}</span>
            <div class="otp-row">
              <input
                v-model="otp"
                type="text"
                inputmode="numeric"
                maxlength="6"
                placeholder="123456"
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
          </label>

          <p class="dev-hint">{{ t('u.devOtpHint') }}</p>
        </template>

        <label v-else class="field">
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
      </form>

      <p class="disclaimer-footer">{{ t('parent.login.disclaimerFooter') }}</p>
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
  max-width: 375px;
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
  grid-template-columns: 1fr 1fr;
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
  padding: 8px 10px;
  font-family: inherit;
  font-size: 13px;
  color: #6b7a6f;
  cursor: pointer;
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
}

.send-code:disabled {
  opacity: 0.45;
  cursor: default;
}

.dev-hint {
  margin: 0;
  font-family: 'Azeret Mono', ui-monospace, monospace;
  font-size: 11px;
  color: #7d8b80;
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

.disclaimer-footer {
  margin: 16px 0 0;
  font-size: 11px;
  line-height: 1.6;
  color: #7d8b80;
}
</style>
