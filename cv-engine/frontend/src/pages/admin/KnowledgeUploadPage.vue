<script setup lang="ts">
// Wave 6 admin knowledge workbench: KPI cards, the drag-and-drop upload zone
// and the OpenViking shelf plus admin-uploaded versions, with the live
// retrieval tester as a footer debug panel (Round 4). Replaces the old
// max-w-4xl bare-form page.
import { computed, onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import FileTypeIcon, { type FileTypeIconKind } from '../../components/admin/FileTypeIcon.vue'
import {
  fetchWhitelist,
  getAdminToken,
  listOvBooks,
  listVersions,
  testSearch,
  tickJobs,
  uploadKnowledge,
  type AdminApiError,
  type KnowledgeUploadResult,
  type KnowledgeVersionRow,
  type OvBook,
  type TestSearchResult,
} from '../../services/adminKnowledge'

const { t } = useI18n()

const ASSET_TYPES = ['pdf', 'docx', 'text', 'audio', 'video', 'tool'] as const

// --- shelf state ---
const books = ref<OvBook[]>([])
const versions = ref<KnowledgeVersionRow[]>([])
const whitelistCount = ref(0)
const loadingShelf = ref(false)
const shelfError = ref('')

// --- upload form state ---
const title = ref('')
const licenseSource = ref('')
const assetType = ref<string>('pdf')
const pickedFile = ref<File | null>(null)
const pastedText = ref('')
const dragOver = ref(false)
const uploading = ref(false)
const uploadResult = ref<KnowledgeUploadResult | null>(null)
const uploadError = ref('')
const fileInput = ref<HTMLInputElement | null>(null)

// --- retrieval tester state ---
const searchQuery = ref('')
const searching = ref(false)
const searchResult = ref<TestSearchResult | null>(null)
const searchError = ref('')

const pendingVersions = computed(() =>
  versions.value.filter(row => row.publish_status === 'pending_review').length,
)

const kpis = computed(() => [
  { label: t('admin.knowledge.kpiAssets'), value: books.value.length + versions.value.length, tone: 'green' },
  { label: t('admin.knowledge.kpiPending'), value: pendingVersions.value, tone: 'amber' },
  // Wave 11: the 18 seeded OpenViking core books are whitelisted by
  // construction, so this KPI is the core shelf plus admin-published
  // additions — not the bare API count that can read 0 while the shelf is
  // fully live.
  { label: t('admin.knowledge.kpiWhitelist'), value: books.value.length + whitelistCount.value, tone: 'blue' },
])

const canSubmit = computed(() =>
  Boolean(title.value.trim() && licenseSource.value.trim() && (pickedFile.value || pastedText.value.trim())),
)

onMounted(() => {
  if (getAdminToken()) void refreshShelf()
})

async function refreshShelf(): Promise<void> {
  loadingShelf.value = true
  shelfError.value = ''
  try {
    const [ovBooks, allVersions, whitelist] = await Promise.all([
      listOvBooks().catch(() => [] as OvBook[]),
      listVersions('all').catch(() => ({ versions: [] as KnowledgeVersionRow[], count: 0, scope: 'all' })),
      fetchWhitelist().catch(() => ({ published_uris: [] as string[], count: 0 })),
    ])
    books.value = ovBooks
    versions.value = allVersions.versions
    whitelistCount.value = Number(whitelist.count) || 0
  } catch (error) {
    shelfError.value = t('admin.knowledge.errShelf', { msg: (error as AdminApiError).message })
  } finally {
    loadingShelf.value = false
  }
}

// --- drag & drop upload zone ---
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
  pickedFile.value = file
  if (!title.value.trim()) title.value = file.name.replace(/\.[^.]+$/, '')
  assetType.value = guessAssetType(file)
}

function guessAssetType(file: File): string {
  const suffix = file.name.split('.').pop()?.toLowerCase() ?? ''
  if (['mp3', 'wav', 'm4a', 'aac'].includes(suffix)) return 'audio'
  if (['mp4', 'mov'].includes(suffix)) return 'video'
  if (suffix === 'pdf') return 'pdf'
  if (['doc', 'docx'].includes(suffix)) return 'docx'
  return 'text'
}

function clearFile(): void {
  pickedFile.value = null
  if (fileInput.value) fileInput.value.value = ''
}

async function onUpload(): Promise<void> {
  if (!canSubmit.value || uploading.value) return
  uploading.value = true
  uploadError.value = ''
  uploadResult.value = null
  try {
    uploadResult.value = await uploadKnowledge({
      title: title.value.trim(),
      assetType: assetType.value,
      licenseSource: licenseSource.value.trim(),
      file: pickedFile.value,
      text: pickedFile.value ? undefined : pastedText.value,
    })
    title.value = ''
    clearFile()
    pastedText.value = ''
    await runTick()
    await refreshShelf()
  } catch (error) {
    const apiError = error as AdminApiError
    uploadError.value =
      apiError.code === 'LICENSE_REQUIRED'
        ? t('admin.upload.errLicenseRequired')
        : t('admin.upload.errUpload', { msg: apiError.message })
  } finally {
    uploading.value = false
  }
}

/** One inline worker tick so the version leaves `transcribing`/`parsing` right away. */
async function runTick(): Promise<void> {
  try {
    await tickJobs()
  } catch {
    // Non-blocking: a worker process picks the job up later in production.
  }
}

// --- live retrieval tester ---
async function runSearch(): Promise<void> {
  const query = searchQuery.value.trim()
  if (!query || searching.value) return
  searching.value = true
  searchError.value = ''
  searchResult.value = null
  try {
    searchResult.value = await testSearch(query, 5)
  } catch (error) {
    const apiError = error as AdminApiError
    searchError.value = t('admin.knowledge.errSearch', { msg: apiError.message })
  } finally {
    searching.value = false
  }
}

// Spec 16 M-B2: the 18 seeded parenting books under
// viking://resources/parenting-books/ are whitelisted by construction; keep
// the badge green even against a backend that predates the flag fix.
function isWhitelisted(uri: string, inWhitelist: boolean | undefined): boolean {
  return Boolean(inWhitelist) || uri.startsWith('viking://resources/parenting-books/')
}

function typeBadge(rowType: string): string {
  return rowType.toUpperCase()
}

function parseTone(status: string): string {
  return status === 'ready' || status === 'parsed' ? 'green' : status === 'failed' ? 'red' : 'amber'
}

function publishTone(status: string): string {
  return status === 'published' ? 'green' : status === 'pending_review' ? 'amber' : 'red'
}

// Wave 11: enum statuses render as proper localized pills, never raw English.
const STATUS_KEYS: Record<string, string> = {
  ready: 'admin.status.ready',
  parsed: 'admin.status.parsed',
  parsing: 'admin.status.parsing',
  transcribing: 'admin.status.transcribing',
  failed: 'admin.status.failed',
  published: 'admin.status.published',
  unpublished: 'admin.status.unpublished',
  pending_review: 'admin.status.pendingReview',
  rejected: 'admin.status.rejected',
}

function statusLabel(status: string): string {
  const key = STATUS_KEYS[status]
  return key ? t(key) : status
}

// Wave 11: shelf rows carry the same two-tone glyph as the intake forms.
function assetIconKind(assetType: string): FileTypeIconKind {
  const asset = assetType.toLowerCase()
  if (asset.includes('mp4') || asset.includes('video')) return 'video'
  if (asset.includes('mp3') || asset.includes('wav') || asset.includes('audio')) return 'audio'
  if (asset.includes('pdf')) return 'pdf'
  if (asset.includes('tool')) return 'tool'
  return 'doc'
}

function excerpt(item: OvBook): string {
  return item.abstract.length > 90 ? `${item.abstract.slice(0, 90)}…` : item.abstract
}
</script>

<template>
  <div class="kb-page">
    <!-- KPI cards -->
    <section class="kpi-row">
      <article v-for="kpi in kpis" :key="kpi.label" class="kpi-card" :class="`kpi-card--${kpi.tone}`">
        <span class="kpi-value">{{ kpi.value }}</span>
        <span class="kpi-label">{{ kpi.label }}</span>
      </article>
    </section>

    <p v-if="shelfError" class="warn-line">{{ shelfError }}</p>

    <!-- Round 4: single-column flow. The retrieval tester is a secondary
         debug tool and moves BELOW the shelf instead of occupying the
         first-screen right column. -->
    <section class="panel upload-panel">
      <h2 class="panel-title">{{ t('admin.upload.newUploadTitle') }}</h2>

      <div
        class="dropzone"
        :class="{ 'dropzone--over': dragOver }"
        role="button"
        tabindex="0"
        :aria-label="t('admin.knowledge.dropzoneAria')"
        @click="pickFile"
        @keydown.enter="pickFile"
        @dragover="onDragOver"
        @dragleave="onDragLeave"
        @drop="onDrop"
      >
        <FileTypeIcon kind="doc" class="dropzone-file-icon" />
        <p class="dropzone-hint">{{ t('admin.knowledge.dropzoneHint') }}</p>
        <p class="dropzone-sub">{{ t('admin.knowledge.dropzoneFormats') }}</p>
        <input ref="fileInput" type="file" class="visually-hidden-input" tabindex="-1" @change="onFileChange" />
      </div>

      <p v-if="pickedFile" class="picked-file">
        <FileTypeIcon :filename="pickedFile.name" />
        <span class="picked-name">{{ pickedFile.name }}</span>
        <span class="picked-size">{{ (pickedFile.size / 1024 / 1024).toFixed(2) }} MB</span>
        <button type="button" class="chip-button" @click.stop="clearFile">{{ t('admin.knowledge.removeFile') }}</button>
      </p>

      <div class="upload-fields">
        <label class="field">
          <span class="field-label">{{ t('u.titleLabel') }}</span>
          <input v-model="title" type="text" class="field-input" />
        </label>
        <div class="field-grid">
          <label class="field">
            <span class="field-label">{{ t('admin.upload.assetType') }}</span>
            <select v-model="assetType" class="field-input">
              <option v-for="item in ASSET_TYPES" :key="item" :value="item">{{ item }}</option>
            </select>
          </label>
          <label class="field">
            <span class="field-label">{{ t('admin.upload.licenseSource') }}</span>
            <input
              v-model="licenseSource"
              type="text"
              :placeholder="t('admin.upload.licensePlaceholder')"
              class="field-input"
            />
          </label>
        </div>
        <details class="paste-box">
          <summary>{{ t('admin.upload.pasteText') }}</summary>
          <textarea v-model="pastedText" rows="4" class="field-input paste-area" />
        </details>
      </div>

      <p v-if="uploadError" class="warn-line">{{ uploadError }}</p>

      <div class="upload-actions">
        <button type="button" :disabled="!canSubmit || uploading" class="primary-button" @click="onUpload">
          {{ uploading ? t('admin.upload.uploading') : t('admin.upload.uploadAndParse') }}
        </button>
        <button type="button" class="ghost-button" @click="runTick().then(refreshShelf)">
          {{ t('admin.upload.processQueue') }}
        </button>
        <button type="button" class="ghost-button" :disabled="loadingShelf" @click="refreshShelf">
          {{ t('u.refresh') }}
        </button>
      </div>

      <p v-if="uploadResult" class="ok-line">
        {{ t('admin.upload.versionCreated') }}: {{ uploadResult.version_id }} ·
        {{ t('admin.upload.parseShort') }} {{ statusLabel(uploadResult.parse_status) }} ·
        {{ t('admin.upload.publishShort') }} {{ statusLabel(uploadResult.publish_status) }}
      </p>
    </section>

    <!-- Book shelf + uploaded versions -->
    <section class="panel shelf-panel">
      <div class="shelf-head">
        <h2 class="panel-title">{{ t('admin.knowledge.shelfTitle') }}</h2>
        <span class="shelf-count">{{ books.length + versions.length }} {{ t('admin.knowledge.shelfUnit') }}</span>
      </div>

      <p v-if="loadingShelf" class="muted-line">{{ t('u.loading') }}</p>

      <div v-else class="table-wrap">
        <table class="wb-table">
          <thead>
            <tr>
              <th scope="col" class="col-title">{{ t('admin.knowledge.colTitle') }}</th>
              <th scope="col" class="col-type">{{ t('admin.knowledge.colType') }}</th>
              <th scope="col" class="col-license">{{ t('admin.review.licenseSource') }}</th>
              <th scope="col" class="col-parse">{{ t('admin.review.parseStatus') }}</th>
              <th scope="col" class="col-publish">{{ t('admin.review.publishStatus') }}</th>
              <th scope="col" class="col-actions">{{ t('admin.knowledge.colActions') }}</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="book in books" :key="book.uri">
              <td class="cell-title">
                <span class="row-file">
                  <FileTypeIcon kind="pdf" class="shelf-icon" />
                  <span class="row-copy">
                    <span class="row-title" :title="book.title">{{ book.title }}</span>
                    <span class="row-sub" :title="excerpt(book)">{{ excerpt(book) }}</span>
                  </span>
                </span>
              </td>
              <td><span class="badge">PDF</span></td>
              <td class="muted-cell">{{ t('admin.knowledge.bookLicense') }}</td>
              <td><span class="tag tag--green">{{ t('admin.knowledge.parsedDone') }}</span></td>
              <td><span class="tag tag--blue">{{ t('admin.knowledge.ovLive') }}</span></td>
              <td>
                <button
                  type="button"
                  class="chip-button"
                  @click="searchQuery = t('admin.knowledge.bookProbeQuery', { title: book.title }); runSearch()"
                >
                  {{ t('admin.knowledge.tryRetrieve') }}
                </button>
              </td>
            </tr>
            <tr v-for="row in versions" :key="row.version_id">
              <td class="cell-title">
                <span class="row-file">
                  <FileTypeIcon :kind="assetIconKind(row.asset_type)" class="shelf-icon" />
                  <span class="row-copy">
                    <span class="row-title" :title="row.title || row.version_id">{{ row.title || row.version_id }}</span>
                    <span class="row-sub cv-mono" :title="`${row.version_id} · v${row.version_no ?? 1}`">{{ row.version_id }} · v{{ row.version_no ?? 1 }}</span>
                  </span>
                </span>
              </td>
              <td><span class="badge">{{ typeBadge(row.asset_type) }}</span></td>
              <td class="muted-cell">{{ row.license_source || '—' }}</td>
              <td><span class="tag" :class="`tag--${parseTone(row.parse_status)}`">{{ statusLabel(row.parse_status) }}</span></td>
              <td><span class="tag" :class="`tag--${publishTone(row.publish_status)}`">{{ statusLabel(row.publish_status) }}</span></td>
              <td>
                <router-link class="chip-button" to="/admin/review">{{ t('admin.knowledge.gotoReview') }}</router-link>
              </td>
            </tr>
            <tr v-if="books.length === 0 && versions.length === 0">
              <td colspan="6" class="muted-cell">{{ t('admin.knowledge.shelfEmpty') }}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>

    <!-- OpenViking live retrieval tester: a secondary debug tool, kept at the
         page footer (Round 4) — it must not occupy the first screen. -->
    <section class="panel search-panel">
      <h2 class="panel-title">{{ t('admin.knowledge.searchTitle') }}</h2>
      <p class="panel-sub">{{ t('admin.knowledge.searchSub') }}</p>

      <div class="search-row">
        <input
          v-model="searchQuery"
          type="text"
          class="field-input"
          :placeholder="t('admin.knowledge.searchPlaceholder')"
          @keydown.enter="runSearch"
        />
        <button type="button" class="primary-button search-button" :disabled="searching || !searchQuery.trim()" @click="runSearch">
          {{ searching ? t('admin.knowledge.searching') : t('admin.knowledge.searchAction') }}
        </button>
      </div>

      <p v-if="searchError" class="warn-line">{{ searchError }}</p>

      <template v-if="searchResult">
        <p class="search-meta">
          {{ t('admin.knowledge.searchBackend') }} <strong>{{ searchResult.backend }}</strong>
          · {{ t('admin.knowledge.searchLatency', { ms: searchResult.latency_ms }) }}
          · {{ t('admin.knowledge.searchHits', { n: searchResult.count }) }}
        </p>
        <p v-if="searchResult.hits.length === 0" class="muted-line">{{ t('admin.knowledge.searchEmpty') }}</p>
        <ul v-else class="hit-list">
          <li v-for="(hit, index) in searchResult.hits" :key="`${hit.uri}-${index}`" class="hit-card">
            <div class="hit-top">
              <span class="hit-title">{{ hit.title }}</span>
              <span class="tag" :class="isWhitelisted(hit.uri, hit.in_whitelist) ? 'tag--green' : 'tag--red'">
                {{ isWhitelisted(hit.uri, hit.in_whitelist) ? t('admin.knowledge.inWhitelist') : t('admin.knowledge.notInWhitelist') }}
              </span>
            </div>
            <p class="hit-snippet">{{ hit.snippet }}</p>
            <p class="hit-uri">{{ hit.uri }}</p>
          </li>
        </ul>
      </template>
      <p v-else-if="!searchError" class="muted-line">{{ t('admin.knowledge.searchIdle') }}</p>
    </section>
  </div>
</template>

<style scoped>
.kb-page {
  display: grid;
  gap: 18px;
}

/* ---- KPI cards ---- */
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
  font-size: 28px;
  font-weight: 600;
  color: var(--color-admin-heading);
  line-height: 1.1;
}

.kpi-label {
  font-size: 12.5px;
  color: var(--color-admin-text-secondary);
}

/* ---- panels ---- */
/* Round 4: the old two-column kb-columns grid is gone — the page is a single
   column flow (KPIs → upload → shelf → retrieval tester). */

.panel {
  border: 1px solid var(--color-admin-border);
  border-radius: 16px;
  background: var(--color-admin-surface);
  padding: 20px 22px;
}

.panel-title {
  margin: 0 0 6px;
  font-size: 15px;
  font-weight: 600;
  color: var(--color-admin-heading);
}

.panel-sub {
  margin: 0 0 12px;
  font-size: 12.5px;
  color: var(--color-admin-text-secondary);
}

/* ---- dropzone ---- */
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

/* The native input stays in the DOM for a11y & E2E but never shows its Choose File chrome */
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
  margin: 10px 0 0;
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
  display: grid;
  gap: 10px;
  margin-top: 12px;
}

.field-grid {
  display: grid;
  grid-template-columns: 130px minmax(0, 1fr);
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

.paste-box summary {
  font-size: 12.5px;
  color: var(--color-admin-text-secondary);
  cursor: pointer;
}

.paste-area {
  margin-top: 8px;
  resize: vertical;
}

.upload-actions {
  display: flex;
  flex-wrap: wrap;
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

/* ---- retrieval tester (page footer, Round 4) ---- */
.search-row {
  display: flex;
  gap: 10px;
  /* Full-width panel, but the query input keeps a usable width. */
  max-width: 560px;
}

.search-button {
  flex: none;
}

.search-meta {
  margin: 12px 0 0;
  font-size: 12px;
  color: var(--color-admin-text-secondary);
}

.search-meta strong {
  color: var(--color-admin-heading);
  font-family: 'Azeret Mono', ui-monospace, monospace;
}

.hit-list {
  list-style: none;
  margin: 10px 0 0;
  padding: 0;
  display: grid;
  gap: 10px;
}

.hit-card {
  border: 1px solid var(--color-admin-border-soft);
  border-radius: 12px;
  background: var(--color-admin-surface-soft);
  padding: 10px 12px;
}

.hit-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.hit-title {
  font-size: 13px;
  font-weight: 600;
  color: var(--color-admin-heading);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.hit-snippet {
  margin: 6px 0 4px;
  font-size: 12px;
  line-height: 1.65;
  color: var(--color-admin-text-body);
}

.hit-uri {
  margin: 0;
  font-family: 'Azeret Mono', ui-monospace, monospace;
  font-size: 10.5px;
  color: var(--color-admin-text-muted);
  word-break: break-all;
}

/* ---- book shelf table ---- */
.shelf-panel {
  padding-bottom: 12px;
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

/* Round 3 column widths: title wide (clamped), type/license/status columns
   fixed-ish with nowrap so cells stop touching their neighbours. Full text
   stays available via the title attribute. */
.col-title {
  min-width: 260px;
  max-width: 460px;
}

/* Round 4: the single-line clamps above need a shrinkable CELL. In auto
   table layout a long nowrap string would otherwise become the column's
   min-content: the title column swells past the panel (1464px vs 1118px
   wrap), the licence column gets squeezed to a sliver and every row doubles
   in height again. max-width:0 is the canonical table-ellipsis recipe — the
   title column takes the leftover after the content-sized columns, floored
   by .col-title's min-width above. */
.cell-title {
  max-width: 0;
}

.col-type {
  width: 84px;
}

.col-license,
.col-parse,
.col-publish {
  white-space: nowrap;
}

.col-actions {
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
   second stacked badge at 36px (upload cards keep their chip). */
.shelf-icon :deep(.fti-badge) {
  display: none;
}

.row-copy {
  min-width: 0;
}

/* Round 4: title AND description both clamp to ONE ellipsised line so every
   shelf row shares the same height (the old 2-line title clamp let long
   English titles double their row). Full text stays on the title attribute. */
.row-title {
  display: block;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-weight: 600;
  color: var(--color-admin-heading);
}

.row-sub {
  display: block;
  margin-top: 2px;
  font-size: 11.5px;
  line-height: 1.5;
  color: var(--color-admin-text-muted);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.muted-cell {
  color: var(--color-admin-text-muted);
  font-size: 12px;
}

.badge {
  display: inline-block;
  border: 1px solid var(--color-admin-border);
  border-radius: 6px;
  background: var(--color-admin-thead-bg);
  padding: 2px 8px;
  font-family: 'Azeret Mono', ui-monospace, monospace;
  font-size: 10.5px;
  letter-spacing: 0.06em;
  color: var(--color-admin-text-body);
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

.tag--amber {
  background: var(--color-admin-amber-bg);
  color: var(--color-admin-amber-text);
}

.tag--red {
  background: var(--color-admin-danger-bg);
  color: var(--color-admin-danger);
}

.tag--blue {
  background: var(--color-admin-info-bg);
  color: var(--color-admin-info);
}

.chip-button {
  border: 1px solid var(--color-admin-border);
  border-radius: 999px;
  background: var(--color-admin-surface);
  padding: 5px 12px;
  font-size: 12px;
  font-family: inherit;
  color: var(--color-admin-btn-text);
  text-decoration: none;
  cursor: pointer;
  white-space: nowrap;
  flex-shrink: 0;
}

.chip-button:hover {
  border-color: var(--color-success);
}

.warn-line {
  margin: 0;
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

@media (max-width: 1100px) {
  .field-grid {
    grid-template-columns: 1fr;
  }
}
</style>
