<script setup lang="ts">
// Parent phone login (Spec 02 M1). Dev backend uses the fixed OTP 123456.
import { onUnmounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import {
  sendSmsCode,
  setParentToken,
  verifySmsCode,
  type ParentApiError,
} from '../../services/parentAuth'

const { t } = useI18n()
const router = useRouter()
const route = useRoute()

const phone = ref('')
const otp = ref('')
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

function friendlyError(error: unknown): string {
  const apiError = error as ParentApiError
  switch (apiError?.code) {
    case 'INVALID_OTP':
      return t('parent.login.errInvalidOtp')
    case 'SMS_BACKEND_UNAVAILABLE':
      return t('parent.login.errSmsUnavailable')
    case 'WECHAT_BACKEND_UNAVAILABLE':
      return t('parent.login.errWechatUnavailable')
    default:
      if (apiError?.status === 0) return t('u.netOffline')
      return t('parent.login.errDefault')
  }
}

function isE164(phone: string): boolean {
  return /^\+[1-9]\d{6,14}$/.test(phone.trim())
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
  if (otp.value.trim().length < 4) {
    errorMessage.value = t('parent.login.otpTooShort')
    return
  }
  submitting.value = true
  try {
    const res = await verifySmsCode(phone.value.trim(), otp.value.trim())
    setParentToken(res.access_token)
    const redirect = typeof route.query.redirect === 'string' ? route.query.redirect : ''
    const target = res.needs_consent ? '/consent' : redirect || '/parent/chat'
    void router.push(target)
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
  margin: 0 0 18px;
  font-size: 13px;
  line-height: 1.6;
  color: #6b7a6f;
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
