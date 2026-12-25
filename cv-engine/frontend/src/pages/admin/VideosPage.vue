<script setup lang="ts">
// Wave 6 admin video desk: drag-and-drop real MP4 upload to the streaming
// endpoint, then preview every published video with a native <video controls>
// player over the 15-minute signed link.
import { computed, onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import FileTypeIcon from '../../components/admin/FileTypeIcon.vue'
import {
  CATEGORY_LABELS_ZH,
  VIDEO_CATEGORIES,
  fetchVideoPlayUrl,
  listPublishedVideos,
  toVideoMediaUrl,
  type CatalogVideoItem,
  type VideoUploadResult,
} from '../../services/adminVideos'
import { uploadVideo } from '../../services/adminCatalog'
import { getAdminToken, type AdminApiError } from '../../services/adminKnowledge'

const { t } = useI18n()

// --- upload state ---
const dragOver = ref(false)
const pickedFile = ref<File | null>(null)
const uploadCategory = ref<string>('emotion_behavior')
const uploadTitle = ref('')
const uploading = ref(false)
const uploadProgress = ref(0)
const uploadResult = ref<VideoUploadResult | null>(null)
const uploadError = ref('')
const fileInput = ref<HTMLInputElement | null>(null)

// --- shelf state ---
const videos = ref<CatalogVideoItem[]>([])
const loadingVideos = ref(false)
const shelfError = ref('')
const playingId = ref('')
const playingUrl = ref('')
const playError = ref('')

const categoryOptions = computed(() =>
  VIDEO_CATEGORIES.map(code => ({ code, label: CATEGORY_LABELS_ZH[code] ?? code })),
)

onMounted(() => {
  if (getAdminToken()) void refreshVideos()
})

async function refreshVideos(): Promise<void> {
  loadingVideos.value = true
  shelfError.value = ''
  try {
    videos.value = await listPublishedVideos()
  } catch (error) {
    const apiError = error as AdminApiError
    shelfError.value = t('admin.videos.errList', { msg: apiError.message })
  } finally {
    loadingVideos.value = false
  }
}

// --- drag & drop ---
function onDragOver(event: DragEvent): void {
  dragOver.value = true
  event.preventDefault()
}

function onDragLeave(): void {
  dragOver.value = false
}

function onDrop(event: DragEvent): void {
  dragOver.value = false
  event.preventDefault()
  const file = event.dataTransfer?.files?.[0]
  if (file) acceptFile(file)
}

function pickFile(): void {
  fileInput.value?.click()
}

function onFileChange(event: Event): void {
  const files = (event.target as HTMLInputElement).files
  if (files && files.length) acceptFile(files[0])
}

function acceptFile(file: File): void {
  const suffix = file.name.split('.').pop()?.toLowerCase() ?? ''
  if (!['mp4', 'mov', 'webm', 'm4v'].includes(suffix)) {
    uploadError.value = t('admin.videos.errFormat')
    return
  }
  uploadError.value = ''
  pickedFile.value = file
  if (!uploadTitle.value.trim()) uploadTitle.value = file.name.replace(/\.[^.]+$/, '')
}

function clearFile(): void {
  pickedFile.value = null
  if (fileInput.value) fileInput.value.value = ''
}

async function onUpload(): Promise<void> {
  if (!pickedFile.value || uploading.value) return
  uploading.value = true
  uploadError.value = ''
  uploadResult.value = null
  // Real XHR upload.onprogress bytes; no cosmetic setInterval fill anymore.
  uploadProgress.value = 0
  try {
    uploadResult.value = await uploadVideo({
      file: pickedFile.value,
      categoryCode: uploadCategory.value,
      titleZh: uploadTitle.value.trim() || t('admin.videos.defaultTitle'),
      onProgress: progress => {
        uploadProgress.value = progress.percent
      },
    })
    uploadProgress.value = 100
    clearFile()
    uploadTitle.value = ''
    await refreshVideos()
    const fresh = uploadResult.value.item
    if (fresh) play(fresh)
  } catch (error) {
    const apiError = error as AdminApiError
    if (apiError.code === 'UNSUPPORTED_VIDEO_FORMAT') uploadError.value = t('admin.videos.errFormat')
    else if (apiError.code === 'VIDEO_TOO_LARGE') uploadError.value = t('admin.videos.errTooLarge')
    else uploadError.value = t('admin.videos.errUpload', { msg: apiError.message })
  } finally {
    uploading.value = false
  }
}

async function play(item: CatalogVideoItem): Promise<void> {
  if (playingId.value === item.id) return
  playingId.value = item.id
  playingUrl.value = ''
  playError.value = ''
  try {
    const link = await fetchVideoPlayUrl(item.id)
    playingUrl.value = toVideoMediaUrl(link.play_url)
    if (!playingUrl.value) playError.value = t('parent.library.notReady')
  } catch {
    playError.value = t('parent.library.linkFailed')
  }
}

function durationLabel(seconds: number): string {
  const total = Math.max(0, Math.round(seconds))
  const minutes = Math.floor(total / 60)
  return `${minutes}:${String(total % 60).padStart(2, '0')}`
}
</script>

<template>
  <div class="video-page">
    <section class="kpi-row">
      <article class="kpi-card">
        <span class="kpi-value">{{ videos.length }}</span>
        <span class="kpi-label">{{ t('admin.videos.kpiPublished') }}</span>
      </article>
      <article class="kpi-card kpi-card--amber">
        <span class="kpi-value">{{ videos.filter(v => v.category_code === uploadCategory).length }}</span>
        <span class="kpi-label">{{ t('admin.videos.kpiCategory', { cat: CATEGORY_LABELS_ZH[uploadCategory] ?? uploadCategory }) }}</span>
      </article>
      <article class="kpi-card kpi-card--blue">
        <span class="kpi-value">{{ uploadResult ? t('admin.videos.lastUploadOk') : '—' }}</span>
        <span class="kpi-label">
          {{ uploadResult ? `${(uploadResult.bytes / 1024 / 1024).toFixed(1)} MB` : t('admin.videos.lastUploadIdle') }}
        </span>
      </article>
    </section>

    <section class="panel">
      <h2 class="panel-title">{{ t('admin.videos.uploadTitle') }}</h2>

      <div
        class="dropzone"
        :class="{ 'dropzone--over': dragOver }"
        role="button"
        tabindex="0"
        :aria-label="t('admin.videos.dropzoneAria')"
        @click="pickFile"
        @keydown.enter="pickFile"
        @dragover="onDragOver"
        @dragleave="onDragLeave"
        @drop="onDrop"
      >
        <FileTypeIcon kind="video" class="dropzone-file-icon" />
        <p class="dropzone-hint">{{ t('admin.videos.dropzoneHint') }}</p>
        <p class="dropzone-sub">{{ t('admin.videos.dropzoneFormats') }}</p>
        <input ref="fileInput" type="file" accept=".mp4,.mov,.webm,.m4v,video/mp4" class="visually-hidden-input" tabindex="-1" @change="onFileChange" />
      </div>

      <p v-if="pickedFile" class="picked-file">
        <FileTypeIcon :filename="pickedFile.name" />
        <span class="picked-name">{{ pickedFile.name }}</span>
        <span class="picked-size">{{ (pickedFile.size / 1024 / 1024).toFixed(1) }} MB</span>
        <button type="button" class="chip-button" @click="clearFile">{{ t('admin.knowledge.removeFile') }}</button>
      </p>

      <div class="upload-fields">
        <div class="field-grid">
          <label class="field">
            <span class="field-label">{{ t('admin.videos.categoryLabel') }}</span>
            <select v-model="uploadCategory" class="field-input">
              <option v-for="opt in categoryOptions" :key="opt.code" :value="opt.code">{{ opt.label }}</option>
            </select>
          </label>
          <label class="field">
            <span class="field-label">{{ t('u.titleLabel') }}</span>
            <input v-model="uploadTitle" type="text" class="field-input" />
          </label>
        </div>
      </div>

      <div v-if="uploading" class="progress-track" aria-hidden="true">
        <div class="progress-fill" :style="{ width: `${uploadProgress}%` }"></div>
      </div>

      <p v-if="uploadError" class="warn-line">{{ uploadError }}</p>

      <div class="upload-actions">
        <button type="button" class="primary-button" :disabled="!pickedFile || uploading" @click="onUpload">
          {{ uploading ? t('admin.videos.uploading') : t('admin.videos.uploadAction') }}
        </button>
        <button type="button" class="ghost-button" :disabled="loadingVideos" @click="refreshVideos">
          {{ t('u.refresh') }}
        </button>
      </div>

      <p v-if="uploadResult" class="ok-line">
        {{ t('admin.videos.uploadDone', { id: uploadResult.item?.id ?? '', mb: (uploadResult.bytes / 1024 / 1024).toFixed(1) }) }}
      </p>
    </section>

    <section class="panel">
      <div class="shelf-head">
        <h2 class="panel-title">{{ t('admin.videos.shelfTitle') }}</h2>
        <span class="shelf-count">{{ videos.length }}</span>
      </div>

      <p v-if="loadingVideos" class="muted-line">{{ t('u.loading') }}</p>
      <p v-else-if="videos.length === 0" class="muted-line">{{ t('admin.videos.shelfEmpty') }}</p>

      <div v-else class="table-wrap">
        <table class="wb-table">
          <thead>
            <tr>
              <th scope="col" class="col-title">{{ t('admin.knowledge.colTitle') }}</th>
              <th scope="col" class="col-category">{{ t('admin.videos.colCategory') }}</th>
              <th scope="col" class="col-duration">{{ t('admin.videos.colDuration') }}</th>
              <th scope="col" class="col-status">{{ t('admin.videos.colStatus') }}</th>
              <th scope="col" class="col-actions">{{ t('admin.knowledge.colActions') }}</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="item in videos" :key="item.id">
              <td>
                <span class="row-file">
                  <FileTypeIcon kind="video" class="shelf-icon" />
                  <span class="row-copy">
                    <span class="row-title" :title="item.title_zh || item.title_en">{{ item.title_zh || item.title_en }}</span>
                    <span class="row-sub cv-mono">{{ item.id }}</span>
                  </span>
                </span>
              </td>
              <td class="cell-clip" :title="item.category_label_zh || CATEGORY_LABELS_ZH[item.category_code] || item.category_code">{{ item.category_label_zh || CATEGORY_LABELS_ZH[item.category_code] || item.category_code }}</td>
              <td class="muted-cell cv-mono">{{ durationLabel(item.duration_sec) }}</td>
              <td><span class="tag tag--green">{{ t('admin.videos.published') }}</span></td>
              <td>
                <button type="button" class="chip-button" @click="play(item)">
                  {{ playingId === item.id && playingUrl ? t('admin.videos.reload') : t('admin.videos.preview') }}
                </button>
              </td>
            </tr>
          </tbody>
        </table>
      </div>

      <p v-if="playError" class="warn-line">{{ playError }}</p>
      <video
        v-if="playingId && playingUrl"
        :key="playingUrl"
        class="preview-player"
        :src="playingUrl"
        controls
        playsinline
        preload="metadata"
      ></video>
    </section>
  </div>
</template>

<style scoped>
.video-page {
  display: grid;
  gap: 18px;
}

.kpi-row {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 14px;
}

.kpi-card {
  display: grid;
  gap: 4px;
  border: 1px solid var(--color-admin-border);
  border-radius: 16px;
  background: var(--color-admin-surface);
  padding: 16px 20px 14px;
  position: relative;
  overflow: hidden;
}

.kpi-card::before {
  content: '';
  position: absolute;
  inset: 0 auto 0 0;
  width: 4px;
  background: var(--color-success);
}

.kpi-card--amber::before {
  background: var(--color-admin-amber);
}

.kpi-card--blue::before {
  background: var(--color-admin-info);
}

.kpi-value {
  font-size: 26px;
  font-weight: 600;
  color: var(--color-admin-heading);
  line-height: 1.15;
}

.kpi-label {
  font-size: 12.5px;
  color: var(--color-admin-text-secondary);
}

.panel {
  border: 1px solid var(--color-admin-border);
  border-radius: 16px;
  background: var(--color-admin-surface);
  padding: 20px 22px;
}

.panel-title {
  margin: 0 0 12px;
  font-size: 15px;
  font-weight: 600;
  color: var(--color-admin-heading);
}

.dropzone {
  display: grid;
  justify-items: center;
  gap: 6px;
  border: 1.6px dashed var(--color-admin-dropzone-dash);
  border-radius: 14px;
  background: var(--color-admin-zone-bg);
  padding: 26px 18px;
  text-align: center;
  cursor: pointer;
  transition: background 0.15s ease, border-color 0.15s ease;
}

.dropzone:hover,
.dropzone:focus-visible,
.dropzone--over {
  background: var(--color-admin-active-bg);
  border-color: var(--color-success);
  outline: none;
}

/* Wave 11: the two-tone file glyph replaces the old line-art upload arrow. */
.dropzone-file-icon {
  --fti-size: 56px;
  margin-top: 2px;
}

.dropzone-hint {
  margin: 0;
  font-size: 13.5px;
  color: var(--color-admin-heading);
  font-weight: 600;
}

.dropzone-sub {
  margin: 0;
  font-size: 11.5px;
  color: var(--color-admin-text-muted);
}

.visually-hidden-input {
  position: absolute;
  width: 1px;
  height: 1px;
  opacity: 0;
  pointer-events: none;
}

.picked-file {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-top: 10px;
  border: 1px solid var(--color-admin-border);
  border-radius: 10px;
  background: var(--color-admin-surface-soft);
  padding: 8px 12px;
  font-size: 12.5px;
}

.picked-name {
  font-weight: 600;
  color: var(--color-admin-heading);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.picked-size {
  color: var(--color-admin-text-muted);
  flex: none;
}

.upload-fields {
  margin-top: 12px;
}

.field-grid {
  display: grid;
  grid-template-columns: minmax(180px, 260px) minmax(0, 1fr);
  gap: 10px;
}

.field {
  display: block;
}

.field-label {
  display: block;
  margin-bottom: 4px;
  font-size: 12.5px;
  color: var(--color-admin-text-secondary);
}

.field-input {
  width: 100%;
  border: 1px solid var(--color-admin-border);
  border-radius: 10px;
  background: var(--color-admin-surface-soft);
  padding: 9px 11px;
  font-family: inherit;
  font-size: 13px;
  color: var(--color-admin-heading);
  box-sizing: border-box;
  outline: none;
}

.field-input:focus {
  border-color: var(--color-success);
}

.progress-track {
  margin-top: 12px;
  height: 6px;
  border-radius: 999px;
  background: var(--color-admin-track);
  overflow: hidden;
}

.progress-fill {
  height: 100%;
  border-radius: 999px;
  background: var(--color-success);
  transition: width 0.3s ease;
}

.upload-actions {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-top: 14px;
}

.primary-button {
  border: none;
  border-radius: 999px;
  padding: 10px 20px;
  font-size: 13.5px;
  font-family: inherit;
  font-weight: 600;
  color: var(--color-admin-surface);
  background: var(--color-success);
  cursor: pointer;
}

.primary-button:disabled {
  opacity: 0.45;
  cursor: default;
}

.ghost-button {
  border: 1px solid var(--color-admin-border);
  border-radius: 999px;
  background: var(--color-admin-surface);
  padding: 9px 16px;
  font-size: 12.5px;
  font-family: inherit;
  color: var(--color-admin-btn-text);
  cursor: pointer;
}

.ghost-button:disabled {
  opacity: 0.5;
}

.shelf-head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 12px;
}

.shelf-count {
  font-family: 'Azeret Mono', ui-monospace, monospace;
  font-size: 12px;
  color: var(--color-admin-text-muted);
}

/* Wave 11: narrow workbenches scroll the shelf sideways instead of squeezing
   the action buttons. */
.table-wrap {
  margin-top: 10px;
  border: 1px solid var(--color-admin-border-soft);
  border-radius: 14px;
  overflow-x: auto;
}

/* Round 3 column widths: title wide (2-line clamp), the rest fixed-ish so
   long text ellipsizes inside its own column instead of colliding with the
   next one. Full text stays available via the title attribute. */
.col-title {
  min-width: 260px;
  max-width: 460px;
}

.col-category {
  width: 150px;
}

.col-duration {
  width: 76px;
  white-space: nowrap;
}

.col-status {
  width: 96px;
}

.col-actions {
  width: 96px;
}

.cell-clip {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.row-file {
  display: flex;
  align-items: center;
  gap: 10px;
  min-width: 0;
}

.shelf-icon {
  --fti-size: 36px;
}

/* Round 3: single clean glyph in shelf rows — the corner ext chip reads as a
   second stacked badge at 36px (dropzone keeps its chip). */
.shelf-icon :deep(.fti-badge) {
  display: none;
}

.row-copy {
  min-width: 0;
}

.row-title {
  display: -webkit-box;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 2;
  overflow: hidden;
  overflow-wrap: anywhere;
  font-weight: 600;
  color: var(--color-admin-heading);
}

.row-sub {
  display: block;
  margin-top: 2px;
  font-size: 11px;
  color: var(--color-admin-text-muted);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.muted-cell {
  color: var(--color-admin-text-muted);
  font-size: 12px;
}

.tag {
  display: inline-block;
  border-radius: 999px;
  padding: 3px 10px;
  font-size: 11.5px;
  white-space: nowrap;
}

.tag--green {
  background: var(--color-admin-ok-bg);
  color: var(--color-admin-ok);
}

.chip-button {
  border: 1px solid var(--color-admin-border);
  border-radius: 999px;
  background: var(--color-admin-surface);
  padding: 5px 12px;
  font-size: 12px;
  font-family: inherit;
  color: var(--color-admin-btn-text);
  cursor: pointer;
  white-space: nowrap;
  flex-shrink: 0;
}

.chip-button:hover {
  border-color: var(--color-success);
}

.preview-player {
  width: 100%;
  max-width: 720px;
  margin-top: 14px;
  border-radius: 14px;
  background: var(--color-admin-player-bg);
  aspect-ratio: 16 / 9;
}

.warn-line {
  margin: 12px 0 0;
  font-size: 12.5px;
  color: var(--color-admin-danger);
}

.muted-line {
  margin: 8px 0 0;
  font-size: 12.5px;
  color: var(--color-admin-text-muted);
}

.ok-line {
  margin: 12px 0 0;
  font-size: 12.5px;
  color: var(--color-admin-ok);
}

.cv-mono {
  font-family: 'Azeret Mono', ui-monospace, monospace;
}

@media (max-width: 1100px) {
  .field-grid {
    grid-template-columns: 1fr;
  }
}
</style>
