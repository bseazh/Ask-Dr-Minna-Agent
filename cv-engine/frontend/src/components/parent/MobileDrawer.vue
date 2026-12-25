<script setup lang="ts">
// A2 移动端导航抽屉（UI 对齐 07_WEBSITE，D1 决定）：与桌面同列表
// （首页/认识 Dr Minna/育儿视频库/给疲惫的你/实用工具箱/我的计划 + 退出登录）
// 加底部账号区——R3 裁定：移动端头部只留 字标+叶标+汉堡（参考 m01），
// 账号入口与语言胶囊移进抽屉底部（分隔线之上）。参考包没有抽屉稿，
// 视觉沿用参考语言：奶油底、衬线字标绿、sage 下划线态（d11 active）。
// 打开时锁 body 滚动（Review Focus 2）；Esc / 遮罩点击关闭。
import { onBeforeUnmount, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import { setLocale, type SupportedLocale } from '../../i18n'
import { clearParentToken } from '../../services/parentAuth'
import { PARENT_NAV_ITEMS } from './navItems'

const props = defineProps<{
  open: boolean
  /** 访客账号（/guest 入口，2026-12-25）：没有密码，抽屉里不出「修改密码」。 */
  guest?: boolean
}>()

const emit = defineEmits<{
  close: []
  password: []
  withdraw: []
  signOut: []
}>()

const { t, locale } = useI18n()
const route = useRoute()
const router = useRouter()

const languageOptions = [
  { locale: 'zh-CN' as const, badge: '简' },
  { locale: 'zh-TW' as const, badge: '繁' },
  { locale: 'en-US' as const, badge: 'EN' },
]

function isActive(path: string): boolean {
  if (path === '/parent') return route.path === '/parent'
  return route.path.startsWith(path)
}

function switchLocale(next: SupportedLocale): void {
  setLocale(next)
}

function go(path: string): void {
  emit('close')
  if (route.path !== path) void router.push(path)
}

function signOutNow(): void {
  emit('close')
  clearParentToken()
  void router.push('/login')
}

function onKeydown(event: KeyboardEvent): void {
  if (event.key === 'Escape' && props.open) emit('close')
}

// Review Focus 2: the drawer is a full-height overlay — body must not scroll
// behind it. Inline style so the computed value is verifiably `hidden`.
watch(
  () => props.open,
  open => {
    document.body.style.overflow = open ? 'hidden' : ''
    if (open) document.addEventListener('keydown', onKeydown)
    else document.removeEventListener('keydown', onKeydown)
  },
  { immediate: true },
)

onBeforeUnmount(() => {
  document.body.style.overflow = ''
  document.removeEventListener('keydown', onKeydown)
})
</script>

<template>
  <Teleport to="body">
    <div v-if="open" data-testid="ph-drawer" class="drawer-root" role="dialog" aria-modal="true">
      <div class="drawer-veil" @click.self="emit('close')"></div>
      <nav class="drawer-panel" :aria-label="t('parent.header.navAria')">
        <button type="button" class="drawer-close" :aria-label="t('parent.drawer.close')" @click="emit('close')">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" aria-hidden="true">
            <path d="M6 6l12 12M18 6 6 18" />
          </svg>
        </button>

        <p class="drawer-brand">Ask Dr Minna</p>

        <ul class="drawer-list">
          <li v-for="item in PARENT_NAV_ITEMS" :key="item.path">
            <button
              type="button"
              class="drawer-link"
              :class="{ 'drawer-link--active': isActive(item.path) }"
              @click="go(item.path)"
            >
              {{ t(item.labelKey) }}
            </button>
          </li>
          <li>
            <button type="button" class="drawer-link drawer-link--signout" @click="signOutNow">
              {{ t('parent.header.signOutAction') }}
            </button>
          </li>
        </ul>

        <!-- 功能保留（约束 7 点名「账单」）：分钟账单 / 紧急求助原本只有首页旧页脚
             一个入口，换壳后由抽屉承接；参考稿无此二项，属有意偏离，见 evidence notes。 -->
        <ul class="drawer-list drawer-list--utility">
          <li>
            <button type="button" class="drawer-link drawer-link--small" @click="go('/parent/billing')">
              {{ t('parent.home.navBilling') }}
            </button>
          </li>
          <li>
            <button type="button" class="drawer-link drawer-link--small" @click="go('/parent/emergency')">
              {{ t('parent.home.navEmergency') }}
            </button>
          </li>
        </ul>

        <div class="drawer-divider" role="presentation"></div>

        <!-- R3：账号入口 + 语言胶囊（移动端从头部移到这里）。 -->
        <ul class="drawer-list drawer-list--account">
          <li v-if="!guest">
            <button type="button" class="drawer-link drawer-link--small" @click="emit('password'); emit('close')">
              {{ t('parent.header.changePassword') }}
            </button>
          </li>
          <li>
            <button type="button" class="drawer-link drawer-link--small" @click="emit('withdraw'); emit('close')">
              {{ t('parent.header.withdrawConsent') }}
            </button>
          </li>
          <li>
            <button
              type="button"
              class="drawer-link drawer-link--small"
              data-testid="ph-account-data"
              @click="go('/parent/account-data')"
            >
              {{ t('parent.header.accountData') }}
            </button>
          </li>
          <li>
            <button type="button" class="drawer-link drawer-link--small" @click="emit('signOut'); emit('close')">
              {{ t('parent.header.signOut') }}
            </button>
          </li>
        </ul>

        <div class="ph-langs drawer-langs" role="group" :aria-label="t('locale.switchLabel')">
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
      </nav>
    </div>
  </Teleport>
</template>

<style scoped>
.drawer-root {
  position: fixed;
  inset: 0;
  z-index: 120;
  display: grid;
  grid-template-columns: 1fr auto;
}

.drawer-veil {
  grid-area: 1 / 1;
  background: rgba(27, 43, 34, 0.32);
}

.drawer-panel {
  grid-area: 1 / 1;
  justify-self: end;
  width: min(320px, 86vw);
  height: 100%;
  box-sizing: border-box;
  background: var(--color-page);
  border-left: 1px solid var(--color-border);
  box-shadow: -18px 0 40px rgba(27, 43, 34, 0.18);
  padding: 14px 20px 28px;
  overflow-y: auto;
}

.drawer-close {
  display: grid;
  place-items: center;
  width: 34px;
  height: 34px;
  margin-left: auto;
  border: 1px solid var(--color-border);
  border-radius: 50%;
  background: var(--color-card);
  color: var(--color-heading);
  cursor: pointer;
}

.drawer-close svg {
  width: 16px;
  height: 16px;
}

.drawer-brand {
  margin: 10px 0 14px;
  font-family: var(--font-serif);
  font-size: 22px;
  font-weight: 500;
  color: var(--color-wordmark-mobile);
}

.drawer-list {
  list-style: none;
  margin: 0;
  padding: 0;
}

.drawer-link {
  position: relative;
  display: block;
  width: 100%;
  box-sizing: border-box;
  border: none;
  background: transparent;
  text-align: left;
  font-family: inherit;
  font-size: 18px;
  color: var(--color-heading);
  padding: 12px 2px;
  cursor: pointer;
}

.drawer-link--small {
  font-size: 14.5px;
  color: var(--color-body);
  padding: 10px 2px;
}

.drawer-link--signout {
  color: var(--color-logout);
  font-weight: 500;
}

.drawer-link--active {
  font-weight: 600;
}

/* d11 active 样式：sage 色下划线条。 */
.drawer-link--active::after {
  content: '';
  position: absolute;
  left: 2px;
  right: 40%;
  bottom: 6px;
  height: 4px;
  border-radius: 2px;
  background: var(--color-primary);
}

.drawer-list--utility {
  margin-top: 10px;
}

.drawer-divider {
  height: 1px;
  background: var(--color-border);
  margin: 14px 0;
}

.drawer-list--account {
  margin-bottom: 12px;
}

/* 抽屉内的语言胶囊：与头部胶囊同皮（scoped，互不影响）。 */
.drawer-langs {
  display: inline-flex;
  border: 1px solid var(--color-border);
  border-radius: 999px;
  background: var(--color-card);
  overflow: hidden;
}

.drawer-langs .ph-lang {
  border: none;
  background: transparent;
  font-family: inherit;
  font-size: 12px;
  color: var(--color-body);
  padding: 6px 14px;
  cursor: pointer;
}

.drawer-langs .ph-lang--active {
  background: var(--color-primary);
  color: var(--color-card);
  font-weight: 600;
}
</style>
