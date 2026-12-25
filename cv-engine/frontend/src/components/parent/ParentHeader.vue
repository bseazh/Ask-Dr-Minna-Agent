<script setup lang="ts">
// Global parent-facing top bar, rewritten for UI 对齐 07_WEBSITE (Task A2).
// Desktop (d01, ≥1280px): 107px cream bar on --color-card, two-line serif
// wordmark "Ask / Dr Minna" + leaf asset (→ /parent), the six reference nav
// items (active item carries the d11 sage underline), and on the right the
// 「退出登录」outline pill PLUS our two intentional deviations per ruling R3:
// the locale pills (简/繁/EN) and the account capsule (password change,
// consent withdrawal, account & data, account switch sheets). 1440+ sizes the
// nav 18px/42px-gap, 1280-1439 16px/24px — with the R3 additions the
// reference's 20px row cannot fit, and the e2e shell spec pins nav↔pills
// clearance at both widths (fix round 1).
// Mobile (<1280px, m01): wordmark + leaf + hamburger ONLY — 100% reference
// faithful; the account entries and locale pills live in MobileDrawer's
// bottom section (R3), and per R4 the minutes badge is gone from the bar
// (minutes render on the home quota card, avatar-call pill and myplan line).
// Wave 15: the bar height keeps publishing as --parent-header-h so
// fixed-viewport pages (text chat) can size themselves against it.
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import { setLocale, type SupportedLocale } from '../../i18n'
import { clearParentToken, getParentToken } from '../../services/parentAuth'
import { withdrawConsent } from '../../services/parentAuth'
import { fetchParentMe, setParentPassword, type ParentMe } from '../../services/parentAccount'
import { isWeakPassword } from '../../utils/passwordRules'
import { PARENT_NAV_ITEMS } from './navItems'
import MobileDrawer from './MobileDrawer.vue'
import leafUrl from '../../assets/ref/logo-leaf.png'

const { t, locale } = useI18n()
const route = useRoute()
const router = useRouter()

const me = ref<ParentMe | null>(null)
const menuOpen = ref(false)
const drawerOpen = ref(false)
const capsuleRef = ref<HTMLElement | null>(null)
const headerEl = ref<HTMLElement | null>(null)
let headerResizeObserver: ResizeObserver | null = null

// Password-change sheet (kept tiny and warm; no red error frames).
const passwordOpen = ref(false)
const passwordDraft = ref('')
const passwordConfirm = ref('')
const passwordNote = ref('')
const passwordBusy = ref(false)

// Consent-withdraw confirm sheet.
const withdrawOpen = ref(false)
const withdrawBusy = ref(false)

const languageOptions = [
  { locale: 'zh-CN' as const, badge: '简' },
  { locale: 'zh-TW' as const, badge: '繁' },
  { locale: 'en-US' as const, badge: 'EN' },
]

const schoolLabel = computed(() => {
  const school = me.value?.school_id?.trim()
  return school && school !== '-' ? school : ''
})

// 访客账号（GET /auth/me 的 guest 标记，2026-12-25 客户演示的 /guest 入口）：胶囊
// 显示本地化的「访客」，不显示后端的占位串 guest。
const isGuest = computed(() => me.value?.guest === true)

const accountLabel = computed(() => {
  if (isGuest.value) return t('parent.header.guestLabel')
  return me.value?.display_account || me.value?.phone_masked || ''
})

const initials = computed(() => {
  const label = accountLabel.value
  if (!label) return ''
  const letter = label.replace(/[^A-Za-z0-9]/g, '').slice(0, 1)
  // 「访客 / 訪客」没有拉丁字母：取首字，胶囊不落回品牌字母 M。
  if (!letter) return label.slice(0, 1)
  return letter.toUpperCase()
})

function isActive(path: string): boolean {
  if (path === '/parent') return route.path === '/parent'
  return route.path.startsWith(path)
}

function switchLocale(next: SupportedLocale): void {
  setLocale(next)
}

function toggleMenu(): void {
  menuOpen.value = !menuOpen.value
}

function closeMenu(): void {
  menuOpen.value = false
}

function toggleDrawer(): void {
  drawerOpen.value = !drawerOpen.value
}

function closeDrawer(): void {
  drawerOpen.value = false
}

function openPassword(): void {
  closeMenu()
  closeDrawer()
  passwordDraft.value = ''
  passwordConfirm.value = ''
  passwordNote.value = ''
  passwordOpen.value = true
}

async function submitPassword(): Promise<void> {
  if (passwordBusy.value) return
  if (isWeakPassword(passwordDraft.value)) {
    passwordNote.value = t('parent.header.passwordTooWeak')
    return
  }
  if (passwordDraft.value !== passwordConfirm.value) {
    passwordNote.value = t('parent.header.passwordMismatch')
    return
  }
  passwordBusy.value = true
  passwordNote.value = ''
  const account = me.value?.display_account || me.value?.phone_masked || ''
  const result = await setParentPassword(account, passwordDraft.value)
  passwordBusy.value = false
  if (result.ok) {
    passwordNote.value = t('parent.header.passwordSaved')
    passwordDraft.value = ''
    passwordConfirm.value = ''
  } else if (result.note === 'unavailable') {
    passwordNote.value = t('parent.header.passwordUnavailable')
  } else if (result.note === 'network') {
    passwordNote.value = t('u.netOffline')
  } else {
    passwordNote.value = t('parent.header.passwordRejected')
  }
}

function openWithdraw(): void {
  closeMenu()
  closeDrawer()
  withdrawOpen.value = true
}

// WP6.1: jump to the account-data page (memory switch + data requests).
function goAccountData(): void {
  closeMenu()
  void router.push('/parent/account-data')
}

async function confirmWithdraw(): Promise<void> {
  if (withdrawBusy.value) return
  withdrawBusy.value = true
  try {
    await withdrawConsent()
    // Withdrawal tears down the consent basis: back to the login funnel.
    clearParentToken()
    withdrawOpen.value = false
    void router.push('/login')
  } catch {
    withdrawBusy.value = false
    withdrawOpen.value = false
  }
}

function signOut(): void {
  closeMenu()
  closeDrawer()
  clearParentToken()
  void router.push('/login')
}

function onOutsideClick(event: MouseEvent): void {
  if (menuOpen.value && !capsuleRef.value?.contains(event.target as Node)) {
    menuOpen.value = false
  }
}

function onKeydown(event: KeyboardEvent): void {
  if (event.key === 'Escape') {
    menuOpen.value = false
    passwordOpen.value = false
    withdrawOpen.value = false
    drawerOpen.value = false
  }
}

onMounted(async () => {
  document.addEventListener('mousedown', onOutsideClick)
  document.addEventListener('keydown', onKeydown)
  // Global red line: the parent flow never shows the CyberVerse dark grid,
  // so the body skin flips to cream while any parent page is mounted.
  document.body.classList.add('parent-cream')
  // Wave 15: keep --parent-header-h in sync with the real bar height.
  if (headerEl.value && typeof ResizeObserver !== 'undefined') {
    headerResizeObserver = new ResizeObserver(entries => {
      const height = entries[0]?.borderBoxSize?.[0]?.blockSize ?? headerEl.value?.offsetHeight
      if (height) document.documentElement.style.setProperty('--parent-header-h', `${Math.round(height)}px`)
    })
    headerResizeObserver.observe(headerEl.value)
    document.documentElement.style.setProperty('--parent-header-h', `${headerEl.value.offsetHeight}px`)
  }
  // The account capsule still needs the profile (masked phone / school);
  // the minutes badge it used to feed is gone from the header (R4).
  // B13 (2026-12-24): only fetch with a token. The header also renders on the
  // router catch-all 404 page (unguarded), and a tokenless /auth/me 401 was
  // hijacking every unauthenticated render into the /login funnel.
  if (getParentToken()) me.value = await fetchParentMe()
})

onUnmounted(() => {
  document.body.classList.remove('parent-cream')
  document.removeEventListener('mousedown', onOutsideClick)
  document.removeEventListener('keydown', onKeydown)
  headerResizeObserver?.disconnect()
  headerResizeObserver = null
})
</script>

<template>
  <header ref="headerEl" class="ph-root">
    <div class="ph-inner">
      <!-- d01 字标：衬线两行 + 叶标（移动端 m01 合成一行，叶标在行尾）。 -->
      <button type="button" class="ph-brand" @click="router.push('/parent')">
        <span class="ph-wm">
          <span class="ph-wm-line">
            <span>Ask</span>
            <img class="ph-leaf ph-leaf--desktop" :src="leafUrl" alt="" aria-hidden="true" />
          </span>
          <span class="ph-wm-line ph-wm-line--2">Dr Minna</span>
          <img class="ph-leaf ph-leaf--mobile" :src="leafUrl" alt="" aria-hidden="true" />
        </span>
      </button>

      <nav class="ph-nav" :aria-label="t('parent.header.navAria')">
        <button
          v-for="item in PARENT_NAV_ITEMS"
          :key="item.path"
          type="button"
          class="ph-nav-link"
          :class="{ 'ph-nav-link--active': isActive(item.path) }"
          :aria-current="isActive(item.path) ? 'page' : undefined"
          @click="router.push(item.path)"
        >
          {{ t(item.labelKey) }}
        </button>
      </nav>

      <div class="ph-right">
        <!-- m01 汉堡（<900px 才出现）：移动端头部只有 字标+叶标+汉堡。 -->
        <button
          type="button"
          class="ph-drawer-toggle"
          data-testid="ph-drawer-toggle"
          :aria-label="t('parent.drawer.open')"
          :aria-expanded="drawerOpen"
          @click="toggleDrawer"
        >
          <svg viewBox="0 0 36 30" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" aria-hidden="true">
            <path d="M1 3h34M1 15h34M1 27h34" />
          </svg>
        </button>

        <!-- R3 有意偏离：参考站头部右侧只有「退出登录」胶囊；语言胶囊与账号
             胶囊是我们保留的既有功能（桌面端）。 -->
        <div class="ph-langs" role="group" :aria-label="t('locale.switchLabel')">
          <button
            v-for="option in languageOptions"
            :key="option.locale"
            type="button"
            class="ph-lang"
            :class="{ 'ph-lang--active': locale === option.locale }"
            @click="switchLocale(option.locale)"
          >
            {{ option.badge }}
          </button>
        </div>

        <div ref="capsuleRef" class="ph-capsule-wrap">
          <button
            type="button"
            class="ph-capsule"
            data-testid="ph-account"
            :aria-expanded="menuOpen"
            aria-haspopup="menu"
            @click="toggleMenu"
          >
            <span class="ph-avatar" aria-hidden="true">{{ initials || 'M' }}</span>
            <span class="ph-capsule-name">{{ accountLabel || t('parent.header.accountFallback') }}</span>
            <svg class="ph-caret" :class="{ 'ph-caret--open': menuOpen }" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.8">
              <path d="m4 6 4 4 4-4" stroke-linecap="round" stroke-linejoin="round" />
            </svg>
          </button>

          <div v-if="menuOpen" class="ph-menu" role="menu">
            <div class="ph-menu-profile">
              <p class="ph-menu-account">{{ accountLabel || t('parent.header.accountFallback') }}</p>
              <p v-if="schoolLabel" class="ph-menu-school">{{ t('parent.header.schoolLabel') }}{{ schoolLabel }}</p>
              <p v-if="me?.phone_masked" class="ph-menu-school">{{ me.phone_masked }}</p>
            </div>
            <!-- 访客没有密码（/guest 入口不设密码）：不出「修改密码」项。 -->
            <button v-if="!isGuest" type="button" class="ph-menu-item" role="menuitem" @click="openPassword">
              {{ t('parent.header.changePassword') }}
            </button>
            <button type="button" class="ph-menu-item" role="menuitem" @click="openWithdraw">
              {{ t('parent.header.withdrawConsent') }}
            </button>
            <!-- WP6.1: the account-data page (memory switch + delete/export
                 requests) is one tap away from the same dropdown. -->
            <button type="button" class="ph-menu-item" role="menuitem" data-testid="ph-account-data" @click="goAccountData">
              {{ t('parent.header.accountData') }}
            </button>
            <button type="button" class="ph-menu-item ph-menu-item--signout" role="menuitem" @click="signOut">
              {{ t('parent.header.signOut') }}
            </button>
          </div>
        </div>

        <!-- d01：描边胶囊「退出登录」（参考站头部右侧的唯一元素）。 -->
        <button type="button" class="ph-signout" data-testid="ph-signout" @click="signOut">
          {{ t('parent.header.signOutAction') }}
        </button>
      </div>
    </div>

    <!-- R3：移动端抽屉（字标+叶标+汉堡之外的一切入口都在这里）。 -->
    <MobileDrawer
      :open="drawerOpen"
      :guest="isGuest"
      @close="closeDrawer"
      @password="openPassword"
      @withdraw="openWithdraw"
      @sign-out="signOut"
    />

    <!-- Password change sheet -->
    <div v-if="passwordOpen" class="ph-sheet-backdrop" @click.self="passwordOpen = false">
      <div class="ph-sheet" role="dialog" aria-modal="true" :aria-label="t('parent.header.changePassword')">
        <p class="ph-sheet-title">{{ t('parent.header.changePassword') }}</p>
        <label class="ph-field">
          <span>{{ t('parent.header.newPassword') }}</span>
          <input v-model="passwordDraft" type="password" autocomplete="new-password" :placeholder="t('parent.header.passwordPlaceholder')">
        </label>
        <label class="ph-field">
          <span>{{ t('parent.header.confirmPassword') }}</span>
          <input v-model="passwordConfirm" type="password" autocomplete="new-password" :placeholder="t('parent.header.passwordPlaceholder')">
        </label>
        <p v-if="passwordNote" class="ph-sheet-note" data-testid="ph-password-note">{{ passwordNote }}</p>
        <div class="ph-sheet-actions">
          <button type="button" class="ph-btn ph-btn--ghost" @click="passwordOpen = false">
            {{ t('u.cancel') }}
          </button>
          <button type="button" class="ph-btn ph-btn--primary" :disabled="passwordBusy" @click="submitPassword">
            {{ t('u.save') }}
          </button>
        </div>
      </div>
    </div>

    <!-- Consent withdrawal confirm sheet -->
    <div v-if="withdrawOpen" class="ph-sheet-backdrop" @click.self="withdrawOpen = false">
      <div class="ph-sheet" role="dialog" aria-modal="true" :aria-label="t('parent.header.withdrawConsent')">
        <p class="ph-sheet-title">{{ t('parent.header.withdrawConsent') }}</p>
        <p class="ph-sheet-copy">{{ t('parent.header.withdrawCopy') }}</p>
        <div class="ph-sheet-actions">
          <button type="button" class="ph-btn ph-btn--ghost" @click="withdrawOpen = false">
            {{ t('u.cancel') }}
          </button>
          <button type="button" class="ph-btn ph-btn--warn" :disabled="withdrawBusy" @click="confirmWithdraw">
            {{ t('parent.header.withdrawConfirm') }}
          </button>
        </div>
      </div>
    </div>
  </header>
</template>

<style scoped>
.ph-root {
  position: sticky;
  top: 0;
  z-index: 60;
  background: var(--color-card);
  /* d01 头部：无描边，只有一条极浅的暖褐投影。 */
  box-shadow: 0 1px 0 rgba(120, 100, 60, 0.05);
}

.ph-inner {
  max-width: 1440px;
  margin: 0 auto;
  display: flex;
  align-items: center;
  padding: 0 52px;
  min-height: 107px;
  box-sizing: border-box;
}

/* 字标：衬线两行「Ask / Dr Minna」+ 叶标（d01），点击回首页。 */
.ph-brand {
  display: inline-flex;
  border: none;
  background: transparent;
  padding: 0;
  cursor: pointer;
  font-family: inherit;
  flex: none;
}

.ph-wm {
  display: flex;
  flex-direction: column;
  font-family: var(--font-serif);
  font-size: 36px;
  line-height: 31px;
  font-weight: 500;
  color: var(--color-wordmark);
  white-space: nowrap;
}

.ph-wm-line {
  display: inline-flex;
  align-items: flex-start;
  gap: 9px;
}

.ph-leaf--desktop {
  width: 38px;
  height: auto;
}

.ph-leaf--mobile {
  display: none;
}

/* 六项导航（参考 d01）：墨绿文字，当前项 sage 下划线（d11 active）。
   R3 让桌面右侧多了账号胶囊+语言胶囊（参考稿只有退出登录），六项导航在
   1440 已放不下 20px 字号 —— 1440+ 用 18px/42px 间距（≈参考比例的九成），
   1280-1439 再压到 16px/24px，保证末项与语言胶囊之间始终有净空。 */
.ph-nav {
  display: flex;
  align-items: center;
  gap: clamp(24px, 2.9vw, 42px);
  margin-left: clamp(16px, 2.5vw, 44px);
  min-width: 0;
}

.ph-nav-link {
  position: relative;
  border: none;
  background: transparent;
  font-family: inherit;
  font-size: 18px;
  font-weight: 400;
  line-height: 28px;
  color: var(--color-heading);
  padding: 6px 0;
  cursor: pointer;
  white-space: nowrap;
}

.ph-nav-link:hover {
  color: var(--color-primary-active);
}

.ph-nav-link--active {
  font-weight: 500;
}

.ph-nav-link--active::after {
  content: '';
  position: absolute;
  left: 1px;
  right: 1px;
  bottom: -6px;
  height: 4px;
  border-radius: 2px;
  background: var(--color-primary);
}

.ph-right {
  margin-left: auto;
  display: flex;
  align-items: center;
  gap: 12px;
  min-width: 0;
}

/* 汉堡（m01）：桌面隐藏，<900px 出现。 */
.ph-drawer-toggle {
  display: none;
  place-items: center;
  width: 34px;
  height: 30px;
  border: none;
  background: transparent;
  color: var(--color-primary-active);
  cursor: pointer;
  padding: 0;
}

.ph-drawer-toggle svg {
  width: 22px;
  height: 18px;
}

.ph-langs {
  display: inline-flex;
  border: 1px solid var(--color-border);
  border-radius: 999px;
  background: var(--color-card);
  overflow: hidden;
  flex: none;
}

.ph-lang {
  border: none;
  background: transparent;
  font-family: inherit;
  font-size: 11.5px;
  color: var(--color-secondary);
  padding: 5px 10px;
  cursor: pointer;
}

.ph-lang--active {
  background: var(--color-primary);
  color: var(--color-card);
}

.ph-capsule-wrap {
  position: relative;
  flex: none;
}

.ph-capsule {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  border: 1px solid var(--color-border);
  border-radius: 999px;
  background: var(--color-card);
  padding: 4px 12px 4px 5px;
  cursor: pointer;
  font-family: inherit;
  max-width: 190px;
}

.ph-avatar {
  width: 26px;
  height: 26px;
  border-radius: 50%;
  display: grid;
  place-items: center;
  background: var(--color-primary);
  color: var(--color-card);
  font-size: 12px;
  font-weight: 700;
  flex: none;
}

.ph-capsule-name {
  font-size: 12.5px;
  color: var(--color-body);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  max-width: 110px;
}

.ph-caret {
  width: 12px;
  height: 12px;
  color: var(--color-secondary);
  transition: transform 120ms ease;
  flex: none;
}

.ph-caret--open {
  transform: rotate(180deg);
}

.ph-menu {
  position: absolute;
  right: 0;
  top: calc(100% + 8px);
  width: 230px;
  border: 1px solid var(--color-border);
  border-radius: 16px;
  background: var(--color-card);
  box-shadow: 0 18px 40px rgba(27, 67, 50, 0.16);
  padding: 6px;
  z-index: 70;
}

.ph-menu-profile {
  padding: 10px 12px 8px;
  border-bottom: 1px solid var(--color-border);
  margin-bottom: 4px;
}

.ph-menu-account {
  margin: 0;
  font-size: 13.5px;
  font-weight: 700;
  color: var(--color-heading);
  word-break: break-all;
}

.ph-menu-school {
  margin: 4px 0 0;
  font-size: 11.5px;
  color: var(--color-secondary);
}

.ph-menu-item {
  width: 100%;
  border: none;
  background: transparent;
  border-radius: 10px;
  text-align: left;
  font-family: inherit;
  font-size: 13px;
  color: var(--color-body);
  padding: 9px 12px;
  cursor: pointer;
}

.ph-menu-item:hover {
  background: rgba(27, 67, 50, 0.06);
}

.ph-menu-item--signout {
  color: var(--color-urgent);
  border-top: 1px solid var(--color-border);
  border-radius: 0 0 10px 10px;
  margin-top: 2px;
}

/* d01「退出登录」描边胶囊：124×48，2px 深绿描边。 */
.ph-signout {
  flex: none;
  height: 48px;
  padding: 0 21px;
  border: 2px solid var(--color-logout);
  border-radius: 24px;
  background: transparent;
  font-family: inherit;
  font-size: 20px;
  font-weight: 500;
  line-height: 30px;
  color: var(--color-logout);
  cursor: pointer;
  white-space: nowrap;
}

.ph-signout:hover {
  background: rgba(74, 102, 80, 0.08);
}

.ph-sheet-backdrop {
  position: fixed;
  inset: 0;
  z-index: 130;
  background: rgba(27, 43, 34, 0.32);
  display: grid;
  place-items: center;
  padding: 20px;
}

.ph-sheet {
  width: 100%;
  max-width: 380px;
  border: 1px solid var(--color-border);
  border-radius: 20px;
  background: var(--color-card);
  padding: 20px 18px;
  box-shadow: 0 24px 60px rgba(27, 67, 50, 0.24);
  box-sizing: border-box;
}

.ph-sheet-title {
  margin: 0 0 12px;
  font-size: 16px;
  font-weight: 700;
  color: var(--color-heading);
}

.ph-sheet-copy {
  margin: 0 0 8px;
  font-size: 13px;
  line-height: 1.7;
  color: var(--color-secondary);
}

.ph-field {
  display: block;
  margin-top: 10px;
}

.ph-field span {
  display: block;
  font-size: 12px;
  color: var(--color-secondary);
  margin-bottom: 5px;
}

.ph-field input {
  width: 100%;
  box-sizing: border-box;
  border: 1px solid var(--color-border);
  border-radius: 12px;
  background: var(--color-card);
  padding: 10px 12px;
  font-size: 13.5px;
  color: var(--color-body);
  outline: none;
  font-family: inherit;
}

.ph-field input:focus {
  border-color: var(--color-primary);
}

.ph-sheet-note {
  margin: 10px 0 0;
  font-size: 12px;
  line-height: 1.6;
  color: var(--color-warn);
}

.ph-sheet-actions {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
  margin-top: 16px;
}

.ph-btn {
  border-radius: 999px;
  font-family: inherit;
  font-size: 13px;
  font-weight: 600;
  padding: 9px 18px;
  cursor: pointer;
}

.ph-btn--primary {
  border: none;
  background: var(--color-primary);
  color: var(--color-card);
}

.ph-btn--primary:disabled {
  background: var(--color-disabled);
  cursor: not-allowed;
}

.ph-btn--warn {
  border: none;
  background: var(--color-urgent);
  color: var(--color-card);
}

.ph-btn--ghost {
  border: 1px solid var(--color-border);
  background: transparent;
  color: var(--color-secondary);
}

/* 1280-1439 笔记本档：六项导航压到 16px/24px（R3 右侧元素不动），
   保证「我的计划」与语言胶囊之间始终有净空（e2e 10-shell 钉死）。 */
@media (min-width: 1280px) and (max-width: 1439px) {
  .ph-inner {
    padding: 0 32px;
  }

  .ph-nav {
    gap: 24px;
    margin-left: 16px;
  }

  .ph-nav-link {
    font-size: 16px;
    line-height: 24px;
  }
}

/* 移动端（m01，<1280px）：头部只剩 字标（一行）+叶标+汉堡；导航、语言胶囊、
   账号胶囊与「退出登录」胶囊全部让位（入口在抽屉里，R3）。桌面六项导航
   连同 R3 右侧元素至少需要 ~1250px，因此汉堡档从 899px 上移到 1279px，
   900-1279 的窄窗口不再出现导航挤压。 */
@media (max-width: 1279px) {
  .ph-inner {
    padding: 0 14px;
    min-height: 48px;
    gap: 10px;
  }

  .ph-wm {
    flex-direction: row;
    align-items: center;
    font-size: 20px;
    line-height: 28px;
    font-weight: 400;
    color: var(--color-wordmark-mobile);
    gap: 0;
  }

  /* 一行排布：「Ask Dr Minna」+ 行尾叶标（m01）。 */
  .ph-wm-line {
    display: inline;
    gap: 0;
  }

  .ph-wm-line--2 {
    margin-left: 0.34em;
  }

  .ph-leaf--desktop {
    display: none;
  }

  .ph-leaf--mobile {
    display: inline;
    width: 17px;
    height: auto;
    margin-left: 6px;
    align-self: center;
  }

  .ph-nav,
  .ph-langs,
  .ph-capsule-wrap,
  .ph-signout {
    display: none;
  }

  .ph-drawer-toggle {
    display: grid;
  }
}
</style>

<style>
/* Body skin for the whole parent flow (unscoped on purpose): while any parent
   page is mounted the document background loses the CyberVerse dark grid and
   turns cream. Admin workbenches never mount ParentHeader, so they keep their
   own surface. */
body.parent-cream {
  background-color: var(--color-page);
  background-image: none;
}
</style>
