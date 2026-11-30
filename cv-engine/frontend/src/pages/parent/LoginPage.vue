<script setup lang="ts">
// Parent phone login (Spec 02 M1). Dev backend uses the fixed OTP 123456.
import { computed, onUnmounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import {
  sendSmsCode,
  setParentToken,
  verifySmsCode,
  type ParentApiError,
} from '../../services/parentAuth'

const { locale } = useI18n()
const router = useRouter()
const route = useRoute()
const zh = computed(() => locale.value.startsWith('zh'))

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
      return zh.value ? '验证码不正确，请重新输入。' : 'That code is incorrect. Please try again.'
    case 'SMS_BACKEND_UNAVAILABLE':
      return zh.value ? '短信服务暂不可用，请稍后再试。' : 'SMS service is unavailable. Please try again later.'
    case 'WECHAT_BACKEND_UNAVAILABLE':
      return zh.value ? '微信登录暂不可用，请使用手机号登录。' : 'WeChat sign-in is unavailable. Use phone login.'
    default:
      return zh.value ? '登录失败，请稍后再试。' : 'Sign-in failed. Please try again later.'
  }
}

function isE164(phone: string): boolean {
  return /^\+[1-9]\d{6,14}$/.test(phone.trim())
}

async function onSendCode() {
  errorMessage.value = ''
  infoMessage.value = ''
  if (!isE164(phone.value)) {
    errorMessage.value = zh.value ? '请输入 + 国家码开头的手机号。' : 'Enter a phone number starting with + and the country code.'
    return
  }
  sending.value = true
  try {
    await sendSmsCode(phone.value.trim())
    infoMessage.value = zh.value
      ? '验证码已发送。开发环境固定验证码：123456'
      : 'Code sent. Dev environment fixed code: 123456'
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
    errorMessage.value = zh.value ? '请输入 + 国家码开头的手机号。' : 'Enter a phone number starting with + and the country code.'
    return
  }
  if (otp.value.trim().length < 4) {
    errorMessage.value = zh.value ? '请输入 6 位验证码。' : 'Enter the 6-digit code.'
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
        {{ zh ? '家长登录' : 'Parent Sign-in' }}
      </h1>
      <p class="mt-2 text-sm text-[color:var(--color-cv-text-secondary)]">
        {{ zh ? '手机号是您的唯一账号，余额与记录都会绑定到它。' : 'Your phone number is the single account key for balance and history.' }}
      </p>

      <form class="mt-6 space-y-4" @submit.prevent="onLogin">
        <label class="block">
          <span class="cv-mono text-xs text-[color:var(--color-cv-text-secondary)]">
            {{ zh ? '手机号（含国家码）' : 'Phone (with country code)' }}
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
            {{ zh ? '验证码' : 'Verification code' }}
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
              {{ resendIn > 0 ? `${resendIn}s` : zh ? '发送验证码' : 'Send code' }}
            </button>
          </div>
        </label>

        <p class="cv-mono text-xs text-[color:var(--color-cv-warning)]">
          {{ zh ? '开发环境固定验证码：123456' : 'Dev environment fixed code: 123456' }}
        </p>

        <p v-if="infoMessage" class="text-xs text-[color:var(--color-cv-success)]">{{ infoMessage }}</p>
        <p v-if="errorMessage" class="text-xs text-[color:var(--color-cv-danger)]">{{ errorMessage }}</p>

        <button
          type="submit"
          :disabled="submitting"
          class="cv-pi-button w-full !text-sm disabled:opacity-40"
        >
          {{ submitting ? (zh ? '登录中…' : 'Signing in…') : zh ? '登录' : 'Sign in' }}
        </button>
      </form>

      <p class="mt-6 text-xs leading-relaxed text-[color:var(--color-cv-text-muted)]">
        {{ zh
          ? '登录即表示您已阅读并同意最新版免责声明；未同意前无法进入对话。'
          : 'By signing in you agree to the latest disclaimer; conversations stay locked until you accept it.' }}
      </p>
    </section>
  </main>
</template>
