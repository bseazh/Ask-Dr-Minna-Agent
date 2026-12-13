<script setup lang="ts">
// Global parent-facing top bar (Spec 16 M-A2). Warm cream white + deep green
// everywhere: brand on the left (back to /parent), the four quick nav links in
// the middle, and on the right the face-to-face minutes badge, the
// Simplified/Traditional/English switcher and the account capsule whose
// dropdown covers account info, password change, consent withdrawal and
// sign-out. Profile data comes from GET /auth/me; when that endpoint has not
// shipped yet the badge degrades to the ledger balance and the capsule hides
// the masked phone.
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import { setLocale, type SupportedLocale } from '../../i18n'
import { clearParentToken } from '../../services/parentAuth'
import { withdrawConsent } from '../../services/parentAuth'
import { getMyLedger } from '../../services/sessionHooks'
import { fetchParentMe, setParentPassword, type ParentMe } from '../../services/parentAccount'
import { isWeakPassword } from '../../utils/passwordRules'

const { t, locale } = useI18n()
const route = useRoute()
const router = useRouter()

const me = ref<ParentMe | null>(null)
const balanceSeconds = ref<number | null>(null)
const menuOpen = ref(false)
const capsuleRef = ref<HTMLElement | null>(null)
// Wave 11: collapsed nav panel for narrow screens (<900px), toggled by the
// hamburger button that replaces the inline link row.
const navOpen = ref(false)
// Wave 15 (Spec 19): publish the live bar height as a page-level CSS var so
// fixed-viewport pages (text chat) can size themselves to
// `calc(100dvh - var(--parent-header-h))` and keep the input row on screen —
// a static guess breaks whenever the collapsed nav panel changes the height.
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

const NAV_ITEMS = [
  { path: '/parent', labelKey: 'parent.header.navHome' },
  { path: '/parent/library', labelKey: 'parent.header.navLibrary' },
  { path: '/parent/toolbox', labelKey: 'parent.header.navToolbox' },
  { path: '/parent/plan', labelKey: 'parent.header.navPlan' },
] as const

const languageOptions = [
  { locale: 'zh-CN' as const, badge: '简' },
  { locale: 'zh-TW' as const, badge: '繁' },
  { locale: 'en-US' as const, badge: 'EN' },
]

const schoolLabel = computed(() => {
  const school = me.value?.school_id?.trim()
  return school && school !== '-' ? school : ''
})

const accountLabel = computed(() => me.value?.display_account || me.value?.phone_masked || '')

/** "mm:ss" face-to-face minutes badge; hidden entirely when unknown. */
const minutesBadge = computed(() => {
  if (balanceSeconds.value === null) return ''
  const total = Math.max(0, Math.floor(balanceSeconds.value))
  const minutes = Math.floor(total / 60)
  const seconds = total % 60
  return `${minutes}:${String(seconds).padStart(2, '0')}`
})

const initials = computed(() => {
  const label = accountLabel.value
  if (!label) return ''
  const letter = label.replace(/[^A-Za-z0-9]/g, '').slice(0, 1)
  return letter ? letter.toUpperCase() : ''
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

/** Wave 11: mobile nav tap — collapse the panel, then navigate. */
function goNav(path: string): void {
  navOpen.value = false
  void router.push(path)
}

function openPassword(): void {
  closeMenu()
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
  withdrawOpen.value = true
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
    navOpen.value = false
    passwordOpen.value = false
    withdrawOpen.value = false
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
  // Preferred source: GET /auth/me (Spec 16 M-A1). Ledger fallback keeps the
  // minutes badge alive while the endpoint ships in parallel.
  const profile = await fetchParentMe()
  if (profile) {
    me.value = profile
    balanceSeconds.value = profile.balance_seconds
    return
  }
  try {
    const ledger = await getMyLedger()
    balanceSeconds.value = ledger.remaining_seconds
  } catch {
    balanceSeconds.value = null
  }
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
      <button type="button" class="ph-brand" @click="router.push('/parent')">
        <span class="ph-brand-dot" aria-hidden="true">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">
            <path d="M12 4.5c4.7 0 8 3 8 6.8 0 3.9-3.3 6.8-8 6.8-.8 0-1.6-.1-2.3-.3L6 19.5l.7-2.9c-1.6-1.2-2.7-3-2.7-5.3 0-3.8 3.3-6.8 8-6.8Z" />
          </svg>
        </span>
        <span class="ph-brand-text">Ask Dr Minna</span>
      </button>

      <!-- Wave 11: narrow-screen hamburger; the inline link row hides <900px. -->
      <button
        type="button"
        class="ph-burger"
        :aria-expanded="navOpen"
        :aria-label="t('parent.header.navAria')"
        data-testid="ph-burger"
        @click="navOpen = !navOpen"
      >
        <svg v-if="!navOpen" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true">
          <path d="M4.5 7h15M4.5 12h15M4.5 17h15" />
        </svg>
        <svg v-else viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true">
          <path d="m6.5 6.5 11 11m0-11-11 11" />
        </svg>
      </button>

      <nav class="ph-nav" :aria-label="t('parent.header.navAria')">
        <button
          v-for="item in NAV_ITEMS"
          :key="item.path"
          type="button"
          class="ph-nav-link"
          :class="{ 'ph-nav-link--active': isActive(item.path) }"
          @click="router.push(item.path)"
        >
          {{ t(item.labelKey) }}
        </button>
      </nav>

      <div class="ph-right">
        <span v-if="minutesBadge" class="ph-minutes" data-testid="ph-minutes">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" aria-hidden="true">
            <path d="M12 7v5l3 2" />
            <circle cx="12" cy="12" r="8" />
          </svg>
          <span class="ph-minutes-label">{{ t('parent.header.minutesLeft') }}</span>
          <strong>{{ minutesBadge }}</strong>
        </span>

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
            <button type="button" class="ph-menu-item" role="menuitem" @click="openPassword">
              {{ t('parent.header.changePassword') }}
            </button>
            <!-- Wave 11: language switching lives here too, so hiding the
                 header pills on phone widths keeps the entry point. -->
            <div class="ph-menu-langs" role="group" :aria-label="t('locale.switchLabel')">
              <button
                v-for="option in languageOptions"
                :key="option.locale"
                type="button"
                class="ph-menu-lang"
                :class="{ 'ph-menu-lang--active': locale === option.locale }"
                @click="switchLocale(option.locale)"
              >
                {{ option.badge }}
              </button>
            </div>
            <button type="button" class="ph-menu-item" role="menuitem" @click="openWithdraw">
              {{ t('parent.header.withdrawConsent') }}
            </button>
            <button type="button" class="ph-menu-item ph-menu-item--signout" role="menuitem" @click="signOut">
              {{ t('parent.header.signOut') }}
            </button>
          </div>
        </div>
      </div>
    </div>

    <!-- Wave 11: collapsed nav panel under the bar on narrow screens. -->
    <nav v-if="navOpen" class="ph-mobile-nav" :aria-label="t('parent.header.navAria')">
      <button
        v-for="item in NAV_ITEMS"
        :key="item.path"
        type="button"
        class="ph-mobile-link"
        :class="{ 'ph-mobile-link--active': isActive(item.path) }"
        @click="goNav(item.path)"
      >
        {{ t(item.labelKey) }}
      </button>
    </nav>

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
  background: var(--color-page);
  border-bottom: 1px solid var(--color-border);
  box-shadow: 0 1px 0 rgba(27, 67, 50, 0.04);
}

.ph-inner {
  max-width: 1080px;
  margin: 0 auto;
  display: flex;
  align-items: center;
  gap: 18px;
  padding: 10px 20px;
  min-height: 58px;
  box-sizing: border-box;
}

.ph-brand {
  display: inline-flex;
  align-items: center;
  gap: 9px;
  border: none;
  background: transparent;
  padding: 0;
  cursor: pointer;
  font-family: inherit;
  flex: none;
}

.ph-brand-dot {
  width: 30px;
  height: 30px;
  border-radius: 10px;
  display: grid;
  place-items: center;
  background: var(--color-primary);
  color: var(--color-card);
}

.ph-brand-dot svg {
  width: 18px;
  height: 18px;
}

.ph-brand-text {
  font-size: 15.5px;
  font-weight: 700;
  letter-spacing: 0.02em;
  color: var(--color-heading);
  white-space: nowrap;
}

.ph-nav {
  display: flex;
  align-items: center;
  gap: 4px;
  margin-left: 8px;
  min-width: 0;
  overflow: hidden;
}

.ph-nav-link {
  border: none;
  background: transparent;
  border-radius: 999px;
  font-family: inherit;
  font-size: 13.5px;
  color: var(--color-body);
  padding: 8px 14px;
  cursor: pointer;
  white-space: nowrap;
}

.ph-nav-link:hover {
  background: rgba(27, 67, 50, 0.07);
}

.ph-nav-link--active {
  background: var(--color-primary);
  color: var(--color-card);
  font-weight: 600;
}

/* Wave 11: hamburger — hidden on wide screens, the inline nav takes over. */
.ph-burger {
  display: none;
  align-items: center;
  justify-content: center;
  width: 34px;
  height: 34px;
  border: 1px solid var(--color-border);
  border-radius: 10px;
  background: var(--color-card);
  color: var(--color-heading);
  cursor: pointer;
  flex: none;
}

.ph-burger svg {
  width: 18px;
  height: 18px;
}

.ph-mobile-nav {
  display: none;
}

.ph-right {
  margin-left: auto;
  display: flex;
  align-items: center;
  gap: 10px;
  min-width: 0;
}

.ph-minutes {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  border: 1px solid var(--color-border);
  border-radius: 999px;
  background: var(--color-card);
  color: var(--color-heading);
  padding: 5px 12px;
  white-space: nowrap;
}

.ph-minutes svg {
  width: 14px;
  height: 14px;
  color: var(--color-primary);
}

.ph-minutes-label {
  font-size: 11px;
  color: var(--color-secondary);
}

.ph-minutes strong {
  font-size: 12.5px;
  font-variant-numeric: tabular-nums;
  font-family: var(--font-mono);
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

/* Wave 11: in-menu language pills — the phone-width fallback entry. */
.ph-menu-langs {
  display: flex;
  gap: 6px;
  padding: 6px 12px 4px;
}

.ph-menu-lang {
  border: 1px solid var(--color-border);
  border-radius: 999px;
  background: var(--color-card);
  font-family: inherit;
  font-size: 12px;
  color: var(--color-body);
  padding: 4px 12px;
  cursor: pointer;
}

.ph-menu-lang--active {
  background: var(--color-primary);
  border-color: var(--color-primary);
  color: var(--color-card);
  font-weight: 600;
}

.ph-menu-item--signout {
  color: var(--color-urgent);
  border-top: 1px solid var(--color-border);
  border-radius: 0 0 10px 10px;
  margin-top: 2px;
}

.ph-sheet-backdrop {
  position: fixed;
  inset: 0;
  z-index: 90;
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

/* Narrow screens: the middle nav collapses into the hamburger panel and the
   account capsule shortens so 375px stays single-row. */
@media (max-width: 900px) {
  .ph-inner {
    gap: 10px;
    padding: 8px 12px;
    min-height: 52px;
  }

  .ph-nav {
    display: none;
  }

  .ph-burger {
    display: inline-flex;
  }

  .ph-mobile-nav {
    display: flex;
    flex-wrap: wrap;
    gap: 6px;
    padding: 10px 14px 12px;
    border-top: 1px solid var(--color-border);
    background: var(--color-panel);
  }

  .ph-mobile-link {
    border: 1px solid var(--color-border);
    border-radius: 999px;
    background: var(--color-card);
    font-family: inherit;
    font-size: 13px;
    color: var(--color-body);
    padding: 8px 16px;
    cursor: pointer;
  }

  .ph-mobile-link--active {
    background: var(--color-primary);
    border-color: var(--color-primary);
    color: var(--color-card);
    font-weight: 600;
  }

  .ph-minutes-label {
    display: none;
  }

  .ph-capsule-name {
    display: none;
  }

  .ph-capsule {
    padding: 4px 9px 4px 5px;
  }
}

/* Phone widths: keep one clean row — the header pills move into the account
   menu (locale) and the brand text shrinks, so 375px never overflows even with
   the Wave 11 hamburger in the row. */
@media (max-width: 560px) {
  .ph-brand-text {
    font-size: 15px;
  }

  .ph-langs {
    display: none;
  }

  .ph-minutes {
    padding: 5px 10px;
    gap: 5px;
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
