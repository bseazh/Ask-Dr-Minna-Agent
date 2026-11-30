<script setup lang="ts">
/**
 * Parent sign-in (Spec 02 M1): phone OTP (canonical primary key) + anonymous
 * WeChat sign-in. Copy follows prototype v1.13 screen 00 verbatim (zh).
 */
import { computed, onBeforeUnmount, ref } from 'vue'
import { useRouter } from 'vue-router'
import {
  MinnaApiError,
  clearSession,
  loadSession,
  minnaFetch,
  saveSession,
} from './session'

const router = useRouter()

const mode = ref<'phone' | 'wechat'>('phone')
const phone = ref('')
const otp = ref('')
const otpSent = ref(false)
const otpHint = ref('')
const sending = ref(false)
const signingIn = ref(false)
const wechatBusy = ref(false)

const bindMode = ref(false)
const bindPhone = ref('')
const bindOtp = ref('')
const bindOtpSent = ref(false)
const bindHint = ref('')

const errorText = ref('')
const infoText = ref('')

let otpTimer: number | undefined
const otpCountdown = ref(0)

const phoneValid = computed(() => /^\+?\d{8,15}$/.test(phone.value.replace(/\s/g, '')))

function startCountdown(seconds = 60) {
  otpCountdown.value = seconds
  otpTimer = window.setInterval(() => {
    otpCountdown.value -= 1
    if (otpCountdown.value <= 0 && otpTimer) window.clearInterval(otpTimer)
  }, 1000)
}

onBeforeUnmount(() => {
  if (otpTimer) window.clearInterval(otpTimer)
})

function afterAuth(access_token: string, user_id: string, needs_consent: boolean, balance?: number) {
  saveSession({ accessToken: access_token, userId: user_id, needsConsent: needs_consent, balanceSeconds: balance })
  void router.replace(needs_consent ? { name: 'parent-consent' } : { name: 'parent-home' })
}

async function sendOtp() {
  errorText.value = ''
  infoText.value = ''
  if (!phoneValid.value) {
    errorText.value = '请输入正确的手机号 / Please enter a valid phone number'
    return
  }
  sending.value = true
  try {
    const res = await minnaFetch<{ sent: boolean; dev_code?: string }>('/auth/sms/send', {
      method: 'POST',
      body: JSON.stringify({ phone_e164: phone.value.replace(/\s/g, '') }),
    })
    otpSent.value = true
    startCountdown()
    // Dev/local SMS adapter surfaces the code so the flow stays testable offline.
    otpHint.value = res.dev_code ? `开发环境验证码：${res.dev_code}` : '验证码已发送'
  } catch (err) {
    errorText.value = err instanceof MinnaApiError ? err.message : '发送失败，请重试'
  } finally {
    sending.value = false
  }
}

async function signInWithPhone() {
  errorText.value = ''
  infoText.value = ''
  if (!phoneValid.value || otp.value.trim().length < 4) {
    errorText.value = '请输入手机号和验证码 / Phone number and code required'
    return
  }
  signingIn.value = true
  try {
    const res = await minnaFetch<{
      access_token: string
      user_id: string
      needs_consent: boolean
      balance_seconds: number
    }>('/auth/sms/verify', {
      method: 'POST',
      body: JSON.stringify({ phone_e164: phone.value.replace(/\s/g, ''), otp_code: otp.value.trim() }),
    })
    afterAuth(res.access_token, res.user_id, res.needs_consent, res.balance_seconds)
  } catch (err) {
    errorText.value = err instanceof MinnaApiError ? err.message : '登录失败，请重试'
  } finally {
    signingIn.value = false
  }
}

async function signInWithWechat() {
  errorText.value = ''
  wechatBusy.value = true
  try {
    // Dev/local WeChat adapter: no real oauth redirect, we send a local code.
    const res = await minnaFetch<{
      access_token: string
      user_id: string
      needs_phone_bind: boolean
      needs_consent: boolean
    }>('/auth/wechat/callback', {
      method: 'POST',
      body: JSON.stringify({ code: `local_${Date.now()}` }),
    })
    if (res.needs_phone_bind) {
      // Keep the anonymous token only for the binding step, then merge.
      saveSession({ accessToken: res.access_token, userId: res.user_id, needsConsent: res.needs_consent })
      bindMode.value = true
      infoText.value = ''
      return
    }
    afterAuth(res.access_token, res.user_id, res.needs_consent)
  } catch (err) {
    errorText.value = err instanceof MinnaApiError ? err.message : '微信登录失败，请重试'
  } finally {
    wechatBusy.value = false
  }
}

async function sendBindOtp() {
  errorText.value = ''
  if (!/^\+?\d{8,15}$/.test(bindPhone.value.replace(/\s/g, ''))) {
    errorText.value = '请输入正确的手机号 / Please enter a valid phone number'
    return
  }
  try {
    const res = await minnaFetch<{ dev_code?: string }>('/auth/sms/send', {
      method: 'POST',
      body: JSON.stringify({ phone_e164: bindPhone.value.replace(/\s/g, '') }),
    })
    bindOtpSent.value = true
    bindHint.value = res.dev_code ? `开发环境验证码：${res.dev_code}` : '验证码已发送'
  } catch (err) {
    errorText.value = err instanceof MinnaApiError ? err.message : '发送失败，请重试'
  }
}

async function confirmBindPhone() {
  errorText.value = ''
  try {
    const res = await minnaFetch<{ canonical_user_id: string; balance_seconds: number }>('/auth/merge-phone', {
      method: 'POST',
      body: JSON.stringify({
        phone_e164: bindPhone.value.replace(/\s/g, ''),
        otp_code: bindOtp.value.trim(),
      }),
    })
    const session = loadSession()
    if (session) saveSession({ ...session, balanceSeconds: res.balance_seconds })
    // Binding always routes through the disclaimer gate next.
    if (session) session.needsConsent = true
    void router.replace({ name: 'parent-consent' })
  } catch (err) {
    errorText.value = err instanceof MinnaApiError ? err.message : '绑定失败，请重试'
  }
}

function backToPhoneMode() {
  bindMode.value = false
  clearSession()
  mode.value = 'phone'
}
</script>

<template>
  <div class="page">
    <div class="wrap">
      <p class="brand">Ask Dr Minna</p>

      <template v-if="!bindMode">
        <h1 class="title">请先登录</h1>
        <p class="lead">
          登录后，就可以看视频、听录音、用工具，也可以和 Dr Minna 的 AI 分身聊天。
          <span class="en">Sign in to watch videos, listen to recordings, use tools, and chat with Dr Minna's AI twin.</span>
        </p>

        <section v-if="mode === 'phone'" class="panel" aria-label="手机验证码登录">
          <h2 class="panel-title">方式 A · 手机验证码登录</h2>
          <label class="field">
            <span class="field-label">手机号 Phone number</span>
            <input v-model="phone" class="input" type="tel" inputmode="tel" placeholder="+86 138 0000 0000" />
          </label>
          <div class="otp-row">
            <label class="field otp-field">
              <span class="field-label">验证码 Verification code</span>
              <input v-model="otp" class="input" type="text" inputmode="numeric" maxlength="8" placeholder="000000" />
            </label>
            <button class="btn ghost" type="button" :disabled="sending || otpCountdown > 0" @click="sendOtp">
              {{ otpSent && otpCountdown > 0 ? `${otpCountdown}s` : '发送验证码' }}
            </button>
          </div>
          <p v-if="otpHint" class="hint">{{ otpHint }}</p>
          <button class="btn primary" type="button" :disabled="signingIn" @click="signInWithPhone">
            登录 <span class="en">Sign in</span>
          </button>
          <button class="linklike" type="button" @click="mode = 'wechat'">换一种方式登录</button>
        </section>

        <section v-else class="panel" aria-label="微信登录">
          <h2 class="panel-title">方式 B · 用微信登录</h2>
          <p class="note">
            用微信登录，只是让微信帮你确认是你本人。你和 Dr Minna 的 AI 分身聊的内容不会经过微信，学校也看不到。
          </p>
          <button class="btn primary" type="button" :disabled="wechatBusy" @click="signInWithWechat">
            用微信登录 <span class="en">Continue with WeChat</span>
          </button>
          <button class="linklike" type="button" @click="mode = 'phone'">换一种方式登录</button>
        </section>
      </template>

      <template v-else>
        <h1 class="title">绑定手机号</h1>
        <p class="lead">
          请留下你的手机号。付费账单、行动计划和找回登录都依靠手机号。
          <span class="en">Billing, plans and account recovery all rely on your phone number.</span>
        </p>
        <section class="panel" aria-label="绑定手机号">
          <label class="field">
            <span class="field-label">手机号 Phone number</span>
            <input v-model="bindPhone" class="input" type="tel" inputmode="tel" placeholder="+86 138 0000 0000" />
          </label>
          <div class="otp-row">
            <label class="field otp-field">
              <span class="field-label">验证码 Verification code</span>
              <input v-model="bindOtp" class="input" type="text" inputmode="numeric" maxlength="8" placeholder="000000" />
            </label>
            <button class="btn ghost" type="button" :disabled="bindOtpSent" @click="sendBindOtp">发送验证码</button>
          </div>
          <p v-if="bindHint" class="hint">{{ bindHint }}</p>
          <button class="btn primary" type="button" @click="confirmBindPhone">绑定并合并账号</button>
          <button class="linklike" type="button" @click="backToPhoneMode">换一种方式登录</button>
        </section>
      </template>

      <p v-if="infoText" class="msg info">{{ infoText }}</p>
      <p v-if="errorText" class="msg error" role="alert">{{ errorText }}</p>
    </div>
  </div>
</template>

<style scoped>
.page {
  min-height: 100vh;
  background: var(--minna-cream, #faf6ee);
  display: flex;
  justify-content: center;
  padding: 24px 16px 48px;
}
.wrap {
  width: 100%;
  max-width: 375px;
}
.brand {
  font-size: 15px;
  font-weight: 600;
  color: #3e6b52;
  letter-spacing: 0.04em;
  margin-bottom: 28px;
}
.title {
  font-size: 24px;
  color: #274435;
  margin: 0 0 12px;
}
.lead {
  font-size: 15px;
  line-height: 1.7;
  color: #4c5b52;
  margin: 0 0 24px;
}
.en {
  display: block;
  font-size: 12px;
  color: #8a978e;
  margin-top: 2px;
}
.panel {
  background: #ffffff;
  border: 1px solid #e6e0d2;
  border-radius: 16px;
  padding: 20px 16px;
  margin-bottom: 16px;
}
.panel-title {
  font-size: 16px;
  color: #274435;
  margin: 0 0 16px;
}
.field {
  display: block;
  margin-bottom: 14px;
}
.field-label {
  display: block;
  font-size: 13px;
  color: #5c6b61;
  margin-bottom: 6px;
}
.input {
  width: 100%;
  box-sizing: border-box;
  font-size: 16px;
  padding: 10px 12px;
  border: 1px solid #d8d2c4;
  border-radius: 10px;
  background: #fffdf8;
  color: #274435;
}
.otp-row {
  display: flex;
  gap: 8px;
  align-items: flex-end;
}
.otp-field {
  flex: 1;
}
.btn {
  width: 100%;
  border: none;
  border-radius: 999px;
  padding: 12px 16px;
  font-size: 16px;
  cursor: pointer;
}
.btn:disabled {
  opacity: 0.55;
  cursor: not-allowed;
}
.btn.primary {
  background: #3e7b5a;
  color: #fffdf8;
}
.btn.ghost {
  background: #eef3ec;
  color: #3e7b5a;
  width: auto;
  white-space: nowrap;
}
.linklike {
  display: block;
  margin: 14px auto 0;
  background: none;
  border: none;
  color: #3e7b5a;
  font-size: 14px;
  text-decoration: underline;
  cursor: pointer;
}
.note {
  font-size: 14px;
  line-height: 1.7;
  color: #4c5b52;
  margin: 0 0 16px;
}
.hint {
  font-size: 13px;
  color: #7a6a45;
  margin: 0 0 12px;
}
.msg {
  font-size: 14px;
  padding: 10px 12px;
  border-radius: 10px;
  margin-top: 8px;
}
.msg.error {
  background: #fdeeee;
  color: #a04545;
}
.msg.info {
  background: #edf3ee;
  color: #3e6b52;
}
</style>
