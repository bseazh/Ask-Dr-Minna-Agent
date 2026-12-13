<script setup lang="ts">
// Wave 6 admin workbench shell: full-width desktop layout with a fixed 220px
// deep-green sidebar and six primary sections. Every /admin/* page renders
// inside this layout — the 375px phone shell and the black side gutters are
// gone. Unauthenticated visitors are funnelled to /admin/login.
import { computed, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import { clearAdminToken, getAdminToken } from '../../services/adminKnowledge'

const { t } = useI18n()
const route = useRoute()
const router = useRouter()

interface NavItem {
  path: string
  labelKey: string
  icon: 'upload' | 'knowledge' | 'videos' | 'review' | 'users' | 'invites' | 'alerts' | 'billing'
}

const NAV_ITEMS: NavItem[] = [
  { path: '/admin/upload', labelKey: 'admin.workbench.navUpload', icon: 'upload' },
  { path: '/admin/knowledge', labelKey: 'admin.workbench.navKnowledge', icon: 'knowledge' },
  { path: '/admin/videos', labelKey: 'admin.workbench.navVideos', icon: 'videos' },
  { path: '/admin/review', labelKey: 'admin.workbench.navReview', icon: 'review' },
  { path: '/admin/users', labelKey: 'admin.workbench.navUsers', icon: 'users' },
  { path: '/admin/invites', labelKey: 'admin.workbench.navInvites', icon: 'invites' },
  { path: '/admin/alerts', labelKey: 'admin.workbench.navAlerts', icon: 'alerts' },
  { path: '/admin/billing', labelKey: 'admin.workbench.navBilling', icon: 'billing' },
]

const signedIn = ref(Boolean(getAdminToken()))
const activePath = computed(() => `/${route.path.split('/')[1] ?? ''}/${route.path.split('/')[2] ?? ''}`)

onMounted(() => {
  if (!getAdminToken()) {
    void router.replace({ path: '/admin/login', query: { redirect: route.fullPath } })
    return
  }
  signedIn.value = true
})

function isActive(item: NavItem): boolean {
  return activePath.value === item.path
}

function signOut(): void {
  clearAdminToken()
  signedIn.value = false
  void router.push('/admin/login')
}
</script>

<template>
  <div class="workbench">
    <aside class="sidebar">
      <div class="brand">
        <span class="brand-mark" aria-hidden="true">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6">
            <path d="M4 5.5A2.5 2.5 0 0 1 6.5 3H20v15.5H6.5A2.5 2.5 0 0 0 4 21V5.5Z" />
            <path d="M8 8h8M8 12h5" stroke-linecap="round" />
          </svg>
        </span>
        <span class="brand-copy">
          <strong>Ask Dr Minna</strong>
          <small>{{ t('admin.workbench.brandSub') }}</small>
        </span>
      </div>

      <nav class="side-nav" :aria-label="t('admin.workbench.navAria')">
        <router-link
          v-for="item in NAV_ITEMS"
          :key="item.path"
          :to="item.path"
          class="nav-item"
          :class="{ 'nav-item--active': isActive(item) }"
        >
          <svg v-if="item.icon === 'upload'" class="nav-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6">
            <path d="M12 16V5m0 0-4.5 4.5M12 5l4.5 4.5" stroke-linecap="round" stroke-linejoin="round" />
            <path d="M4 15v3.5A1.5 1.5 0 0 0 5.5 20h13a1.5 1.5 0 0 0 1.5-1.5V15" stroke-linecap="round" />
          </svg>
          <svg v-else-if="item.icon === 'knowledge'" class="nav-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6">
            <path d="M4 5.5A2.5 2.5 0 0 1 6.5 3H20v15.5H6.5A2.5 2.5 0 0 0 4 21V5.5Z" />
            <path d="M8 8h8M8 12h5" stroke-linecap="round" />
          </svg>
          <svg v-else-if="item.icon === 'videos'" class="nav-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6">
            <rect x="3" y="5" width="13" height="14" rx="2.5" />
            <path d="m16 10 5-3v10l-5-3" stroke-linejoin="round" />
          </svg>
          <svg v-else-if="item.icon === 'review'" class="nav-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6">
            <path d="M9 12.5l2.2 2.2L15.5 10" stroke-linecap="round" stroke-linejoin="round" />
            <path d="M12 3v3M12 18v3M4.5 8.7 7 10M17 14l2.5 1.3M4.5 15.3 7 14M17 10l2.5-1.3" stroke-linecap="round" />
            <circle cx="12" cy="12" r="4.2" />
          </svg>
          <svg v-else-if="item.icon === 'users'" class="nav-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6">
            <circle cx="9.5" cy="8.5" r="3.2" />
            <path d="M3.5 19c.6-3.2 3-5 6-5s5.4 1.8 6 5" stroke-linecap="round" />
            <path d="M16 5.6a3.2 3.2 0 0 1 0 5.8M17.5 14.4c1.7.7 2.8 2.2 3.2 4.1" stroke-linecap="round" />
          </svg>
          <svg v-else-if="item.icon === 'invites'" class="nav-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6">
            <path d="M4 8.5A1.5 1.5 0 0 1 5.5 7h13A1.5 1.5 0 0 1 20 8.5v2a1.8 1.8 0 0 0 0 3.5v2a1.5 1.5 0 0 1-1.5 1.5h-13A1.5 1.5 0 0 1 4 16v-2a1.8 1.8 0 0 0 0-3.5v-2Z" stroke-linejoin="round" />
            <path d="M12 8.5v1.6M12 13.4V15" stroke-linecap="round" stroke-dasharray="0.1 2.6" />
          </svg>
          <svg v-else-if="item.icon === 'alerts'" class="nav-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6">
            <path d="M12 4a5.5 5.5 0 0 1 5.5 5.5c0 4 1.2 5.4 1.9 6.1H4.6c.7-.7 1.9-2.1 1.9-6.1A5.5 5.5 0 0 1 12 4Z" stroke-linejoin="round" />
            <path d="M10 19.5a2.2 2.2 0 0 0 4 0" stroke-linecap="round" />
          </svg>
          <svg v-else class="nav-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6">
            <circle cx="12" cy="12" r="8" />
            <path d="M14.8 9.2c-.4-1-1.5-1.6-2.8-1.6-1.6 0-2.8.9-2.8 2.2 0 2.8 5.8 1.4 5.8 4.2 0 1.3-1.3 2.2-3 2.2-1.5 0-2.7-.7-3.1-1.8" stroke-linecap="round" />
          </svg>
          <span>{{ t(item.labelKey) }}</span>
        </router-link>
      </nav>

      <div class="sidebar-foot">
        <span class="foot-dot" aria-hidden="true"></span>
        <span>{{ t('admin.workbench.selfhostNote') }}</span>
      </div>
    </aside>

    <div class="workbench-main">
      <header class="topbar">
        <div class="topbar-copy">
          <p v-if="$slots.kicker || route.meta.workbenchKicker" class="topbar-kicker">
            <slot name="kicker">{{ t(String(route.meta.workbenchKicker ?? 'admin.workbench.brandSub')) }}</slot>
          </p>
          <h1 class="topbar-title">
            <slot name="title">{{ t(String(route.meta.workbenchTitle ?? 'admin.workbench.fallbackTitle')) }}</slot>
          </h1>
        </div>
        <div class="topbar-side">
          <span class="ops-chip">{{ t('admin.workbench.opsChip') }}</span>
          <button type="button" class="signout" @click="signOut">{{ t('admin.alerts.signOut') }}</button>
        </div>
      </header>

      <main class="workbench-content">
        <!-- Routed pages render through the fallback; a page can still embed
             the layout directly by filling the default slot. -->
        <slot>
          <router-view />
        </slot>
      </main>
    </div>
  </div>
</template>

<style scoped>
.workbench {
  display: flex;
  min-height: 100vh;
  background: #f2f4ec;
  color: #294d39;
  font-family: 'Noto Serif SC', 'Songti SC', serif;
  box-sizing: border-box;
}

/* ---- left sidebar: 220px, warm deep green ---- */
.sidebar {
  width: 220px;
  flex: none;
  display: flex;
  flex-direction: column;
  background: #1b4332;
  color: #e8f0e6;
  padding: 20px 14px 16px;
  box-sizing: border-box;
}

.brand {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 2px 6px 18px;
  border-bottom: 1px solid rgba(232, 240, 230, 0.16);
}

.brand-mark {
  display: grid;
  place-items: center;
  width: 38px;
  height: 38px;
  flex: none;
  border-radius: 12px;
  background: rgba(255, 253, 245, 0.12);
  color: #d8ecd2;
}

.brand-mark svg {
  width: 22px;
  height: 22px;
}

.brand-copy {
  display: grid;
  gap: 2px;
  min-width: 0;
}

.brand-copy strong {
  font-size: 15px;
  line-height: 1.2;
  color: #fdfdf8;
  letter-spacing: 0.02em;
}

.brand-copy small {
  font-size: 11px;
  color: rgba(232, 240, 230, 0.72);
}

.side-nav {
  display: grid;
  gap: 4px;
  margin-top: 16px;
}

.nav-item {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 10px 12px;
  border-radius: 12px;
  font-size: 13.5px;
  color: rgba(236, 242, 234, 0.85);
  text-decoration: none;
  transition: background 0.15s ease, color 0.15s ease;
}

.nav-item:hover {
  background: rgba(255, 253, 245, 0.08);
  color: #fdfdf8;
}

.nav-item--active,
.nav-item--active:hover {
  background: #2d6a4f;
  color: #fdfdf8;
  font-weight: 600;
}

.nav-icon {
  width: 18px;
  height: 18px;
  flex: none;
}

.sidebar-foot {
  margin-top: auto;
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 10px 6px 0;
  font-size: 11px;
  color: rgba(232, 240, 230, 0.62);
}

.foot-dot {
  width: 7px;
  height: 7px;
  flex: none;
  border-radius: 50%;
  background: #74c69d;
}

/* ---- main column ---- */
.workbench-main {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
}

.topbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  padding: 18px 28px 14px;
  border-bottom: 1px solid #dfe5d9;
  background: #f7f8f0;
}

.topbar-kicker {
  margin: 0 0 2px;
  font-family: 'Azeret Mono', ui-monospace, monospace;
  font-size: 11px;
  letter-spacing: 0.16em;
  text-transform: uppercase;
  color: #7d8b80;
}

.topbar-title {
  margin: 0;
  font-size: 21px;
  font-weight: 600;
  color: #294d39;
}

.topbar-side {
  display: flex;
  align-items: center;
  gap: 12px;
}

.ops-chip {
  border: 1px solid #dfe5d9;
  border-radius: 999px;
  background: #fffdf5;
  padding: 5px 12px;
  font-size: 12px;
  color: #3d5d49;
}

.signout {
  border: 1px solid #dfe5d9;
  border-radius: 999px;
  background: #fffdf5;
  padding: 6px 14px;
  font-size: 12px;
  font-family: inherit;
  color: #3d5d49;
  cursor: pointer;
}

.signout:hover {
  border-color: #3d5d49;
}

.workbench-content {
  flex: 1;
  min-width: 0;
  padding: 22px 28px 36px;
}

/* Wide tables inside any workbench page */
.wb-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 13px;
  background: #fffdf5;
}

.wb-table th,
.wb-table td {
  border-bottom: 1px solid #eceee0;
  padding: 10px 14px;
  text-align: left;
  vertical-align: middle;
}

.wb-table thead th {
  font-family: 'Azeret Mono', ui-monospace, monospace;
  font-size: 10.5px;
  letter-spacing: 0.08em;
  text-transform: uppercase;
  color: #6b7a6f;
  font-weight: 500;
  background: #f4f6ec;
  white-space: nowrap;
}

.wb-table tbody tr:hover {
  background: #fafbf3;
}
</style>
