<script setup lang="ts">
// Wave 14 (Spec 18 FE-1): the knowledge-citation surface shared by the text
// chat and the voice transcript.
//
// Two calm states, one import:
//   searching  -> a lightweight status line ("正在查阅周博士资料") with a soft
//                 breathing dot; rendered while the brain digs into OpenViking.
//   citations  -> a restrained cream-green pill ("周博士理念 · 参考 N 处" /
//                 "育儿资料库 · 参考 N 处") that folds out into a gentle card
//                 listing each reference's Chinese book title, section theme,
//                 trimmed excerpt and a plain-language 深度原文/概览 badge.
//
// Defence lives in services/knowledge.ts: no `viking://` URI, `.md` filename,
// English slug or emoji can survive into this component's render.
import { computed, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import {
  isDeepRead,
  isDrMinnaCitations,
  sanitizeCitations,
  type ChatKnowledgeCitation,
} from '../../services/knowledge'

const props = defineProps<{
  /** Knowledge citations attached to one reply turn (raw backend shape). */
  citations?: ChatKnowledgeCitation[] | null
  /** Render the lightweight searching status line instead of the pill. */
  searching?: boolean
}>()

const { t } = useI18n()

const expanded = ref(false)

const entries = computed(() => sanitizeCitations(props.citations))
const pillVisible = computed(() => !props.searching && entries.value.length > 0)

const pillLabel = computed(() => {
  const group = isDrMinnaCitations(entries.value)
    ? t('parent.knowledge.drGroup')
    : t('parent.knowledge.libraryGroup')
  return `${group} · ${t('parent.knowledge.refCount', { n: entries.value.length })}`
})

function toggle() {
  if (!pillVisible.value) return
  expanded.value = !expanded.value
}
</script>

<template>
  <!-- Searching state: a soft breathing dot, no spinner, no emoji. -->
  <p v-if="searching" class="kb-searching" data-testid="kb-searching" role="status">
    <span class="kb-dot" aria-hidden="true" />
    {{ t('parent.knowledge.searching') }}
  </p>

  <!-- Collapsed pill: one restrained line under the reply bubble. -->
  <div v-else-if="pillVisible" class="citation">
    <button
      type="button"
      class="citation-pill"
      data-testid="citation-pill"
      :aria-expanded="expanded"
      aria-controls="citation-panel"
      @click="toggle"
    >
      <svg class="citation-book" viewBox="0 0 24 24" aria-hidden="true">
        <path
          d="M4.5 5.8C6.6 4.9 9 5 11.4 6.4v12.4C9 17.4 6.6 17.3 4.5 18.2Z"
          fill="#e7f2e4"
          stroke="#2f5243"
          stroke-width="1.5"
          stroke-linejoin="round"
        />
        <path
          d="M19.5 5.8C17.4 4.9 15 5 12.6 6.4v12.4c2.4-1.4 4.8-1.5 6.9-.6Z"
          fill="#fffdf7"
          stroke="#2f5243"
          stroke-width="1.5"
          stroke-linejoin="round"
        />
        <path d="M6.6 8.6h3M6.6 11h3" stroke="#3f7a5e" stroke-width="1.2" stroke-linecap="round" />
      </svg>
      <span class="citation-label">{{ pillLabel }}</span>
      <svg
        class="citation-chevron"
        :class="{ 'citation-chevron--open': expanded }"
        viewBox="0 0 24 24"
        aria-hidden="true"
      >
        <path
          d="M6.5 9.5 12 14.8l5.5-5.3"
          fill="none"
          stroke="currentColor"
          stroke-width="1.9"
          stroke-linecap="round"
          stroke-linejoin="round"
        />
      </svg>
    </button>

    <!-- Expanded card: soft milk-green, one calm entry per reference. -->
    <div v-if="expanded" id="citation-panel" class="citation-panel" data-testid="citation-panel">
      <div v-for="(item, index) in entries" :key="index" class="citation-entry" data-testid="citation-entry">
        <div class="citation-entry-head">
          <span class="citation-title">{{ item.title }}</span>
          <span class="citation-depth" :class="isDeepRead(item.depth) ? 'citation-depth--deep' : 'citation-depth--overview'">
            {{ isDeepRead(item.depth) ? t('parent.knowledge.depthDeep') : t('parent.knowledge.depthOverview') }}
          </span>
        </div>
        <p v-if="item.section" class="citation-section">{{ item.section }}</p>
        <p v-if="item.excerpt" class="citation-excerpt">{{ item.excerpt }}</p>
      </div>
    </div>
  </div>
</template>

<style scoped>
/* Searching state — same cream-green family as the rest of the parent app. */
.kb-searching {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  margin: 0;
  font-size: 12.5px;
  color: #56695d;
}

.kb-dot {
  width: 6px;
  height: 6px;
  flex: none;
  border-radius: 50%;
  background: #3f7a5e;
  animation: kb-breathe 1.6s ease-in-out infinite;
}

@keyframes kb-breathe {
  0%,
  100% {
    opacity: 0.25;
    transform: scale(0.8);
  }
  50% {
    opacity: 1;
    transform: scale(1.15);
  }
}

.citation {
  min-width: 0;
}

.citation-pill {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  max-width: 100%;
  border: 1px solid #bfd8c6;
  border-radius: 999px;
  background: #fffdf7;
  color: #2f6b4c;
  font-family: inherit;
  font-size: 11.5px;
  font-weight: 600;
  line-height: 1.4;
  padding: 4px 10px;
  cursor: pointer;
  transition: background 0.18s ease, border-color 0.18s ease;
}

.citation-pill:hover {
  background: #eef4e6;
  border-color: #3f7a5e;
}

.citation-book {
  width: 14px;
  height: 14px;
  flex: none;
}

.citation-label {
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.citation-chevron {
  width: 12px;
  height: 12px;
  flex: none;
  color: #3f7a5e;
  transition: transform 0.22s ease;
}

.citation-chevron--open {
  transform: rotate(180deg);
}

/* Expanded panel: soft milk-green card, hairline separators. */
.citation-panel {
  margin-top: 6px;
  border: 1px solid #d8e6cf;
  border-radius: 14px;
  background: #f2f7ea;
  padding: 4px 12px;
}

.citation-entry {
  padding: 9px 0;
}

.citation-entry + .citation-entry {
  border-top: 1px solid #e2dbc9;
}

.citation-entry-head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 8px;
}

.citation-title {
  font-size: 12.5px;
  font-weight: 700;
  color: #2f5243;
}

.citation-depth {
  flex: none;
  border-radius: 999px;
  font-size: 10px;
  font-weight: 600;
  padding: 2px 8px;
  white-space: nowrap;
}

/* Plain-language badges only — the L0/L1/L2 wire values never render. */
.citation-depth--deep {
  border: 1px solid #3f7a5e;
  background: #e7f2e4;
  color: #2f6b4c;
}

.citation-depth--overview {
  border: 1px solid #d6ddcd;
  background: #fffdf7;
  color: #56695d;
}

.citation-section {
  margin: 4px 0 0;
  font-size: 11.5px;
  font-weight: 600;
  color: #4d5b52;
}

.citation-excerpt {
  margin: 3px 0 0;
  font-size: 11.5px;
  line-height: 1.6;
  color: #6b7a70;
}
</style>
