<script lang="ts">
// Wave 11 admin workbench icon set: one refined two-tone SVG glyph per upload
// category (emoji-free rule). Used by the upload center, knowledge intake and
// video shelf so every file surface reads the same visual language.
export type FileTypeIconKind = 'video' | 'audio' | 'pdf' | 'doc' | 'tool'
export default {}
</script>

<script setup lang="ts">
import { computed } from 'vue'

const props = defineProps<{
  /** Real file name; its extension picks the glyph when `kind` is absent. */
  filename?: string
  /** Force a category (tab cards and dropzones use this). */
  kind?: FileTypeIconKind
}>()

const VIDEO_EXTS = ['mp4', 'mov', 'webm', 'm4v']
const AUDIO_EXTS = ['mp3', 'wav', 'm4a', 'aac', 'ogg']
const DOC_EXTS = ['doc', 'docx', 'txt', 'md']

const ext = computed(() => {
  const name = props.filename ?? ''
  const dot = name.lastIndexOf('.')
  return dot >= 0 ? name.slice(dot + 1).toLowerCase() : ''
})

const resolvedKind = computed<FileTypeIconKind>(() => {
  if (props.kind) return props.kind
  if (VIDEO_EXTS.includes(ext.value)) return 'video'
  if (AUDIO_EXTS.includes(ext.value)) return 'audio'
  if (ext.value === 'pdf') return 'pdf'
  if (DOC_EXTS.includes(ext.value)) return 'doc'
  return 'tool'
})

const badge = computed(() => {
  if (props.kind === 'tool') return 'TOOL'
  if (ext.value) return ext.value.toUpperCase().slice(0, 5)
  return 'FILE'
})
</script>

<template>
  <span class="file-type-icon" :class="`fti--${resolvedKind}`" aria-hidden="true">
    <svg viewBox="0 0 48 48" fill="none" xmlns="http://www.w3.org/2000/svg">
      <!-- shared rounded shell -->
      <rect class="fti-shell" x="2.5" y="2.5" width="43" height="43" rx="12" />

      <!-- deep-green film frame + play -->
      <g v-if="resolvedKind === 'video'">
        <rect class="fti-panel" x="10" y="15" width="28" height="18" rx="4.5" />
        <path class="fti-soft" d="M14.5 19.5v9M33.5 19.5v9" />
        <path class="fti-fill" d="M21.6 20.4 28 24l-6.4 3.6Z" />
      </g>

      <!-- teal soundwave -->
      <g v-else-if="resolvedKind === 'audio'">
        <rect class="fti-fill-soft" x="12.4" y="20.6" width="3.6" height="6.8" rx="1.8" />
        <rect class="fti-fill" x="18.9" y="16.4" width="3.6" height="15.2" rx="1.8" />
        <rect class="fti-fill-soft" x="25.4" y="12.6" width="3.6" height="22.8" rx="1.8" />
        <rect class="fti-fill" x="31.9" y="18.4" width="3.6" height="11.2" rx="1.8" />
      </g>

      <!-- brick-red folded document -->
      <g v-else-if="resolvedKind === 'pdf'">
        <path class="fti-panel" d="M15.4 11.5h10.8l7.3 7.3v15.8a2.4 2.4 0 0 1-2.4 2.4H15.4a2.4 2.4 0 0 1-2.4-2.4V13.9a2.4 2.4 0 0 1 2.4-2.4Z" />
        <path class="fti-fill" d="M26.2 11.5l7.3 7.3h-6.1a1.2 1.2 0 0 1-1.2-1.2Z" />
        <path class="fti-soft" d="M17.8 25.4h12.4M17.8 30h8.2" />
      </g>

      <!-- academy-blue manuscript -->
      <g v-else-if="resolvedKind === 'doc'">
        <path class="fti-panel" d="M15.4 11.5h10.8l7.3 7.3v15.8a2.4 2.4 0 0 1-2.4 2.4H15.4a2.4 2.4 0 0 1-2.4-2.4V13.9a2.4 2.4 0 0 1 2.4-2.4Z" />
        <path class="fti-fill" d="M26.2 11.5l7.3 7.3h-6.1a1.2 1.2 0 0 1-1.2-1.2Z" />
        <path class="fti-soft" d="M17.8 24h12.4M17.8 28.4h12.4M17.8 32.8h6.4" />
      </g>

      <!-- cream-gold toolbox -->
      <g v-else>
        <path class="fti-soft" d="M19 18.2v-3.2a3.2 3.2 0 0 1 3.2-3.2h3.6a3.2 3.2 0 0 1 3.2 3.2v3.2" />
        <rect class="fti-panel" x="10.5" y="18.2" width="27" height="16.4" rx="3.6" />
        <path class="fti-soft" d="M10.5 24.6h27" />
        <rect class="fti-fill" x="21.6" y="22.4" width="4.8" height="4.8" rx="1.3" />
      </g>
    </svg>
    <span class="fti-badge">{{ badge }}</span>
  </span>
</template>

<style scoped>
.file-type-icon {
  position: relative;
  display: inline-flex;
  flex: none;
  width: var(--fti-size, 46px);
  height: var(--fti-size, 46px);
}

.file-type-icon svg {
  width: 100%;
  height: 100%;
  display: block;
}

/* Category palettes: deep base + lighter accent on a calm tinted shell. */
.fti--video {
  --fti-base: var(--color-admin-fti-video-base);
  --fti-accent: var(--color-admin-fti-video-accent);
  --fti-tint: var(--color-admin-fti-video-tint);
  --fti-border: var(--color-admin-fti-video-border);
}

.fti--audio {
  --fti-base: var(--color-admin-fti-audio-base);
  --fti-accent: var(--color-admin-fti-audio-accent);
  --fti-tint: var(--color-admin-fti-audio-tint);
  --fti-border: var(--color-admin-fti-audio-border);
}

.fti--pdf {
  --fti-base: var(--color-admin-fti-pdf-base);
  --fti-accent: var(--color-admin-fti-pdf-accent);
  --fti-tint: var(--color-admin-fti-pdf-tint);
  --fti-border: var(--color-admin-fti-pdf-border);
}

.fti--doc {
  --fti-base: var(--color-admin-fti-doc-base);
  --fti-accent: var(--color-admin-fti-doc-accent);
  --fti-tint: var(--color-admin-fti-doc-tint);
  --fti-border: var(--color-admin-fti-doc-border);
}

.fti--tool {
  --fti-base: var(--color-admin-fti-tool-base);
  --fti-accent: var(--color-admin-fti-tool-accent);
  --fti-tint: var(--color-admin-fti-tool-tint);
  --fti-border: var(--color-admin-fti-tool-border);
}

.fti-shell {
  fill: var(--fti-tint);
  stroke: var(--fti-border);
  stroke-width: 1.6;
}

.fti-panel {
  fill: var(--color-admin-fti-shell);
  stroke: var(--fti-base);
  stroke-width: 2.3;
  stroke-linejoin: round;
}

.fti-soft {
  stroke: var(--fti-accent);
  stroke-width: 2.3;
  fill: none;
  stroke-linecap: round;
}

.fti-fill {
  fill: var(--fti-accent);
}

.fti-fill-soft {
  fill: var(--fti-base);
}

.fti-badge {
  position: absolute;
  right: -5px;
  bottom: -5px;
  padding: 1px 6px;
  border: 1px solid var(--fti-accent);
  border-radius: 999px;
  background: var(--color-admin-fti-shell);
  color: var(--fti-base);
  font-size: 8.5px;
  font-weight: 700;
  letter-spacing: 0.05em;
  line-height: 1.5;
  white-space: nowrap;
}
</style>
