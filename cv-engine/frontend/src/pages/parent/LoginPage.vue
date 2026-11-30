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
  <main class="min-h-screen flex items-center justify-center px-4 py-10">
    <section class="w-full max-w-md border border-[color:var(--color-cv-border)] bg-[color:var(--color-cv-surface)] p-8">
      <p class="cv-mono text-xs uppercase tracking-widest text-[color:var(--color-cv-text-secondary)]">
        Ask Dr Minna
      </p>
      <h1 class="cv-display-title mt-2 text-2xl text-[color:var(--color-cv-text)]">
        {{ t('parent.login.title') }}
      </h1>
      <p class="mt-2 text-sm text-[color:var(--color-cv-text-secondary)]">
        {{ t('parent.login.subtitle') }}
      </p>

      <form class="mt-6 space-y-4" @submit.prevent="onLogin">
        <label class="block">
          <span class="cv-mono text-xs text-[color:var(--color-cv-text-secondary)]">
            {{ t('parent.login.phoneLabel') }}
          </span>
          <input
            v-model="phone"
            type="tel"
            inputmode="tel"
            placeholder="+8613800138000"
            autocomplete="tel"
            class="mt-1 w-full border border-[color:var(--color-cv-border)] bg-[color:var(--color-cv-elevated)] px-3 py-2 text-sm text-[color:var(--color-cv-text)] outline-none focus:border-[color:var(--color-cv-accent)]"
          >
        </label>

        <label class="block">
          <span class="cv-mono text-xs text-[color:var(--color-cv-text-secondary)]">
            {{ t('u.otpCode') }}
          </span>
          <div class="mt-1 flex gap-2">
            <input
              v-model="otp"
              type="text"
              inputmode="numeric"
              maxlength="6"
              placeholder="123456"
              autocomplete="one-time-code"
              class="w-full border border-[color:var(--color-cv-border)] bg-[color:var(--color-cv-elevated)] px-3 py-2 text-sm text-[color:var(--color-cv-text)] outline-none focus:border-[color:var(--color-cv-accent)]"
            >
            <button
              type="button"
              :disabled="sending || resendIn > 0"
              class="cv-mono shrink-0 border border-[color:var(--color-cv-border)] px-3 py-2 text-xs text-[color:var(--color-cv-text)] transition-colors hover:border-[color:var(--color-cv-accent)] disabled:opacity-40"
              @click="onSendCode"
            >
              {{ resendIn > 0 ? `${resendIn}s` : t('parent.login.sendCode') }}
            </button>
          </div>
        </label>

        <p class="cv-mono text-xs text-[color:var(--color-cv-warning)]">
          {{ t('u.devOtpHint') }}
        </p>

        <p v-if="infoMessage" class="text-xs text-[color:var(--color-cv-success)]">{{ infoMessage }}</p>
        <p v-if="errorMessage" class="text-xs text-[color:var(--color-cv-danger)]">{{ errorMessage }}</p>

        <button
          type="submit"
          :disabled="submitting"
          class="cv-pi-button w-full !text-sm disabled:opacity-40"
        >
          {{ submitting ? t('u.signingIn') : t('parent.login.signIn') }}
        </button>
      </form>

      <p class="mt-6 text-xs leading-relaxed text-[color:var(--color-cv-text-muted)]">
        {{ t('parent.login.disclaimerFooter') }}
      </p>
    </section>
  </main>
</template>
