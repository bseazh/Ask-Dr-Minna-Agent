<script setup lang="ts">
import { useI18n } from 'vue-i18n'
import { setLocale, type SupportedLocale } from '../../i18n'

const { t, locale } = useI18n()

const OPTIONS: ReadonlyArray<{
  locale: SupportedLocale
  badge: string
  lang: string
}> = [
  { locale: 'zh-CN', badge: '简', lang: 'zh-Hans' },
  { locale: 'zh-TW', badge: '繁', lang: 'zh-Hant-HK' },
  { locale: 'en-US', badge: 'EN', lang: 'en' },
]

function selectLocale(next: SupportedLocale): void {
  setLocale(next)
}
</script>

<template>
  <div
    class="locale-pill"
    role="group"
    data-testid="locale-switcher"
    :aria-label="t('locale.switchLabel')"
  >
    <button
      v-for="option in OPTIONS"
      :key="option.locale"
      type="button"
      class="locale-pill-btn"
      :class="{ 'locale-pill-btn--active': locale === option.locale }"
      :aria-pressed="locale === option.locale"
      :lang="option.lang"
      :data-testid="`locale-btn-${option.locale}`"
      @click="selectLocale(option.locale)"
    >
      {{ option.badge }}
    </button>
  </div>
</template>

<style scoped>
.locale-pill {
  display: inline-flex;
  align-items: center;
  border: 1px solid var(--color-border);
  border-radius: 999px;
  background: var(--color-card);
  overflow: hidden;
  flex: none;
}

.locale-pill-btn {
  border: none;
  background: transparent;
  color: var(--color-secondary);
  font-family: inherit;
  font-size: 12px;
  font-weight: 600;
  line-height: 1;
  padding: 7px 10px;
  min-height: 30px;
  cursor: pointer;
  transition: background-color 140ms ease, color 140ms ease;
}

.locale-pill-btn:hover:not(.locale-pill-btn--active) {
  color: var(--color-heading);
}

.locale-pill-btn--active {
  background: var(--color-primary);
  color: var(--color-card);
}

.locale-pill-btn:focus-visible {
  outline: 2px solid var(--color-primary);
  outline-offset: -2px;
}
</style>
