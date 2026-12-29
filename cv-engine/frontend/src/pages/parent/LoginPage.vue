<script setup lang="ts">
// Parent sign-in & sign-up (WP2 step 9) · B2 restyle (UI 对齐 07_WEBSITE
// d06 desktop / m03 mobile, ruling D2): the customer-approved layout —
// organic-blob portrait + white card (big serif "Ask Dr Minna" + lead +
// 「认识 Dr Minna」outline pill → /parent/about) + two big method buttons.
//   方式 A · 用邮箱登录 (solid) — expands/collapses our existing
//     phone+password forms; the two former top-level tabs (密码登录 /
//     手机号注册) live on as sub-tabs inside the expanded panel. The
//     account label reads 「手机号 / 邮箱」 per D2, validation unchanged.
//   方式 B · 用微信登录 (outline) — a positioned placeholder (D2): tap
//     only shows the 「微信登录即将上线」 toast; no request is sent.
// Copy for the two buttons, the WeChat privacy note and the pill is the
// customer's approved strings (texts/d06-signin.json / m03-signin.json)
// delivered through i18n parent.login.*.
// The registration entry moved below the lead line: 「没有账号？联系学校
// 获取邀请码」 opens the panel on the register sub-tab. Everything that
// existed before is preserved: password sign-in, invite-code registration,
// the disclaimer sheet, three locales.
// C1 (2026-12-24): success no longer goes straight to /consent — the funnel
// is 登录 → /disclaimer (informed-consent document) → /consent → home;
// already-consented parents skip the document and land on their target
// (see enterApp).
// Layout: mobile-first = m03 (blob top, card below); ≥1280px = d06
// (portrait left, card right) — the same single breakpoint the shell uses.
import { computed, ref, onBeforeUnmount } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import LocaleSwitcher from '../../components/parent/LocaleSwitcher.vue'
import {
  getLatestConsent,
  parentPasswordLogin,
  registerParentAccount,
  setParentToken,
  type ParentApiError,
  type SmsVerifyResponse,
} from '../../services/parentAuth'
import { isWeakPassword } from '../../utils/passwordRules'
import d06PortraitUrl from '../../assets/ref/d06-portrait.jpg'
import m03PortraitUrl from '../../assets/ref/m03-portrait.jpg'

const { t } = useI18n()
const router = useRouter()
const route = useRoute()

// Disclaimer sheet: the footer line is clickable and opens the full copy.
const disclaimerOpen = ref(false)

type LoginMode = 'password' | 'register'
const mode = ref<LoginMode>('password')

// D2: the form lives inside the collapsible panel under 方式 A; it starts
// collapsed so the resting page matches the approved reference exactly.
const formOpen = ref(false)

const submitting = ref(false)
const errorMessage = ref('')
const infoMessage = ref('')

function switchMode(next: LoginMode) {
  if (mode.value === next) return
  mode.value = next
  errorMessage.value = ''
  infoMessage.value = ''
}

function toggleForm() {
  formOpen.value = !formOpen.value
}

/** The register entry under the lead line: open the panel on the register tab. */
function openRegister() {
  formOpen.value = true
  switchMode('register')
}

// --- 方式 B placeholder (ruling D2): toast only, no request -----------------

const wechatToast = ref(false)
let wechatTimer: ReturnType<typeof setTimeout> | undefined

function showWechatToast() {
  wechatToast.value = true
  if (wechatTimer) clearTimeout(wechatTimer)
  wechatTimer = setTimeout(() => {
    wechatToast.value = false
  }, 2400)
}

onBeforeUnmount(() => {
  if (wechatTimer) clearTimeout(wechatTimer)
})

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

/**
 * C1（2026-12-24）同意链：登录 → /disclaimer（家长知情与确认书，逐条勾选）
 * → /consent（开始之前）→ 目标页。登录成功后的去向：
 *   - 已同意（needs_consent=false 且 /consent/latest accepted=true；读取失败
 *     按未确认走——不拦登录，宁可再看一次确认书）→ 直达 redirect ||
 *     '/parent'，不再重复确认书；
 *   - 未同意（含新注册）→ /disclaimer，query.redirect 挂在链上逐棒透传：
 *     /disclaimer?redirect=… → agree() → /consent?redirect=… → ConsentPage
 *     goAfterAccept → redirect || '/parent'。
 *   fix round 1（评审 Important）：不得让未同意用户裸跳目标页——那会被
 *   业务接口 403 CONSENT_REQUIRED 漏斗送进 /consent
 *   （parentAuth.handleParentApiFailure）。deferred pool（2026-12-24）补齐了
 *   漏斗自身：403 弹 /consent 现在带上 ?redirect=当前页，原目标不再丢。
 */
async function enterApp(res: SmsVerifyResponse) {
  setParentToken(res.access_token)
  const redirect = typeof route.query.redirect === 'string' ? route.query.redirect : ''
  let consented = !res.needs_consent
  if (consented) {
    try {
      consented = (await getLatestConsent()).accepted === true
    } catch {
      consented = false
    }
  }
  if (consented) {
    // 已同意：确认书不再重复，直达目标（缺省首页）。
    void router.push(redirect || '/parent')
    return
  }
  // 未同意：先进确认书，redirect 提示随链透传（disclaimer → consent）。
  void router.push(redirect ? { path: '/disclaimer', query: { redirect } } : '/disclaimer')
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

// --- sub-tab 1: password login ----------------------------------------------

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
    await enterApp(await parentPasswordLogin(account.value.trim(), password.value))
  } catch (error) {
    errorMessage.value = friendlyError(error)
  } finally {
    submitting.value = false
  }
}

// --- sub-tab 2: registration (three fields: phone / password / invite code) --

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
    await enterApp(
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
      <div class="login-topbar">
        <p class="login-wm">Ask Dr Minna</p>
        <LocaleSwitcher />
      </div>
      <div class="login-grid">
        <!-- blob 异形照片（d06 竖裁 / m03 横裁，按断点显隐；圆角四角不等值仿参考 blob） -->
        <div class="login-portrait">
          <img class="login-photo login-photo--desktop" :src="d06PortraitUrl" :alt="t('parent.login.portraitAlt')">
          <img class="login-photo login-photo--mobile" :src="m03PortraitUrl" :alt="t('parent.login.portraitAlt')">
        </div>

        <section class="login-card">
          <h1 class="login-title">Ask Dr Minna</h1>
          <p class="login-lead">{{ t('parent.login.subtitle') }}</p>

          <!-- 注册入口（D2）：说明行下方，打开展开区并切到注册子 tab -->
          <p class="login-regline">
            {{ t('parent.login.registerAsk') }}
            <button type="button" class="login-reglink" data-testid="register-link" @click="openRegister">
              {{ t('parent.login.registerInvite') }}
            </button>
          </p>

          <!-- 认识 Dr Minna：描边胶囊 → 正式 about 页（C2） -->
          <RouterLink class="login-about" to="/parent/about">{{ t('parent.about.title') }}</RouterLink>

          <!-- 方式 A：实心钮，展开/收起现有表单（可访问名=可见文本） -->
          <button
            type="button"
            class="login-method-a"
            data-testid="method-a"
            :aria-expanded="formOpen"
            :aria-controls="formOpen ? 'login-panel' : undefined"
            @click="toggleForm"
          >
            {{ t('parent.login.methodA') }}
          </button>

          <!-- 展开区：子 tab（密码登录 / 手机号注册）+ 现有两张表单原样保留 -->
          <div v-if="formOpen" id="login-panel" class="login-panel" data-testid="login-panel">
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

            <!-- Sub-tab 1: password login -->
            <form v-if="mode === 'password'" class="login-form" @submit.prevent="submitPasswordLogin">
              <label class="field">
                <span class="field-label">{{ t('parent.login.accountLabel') }}</span>
                <!-- 手机号 / 邮箱双用（D2）：不得设 inputmode=tel/numeric —— 手机上会弹
                     电话键盘只剩数字，邮箱没法输（2026-12-25 用户实测）；也不能缺
                     autocapitalize=none，否则 iOS 会把邮箱首字母自动大写。 -->
                <input
                  v-model="account"
                  type="text"
                  :placeholder="t('parent.login.accountPlaceholderPlain')"
                  autocomplete="username"
                  autocapitalize="none"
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
            </form>

            <!-- Sub-tab 2: registration — phone / password / invite code -->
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
          </div>

          <!-- 方式 B：描边占位钮（ruling D2）——点击只出「即将上线」提示，不发请求 -->
          <button type="button" class="login-method-b" data-testid="method-b" @click="showWechatToast">
            {{ t('parent.login.methodB') }}
          </button>
          <p v-if="wechatToast" class="login-wechat-toast" data-testid="wechat-toast" role="status">
            {{ t('parent.login.wechatComing') }}
          </p>

          <!-- 底部微信隐私小字两行（texts/d06.note = m03.cap，逐字） -->
          <p class="login-cap">{{ t('parent.login.wechatNote') }}</p>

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
    </div>
  </main>
</template>

<style scoped>
/* ---- 移动版式（m03-signin，390 基准） ---- */
.login-page {
  min-height: 100vh;
  background: var(--color-login-page-mobile);
  color: var(--color-body);
  font-family: var(--font-sans);
  box-sizing: border-box;
  padding: 20px 12px 28px;
}

.login-shell {
  width: 100%;
  max-width: 520px;
  margin: 0 auto;
}

.login-topbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}

.login-wm {
  margin: 0 0 14px;
  padding-left: 8px;
  font-family: var(--font-serif);
  font-size: 27px;
  font-weight: 400;
  color: var(--color-login-title-mobile);
}

.login-portrait {
  margin: 0 4px;
}

.login-photo {
  width: 100%;
  aspect-ratio: 730 / 565;
  object-fit: cover;
  display: block;
}

.login-photo--desktop {
  display: none;
}

/* blob 异形照片：四角不等值圆角仿 m03 屏幕 clip-path 的有机形状
   （顶边偏平、右肩大弯、左下大扫弧） */
.login-photo--mobile {
  border-radius: 45% 55% 42% 58% / 30% 45% 48% 52%;
}

.login-card {
  background: var(--color-login-card);
  border-radius: 18px;
  box-shadow: var(--shadow-login-card-mobile);
  padding: 26px 20px 22px;
  margin-top: 32px;
  display: flex;
  flex-direction: column;
  align-items: center;
  box-sizing: border-box;
}

.login-title {
  margin: 0 0 12px;
  font-family: var(--font-serif);
  font-size: 34px;
  font-weight: 500;
  line-height: 1.15;
  color: var(--color-login-title-mobile);
  text-align: center;
}

.login-lead {
  margin: 0 0 10px;
  font-size: 15px;
  line-height: 1.75;
  color: var(--color-login-lead-mobile);
  text-align: left;
  align-self: stretch;
  /* 参考稿 d06.lead/m03.body 自带「……听录音、\n用工具……」断行，逐字保留 */
  white-space: pre-line;
}

.login-regline {
  margin: 0 0 18px;
  font-size: 13.5px;
  color: var(--color-body);
  text-align: left;
  align-self: stretch;
}

.login-reglink {
  border: none;
  background: transparent;
  padding: 0;
  font-family: inherit;
  font-size: 13.5px;
  color: var(--color-primary);
  text-decoration: underline;
  text-underline-offset: 3px;
  cursor: pointer;
}

.login-about {
  display: inline-block;
  border: 1.5px solid var(--color-primary);
  border-radius: var(--radius-pill);
  background: transparent;
  padding: 12px 34px;
  font-family: var(--font-sans);
  font-size: 17px;
  font-weight: 500;
  color: var(--color-login-title-mobile);
  text-decoration: none;
  cursor: pointer;
  box-sizing: border-box;
}

.login-method-a,
.login-method-b {
  width: 100%;
  border: none;
  border-radius: var(--radius-pill);
  padding: 14px 18px;
  font-family: var(--font-sans);
  font-size: 18px;
  font-weight: 500;
  cursor: pointer;
  box-sizing: border-box;
}

.login-method-a {
  background: var(--color-login-a-mobile);
  color: var(--color-card);
  margin-top: 26px;
}

.login-method-a:active {
  background: var(--color-primary-active);
}

.login-method-b {
  background: var(--color-login-b-bg-mobile);
  border: 1.5px solid var(--color-primary);
  color: var(--color-login-title-mobile);
  margin-top: 14px;
}

.login-method-b:active {
  background: var(--color-panel);
}

.login-wechat-toast {
  margin: 10px 0 0;
  font-size: 13px;
  color: var(--color-login-title-mobile);
  background: var(--color-warn-bg);
  border-radius: var(--radius-pill);
  padding: 8px 18px;
}

.login-cap {
  margin: 18px 0 0;
  font-size: 11px;
  line-height: 1.7;
  color: var(--color-login-cap-mobile);
  text-align: center;
  white-space: pre-line;
}

/* ---- 展开区（方式 A 内部）：子 tab + 现有表单 ---- */
.login-panel {
  width: 100%;
  margin-top: 14px;
  background: var(--color-panel);
  border: 1px solid var(--color-border);
  border-radius: 16px;
  padding: 14px 12px 16px;
  box-sizing: border-box;
}

.mode-tabs {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 4px;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-pill);
  background: var(--color-panel);
  padding: 4px;
  margin-bottom: 14px;
}

.mode-tab {
  border: none;
  border-radius: var(--radius-pill);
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
  font-family: var(--font-mono);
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
  border-radius: var(--radius-pill);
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

/* ---- 桌面版式（d06-signin，≥1280，与外壳同一断点） ---- */
@media (min-width: 1280px) {
  .login-page {
    background: radial-gradient(ellipse at 25% 20%, var(--color-login-page-hero) 0%, var(--color-login-page) 70%);
    padding: 18px 24px 32px;
  }

  .login-shell {
    max-width: 1400px;
  }

  .login-wm {
    margin: 0;
    padding-left: 12px;
    font-size: 39px;
    font-weight: 500;
    color: var(--color-login-title);
  }

  .login-grid {
    display: grid;
    grid-template-columns: minmax(380px, 625fr) minmax(520px, 730fr);
    gap: 48px;
    align-items: center;
    margin-top: 20px;
  }

  .login-portrait {
    margin: 0;
  }

  .login-photo {
    aspect-ratio: 625 / 702;
  }

  .login-photo--mobile {
    display: none;
  }

  /* blob 异形照片：四角不等值圆角仿 d06 屏幕 clip-path 的有机形状 */
  .login-photo--desktop {
    display: block;
    border-radius: 56% 44% 46% 54% / 38% 52% 48% 62%;
  }

  .login-card {
    border-radius: 26px;
    box-shadow: var(--shadow-login-card);
    padding: 44px 45px 30px;
    margin-top: 0;
  }

  .login-title {
    font-size: 61px;
    font-weight: 600;
    color: var(--color-login-title);
    margin-bottom: 16px;
  }

  .login-lead {
    /* d06.lead 采样 27px/lh43；显式断行已回字幕串，不再靠字号凑两行 */
    font-size: 27px;
    line-height: 1.6;
    color: var(--color-heading);
    text-align: center;
    align-self: stretch;
  }

  .login-regline {
    font-size: 16px;
    text-align: center;
    margin-bottom: 22px;
  }

  .login-reglink {
    font-size: 16px;
  }

  .login-about {
    border-width: 2px;
    border-color: var(--color-login-line);
    background: var(--color-panel);
    padding: 15px 44px;
    font-size: 22px;
    color: var(--color-primary-active);
  }

  .login-method-a,
  .login-method-b {
    /* d06.btn-a-text/btn-b-text 采样 26px + letterSpacing 1.5 */
    padding: 22px 24px;
    font-size: 26px;
    letter-spacing: 1.5px;
  }

  .login-method-a {
    background: var(--color-login-a);
    margin-top: 34px;
  }

  .login-method-b {
    border-width: 2px;
    border-color: var(--color-login-line);
    background: var(--color-login-b-bg);
    color: var(--color-primary-active);
    margin-top: 20px;
  }

  .login-wechat-toast {
    font-size: 15px;
    padding: 10px 22px;
  }

  .login-cap {
    font-size: 15px;
    margin-top: 22px;
  }
}

/* 笔记本档（1280–1439）：说明行按比例收缩一档（C2 同惯例），保证参考稿的
   两行断行在此档仍是两行；≥1440 用 d06.lead 采样 27px。 */
@media (min-width: 1280px) and (max-width: 1439px) {
  .login-lead {
    font-size: 24px;
  }
}
</style>
