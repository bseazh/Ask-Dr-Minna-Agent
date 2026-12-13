<script setup lang="ts">
// FR-RT-08 / NFR-C-02 (contract F22): the persistent "AI digital human"
// identity badge on every conversation surface. The welcome speech already
// states it (spoken_copy: 「我是 Dr Minna 的 AI 分身」); this pill keeps the
// label permanently visible. Legal styling is still pending — this calm pill
// is the interim default, and when the confirmed style arrives only this
// file changes.
defineProps<{
  /** Show the "not Dr Minna in person" note after the label (avatar call). */
  note?: boolean
}>()
</script>

<template>
  <span class="ai-badge" data-testid="ai-badge">
    <svg class="ai-badge-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" aria-hidden="true">
      <rect x="5" y="7" width="14" height="11" rx="3" />
      <path d="M12 3v4M9 12h.01M15 12h.01" stroke-linecap="round" />
      <path d="M9.5 15.2h5" stroke-linecap="round" />
    </svg>
    <span class="ai-badge-label">{{ $t('parent.aiBadge.label') }}</span>
    <span v-if="note" class="ai-badge-note">{{ $t('parent.aiBadge.note') }}</span>
  </span>
</template>

<style scoped>
.ai-badge {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  border: 1px solid var(--color-border);
  border-radius: 999px;
  background: var(--color-card);
  color: var(--color-secondary);
  padding: 3px 10px;
  font-size: 11.5px;
  font-weight: 600;
  line-height: 1.4;
  white-space: nowrap;
}

.ai-badge-icon {
  width: 13px;
  height: 13px;
  flex: none;
}

.ai-badge-note {
  color: var(--color-secondary);
  font-weight: 500;
}
</style>
