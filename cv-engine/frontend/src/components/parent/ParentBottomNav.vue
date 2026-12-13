<script setup lang="ts">
// WP4 (plan section 7): the mobile bottom tab bar with the four confirmed
// destinations — home, voice chat, text chat, my plan. Shown below 900px on
// non-immersive parent pages (the header decides via its `immersive` prop);
// desktop keeps the inline header nav. Icons stay inline SVG so the bar adds
// no asset weight and inherits the cream/green design tokens.
import { computed } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'

const { t } = useI18n()
const route = useRoute()
const router = useRouter()

const TABS = [
  { path: '/parent', labelKey: 'parent.bottomNav.home' },
  { path: '/parent/voice', labelKey: 'parent.bottomNav.voice' },
  { path: '/parent/chat', labelKey: 'parent.bottomNav.chat' },
  { path: '/parent/plan', labelKey: 'parent.bottomNav.plan' },
] as const

const activePath = computed(() => {
  if (route.path.startsWith('/parent/chat')) return '/parent/chat'
  if (route.path.startsWith('/parent/voice')) return '/parent/voice'
  if (route.path.startsWith('/parent/plan')) return '/parent/plan'
  if (route.path === '/parent' || route.path.startsWith('/parent/library')
    || route.path.startsWith('/parent/articles') || route.path.startsWith('/parent/audio')
    || route.path.startsWith('/parent/toolbox')) return '/parent'
  return ''
})

function isActive(path: string): boolean {
  return activePath.value === path
}

function go(path: string): void {
  if (route.path !== path) void router.push(path)
}
</script>

<template>
  <nav class="pbn-root" :aria-label="t('parent.bottomNav.ariaLabel')" data-testid="parent-bottom-nav">
    <button
      v-for="tab in TABS"
      :key="tab.path"
      type="button"
      class="pbn-tab"
      :class="{ 'pbn-tab--active': isActive(tab.path) }"
      :aria-current="isActive(tab.path) ? 'page' : undefined"
      @click="go(tab.path)"
    >
      <svg v-if="tab.path === '/parent'" class="pbn-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
        <path d="M4 11.2 12 4.5l8 6.7" />
        <path d="M6 10v9h12v-9" />
      </svg>
      <svg v-else-if="tab.path === '/parent/voice'" class="pbn-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
        <rect x="9" y="3.5" width="6" height="11" rx="3" />
        <path d="M5.5 11.5a6.5 6.5 0 0 0 13 0" />
        <path d="M12 18v2.5" />
      </svg>
      <svg v-else-if="tab.path === '/parent/chat'" class="pbn-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
        <path d="M12 4.5c4.7 0 8 3 8 6.8 0 3.9-3.3 6.8-8 6.8-.8 0-1.6-.1-2.3-.3L6 19.5l.7-2.9c-1.6-1.2-2.7-3-2.7-5.3 0-3.8 3.3-6.8 8-6.8Z" />
      </svg>
      <svg v-else class="pbn-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
        <path d="M6 20V9m6 11V4m6 16v-7" />
      </svg>
      <span class="pbn-label">{{ t(tab.labelKey) }}</span>
    </button>
  </nav>
</template>

<style scoped>
.pbn-root {
  position: fixed;
  left: 0;
  right: 0;
  bottom: 0;
  z-index: 60;
  display: none;
  grid-template-columns: repeat(4, 1fr);
  background: var(--color-card, #fffdf5);
  border-top: 1px solid var(--color-border, #dfe5d9);
  padding-bottom: env(safe-area-inset-bottom);
  box-shadow: 0 -6px 18px rgba(27, 67, 50, 0.06);
}

@media (max-width: 899px) {
  .pbn-root {
    display: grid;
  }
}

.pbn-tab {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 3px;
  padding: 8px 0 7px;
  border: 0;
  background: transparent;
  color: var(--color-secondary, #6b7a6f);
  font-family: inherit;
  font-size: 11px;
  line-height: 1.2;
  cursor: pointer;
}

.pbn-icon {
  width: 22px;
  height: 22px;
}

.pbn-tab--active {
  color: var(--color-primary, #2b5c2e);
  font-weight: 600;
}

.pbn-tab--active .pbn-label {
  text-decoration: none;
}
</style>
