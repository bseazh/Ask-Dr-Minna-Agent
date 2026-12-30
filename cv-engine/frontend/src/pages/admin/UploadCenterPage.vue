<script setup lang="ts">
// Wave 8 unified admin upload center (Spec 13 track 2): one full-width workbench
// for the four content lanes - OpenViking knowledge docs, parenting videos,
// calm audio and the printable toolbox. Every upload reports the real
// XMLHttpRequest byte progress (no fake setInterval), and the live shelf below
// reads the unified admin catalog endpoint as soon as worker-be lands it.
import { computed, nextTick, onMounted, onUnmounted, reactive, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import FileTypeIcon, { type FileTypeIconKind } from '../../components/admin/FileTypeIcon.vue'
import {
  deleteCatalogItem,
  fetchAdminCatalogItems,
  fetchCatalogDownloadUrl,
  fetchCatalogPlayUrl,
  fetchKnowledgePipeline,
  toCatalogMediaUrl,
  uploadAudio,
  uploadKnowledgeAsset,
  uploadToolbox,
  uploadVideo,
  type AdminCatalogItem,
  type AdminProgress,
  type CatalogSectionFilter,
  type KnowledgePipelineStage,
} from '../../services/adminCatalog'
import {
  fetchPreview,
  getAdminRole,
  getAdminToken,
  listVersions,
  testSearch,
  tickJobs,
  type AdminApiError,
  type KnowledgePreview,
  type KnowledgeVersionRow,
  type TestSearchResult,
} from '../../services/adminKnowledge'
import {
  CATEGORY_LABELS_ZH,
  VIDEO_CATEGORIES,
} from '../../services/adminVideos'

const { t } = useI18n()

type TabKey = 'knowledge' | 'video' | 'audio' | 'toolbox'

const TABS: { key: TabKey; section: CatalogSectionFilter }[] = [
  { key: 'knowledge', section: 'all' },
  { key: 'video', section: 'video_library' },
  { key: 'audio', section: 'audio_calm' },
  { key: 'toolbox', section: 'toolbox' },
]

const activeTab = ref<TabKey>('knowledge')

// --- live "published" badges per tab ---
const counts = reactive<Record<TabKey, number>>({
  knowledge: 0,
  video: 0,
  audio: 0,
  toolbox: 0,
})
const badgesLoading = ref(false)

// --- unified shelf (bottom table) ---
type ShelfRow = {
  kind: 'knowledge' | 'catalog'
  id: string
  section: string
  title: string
  subtitle: string
  knowledge?: KnowledgeVersionRow
  catalog?: AdminCatalogItem
}
const catalogItems = ref<AdminCatalogItem[]>([])
const knowledgeRows = ref<KnowledgeVersionRow[]>([])
const shelfDegraded = ref(false)
const shelfLoading = ref(false)
const shelfError = ref('')
const shelfFilter = ref<'all' | 'knowledge' | 'video_library' | 'audio_calm' | 'toolbox' | 'article'>('all')

const shelfRows = computed<ShelfRow[]>(() => {
  const knowledge = knowledgeRows.value.map(row => ({
    kind: 'knowledge' as const,
    id: row.version_id,
    section: 'knowledge',
    title: row.title || row.version_id,
    subtitle: `${row.asset_type} · ${row.publish_status} · v${row.version_no ?? 1}`,
    knowledge: row,
  }))
  const catalog = catalogItems.value.map(item => ({
    kind: 'catalog' as const,
    id: item.id,
    section: item.section,
    title: item.title_zh || item.title_en,
    subtitle:
      item.content_type === 'article'
        ? `${item.category_label_zh || t('admin.uploadCenter.lane_article')}${item.review_status && item.review_status !== 'approved' ? ` · ${statusLabel(item.review_status)}` : ''}`
        : `${item.category_label_zh || item.category_code} · ${formatDuration(item.duration_sec)}${item.has_printable ? ' · PDF' : ''}`,
    catalog: item,
  }))
  const merged = [...knowledge, ...catalog]
  if (shelfFilter.value === 'all') return merged
  if (shelfFilter.value === 'knowledge') return knowledge
  return catalog.filter(item => item.section === shelfFilter.value)
})

// --- knowledge tab state ---
const kbFile = ref<File | null>(null)
const kbTitle = ref('')
const kbLicense = ref('')
const kbDragging = ref(false)
const kbProgress = ref<AdminProgress | null>(null)
const kbUploading = ref(false)
const kbError = ref('')
const kbPreview = ref<KnowledgePreview | null>(null)
const kbFileInput = ref<HTMLInputElement | null>(null)

// Wave 9: the three default-on publish switches on the AV intake form. The
// whitelist switch is rendered (and honored) for ops accounts only; everyone
// else lands in the review queue instead.
const isOps = getAdminRole() === 'ops'
const kbAutoTranscribe = ref(true)
const kbAlsoCatalog = ref(true)
const kbAutoPublish = ref(true)

// --- Wave 9 four-stage build pipeline (upload -> ASR -> Markdown -> viking) ---
type PipeStatus = 'pending' | 'active' | 'done' | 'skipped' | 'failed'
const PIPE_POLL_ROUNDS = 40
const PIPE_POLL_INTERVAL_MS = 1500
const pipeline = reactive({
  running: false,
  upload: 'pending' as PipeStatus,
  transcribe: 'pending' as PipeStatus,
  structure: 'pending' as PipeStatus,
  ingest: 'pending' as PipeStatus,
  uri: '',
  chars: 0,
  markdown: '',
  note: '',
})
/** Local blob playback of the just-uploaded AV file, kept after the form resets. */
const kbDoneMedia = ref<{ kind: 'doc' | 'audio' | 'video'; url: string }>({ kind: 'doc', url: '' })
const kbMeta = ref<{ kind: string; duration: string }>({ kind: '', duration: '' })
let kbMetaUrl = ''

const kbMediaKind = computed<'doc' | 'audio' | 'video'>(() => {
  if (!kbFile.value) return 'doc'
  return kbMediaKindOf(kbFile.value)
})

const kbAlsoCatalogEnabled = computed(() => kbMediaKind.value !== 'doc')

const pipeSteps = computed(() => [
  { no: '①', key: 'upload', state: pipeline.upload, name: t('admin.uploadCenter.kb.pipeUpload') },
  { no: '②', key: 'transcribe', state: pipeline.transcribe, name: t('admin.uploadCenter.kb.pipeTranscribe') },
  { no: '③', key: 'structure', state: pipeline.structure, name: t('admin.uploadCenter.kb.pipeStructure') },
  { no: '④', key: 'ingest', state: pipeline.ingest, name: t('admin.uploadCenter.kb.pipeIngest') },
])

// --- inline OpenViking probe (after a knowledge upload) ---
const probeOpen = ref(false)
const probeQuery = ref('')
const probeSearching = ref(false)
const probeResult = ref<TestSearchResult | null>(null)
const probeError = ref('')
const probeBoxEl = ref<HTMLElement | null>(null)
const probeInputEl = ref<HTMLInputElement | null>(null)

// --- video tab state ---
const videoCategories = VIDEO_CATEGORIES.map(code => ({
  code,
  label: CATEGORY_LABELS_ZH[code] ?? code,
}))
const videoFile = ref<File | null>(null)
const videoCategory = ref<string>('emotion_behavior')
const videoTitle = ref('')
const videoDragging = ref(false)
const videoProgress = ref<AdminProgress | null>(null)
const videoUploading = ref(false)
const videoError = ref('')
const videoDone = ref<{
  id: string
  playUrl: string
  bytes: number
  s3Key: string
  storageBackend: string
  asrStatus: string
  markdownSummary: string
  recommendScenarios: string[]
  embeddingIndexed: boolean
} | null>(null)
const videoFileInput = ref<HTMLInputElement | null>(null)

// --- audio tab state ---
const audioFile = ref<File | null>(null)
const audioTitle = ref('')
const audioDragging = ref(false)
const audioProgress = ref<AdminProgress | null>(null)
const audioUploading = ref(false)
const audioError = ref('')
const audioDone = ref<{ id: string; playUrl: string; bytes: number } | null>(null)
const audioFileInput = ref<HTMLInputElement | null>(null)

// --- toolbox tab state ---
const toolPrintable = ref<File | null>(null)
const toolDemo = ref<File | null>(null)
const toolTitle = ref('')
const toolDragging = ref<'printable' | 'demo' | ''>('')
const toolProgress = ref<AdminProgress | null>(null)
const toolUploading = ref(false)
const toolError = ref('')
const toolDone = ref<{ id: string; demoUrl: string; printableUrl: string } | null>(null)
const toolPrintableInput = ref<HTMLInputElement | null>(null)
const toolDemoInput = ref<HTMLInputElement | null>(null)

// --- shared row preview (bottom shelf) ---
const previewingId = ref('')
const previewKind = ref<'video' | 'audio'>('video')
const previewUrl = ref('')
const previewPrintableUrl = ref('')
const previewError = ref('')
const downloadingId = ref('')
const confirmDeleteId = ref('')
const deletingId = ref('')

const kbCanSubmit = computed(() =>
  Boolean(kbFile.value && kbTitle.value.trim() && kbLicense.value.trim()),
)

onMounted(() => {
  if (getAdminToken()) void refreshAll()
})

onUnmounted(() => {
  releaseKbDoneMedia()
  if (kbMetaUrl) URL.revokeObjectURL(kbMetaUrl)
})

async function refreshAll(): Promise<void> {
  badgesLoading.value = true
  shelfLoading.value = true
  shelfError.value = ''
  try {
    const [shelf, versions] = await Promise.all([
      // WP3a: pull every review state so uploaders see their pending rows (and
      // the pending badge) instead of rows vanishing until a reviewer acts.
      fetchAdminCatalogItems('all', 'all').catch(() => ({ items: [], degraded: true })),
      listVersions('all').catch(() => ({ versions: [] as KnowledgeVersionRow[], count: 0, scope: 'all' })),
    ])
    catalogItems.value = shelf.items
    shelfDegraded.value = shelf.degraded
    knowledgeRows.value = versions.versions
    counts.knowledge = versions.versions.filter(row => row.publish_status === 'published').length
    // "Live" keeps its strict meaning: published AND past the review gate.
    const live = (item: AdminCatalogItem): boolean =>
      Boolean(item.is_published) && catalogReviewStatus(item) === 'approved'
    counts.video = shelf.items.filter(item => item.section === 'video_library' && live(item)).length
    counts.audio = shelf.items.filter(item => item.section === 'audio_calm' && live(item)).length
    counts.toolbox = shelf.items.filter(item => item.section === 'toolbox' && live(item)).length
  } catch (error) {
    shelfError.value = t('admin.uploadCenter.errShelf', { msg: (error as AdminApiError).message })
  } finally {
    badgesLoading.value = false
    shelfLoading.value = false
  }
}

function formatDuration(seconds: number): string {
  const total = Math.max(0, Math.round(seconds))
  return `${Math.floor(total / 60)}:${String(total % 60).padStart(2, '0')}`
}

function mb(bytes: number): string {
  return (bytes / 1024 / 1024).toFixed(1)
}

function progressLabel(progress: AdminProgress | null): string {
  if (!progress) return ''
  if (!progress.total) return `${progress.percent}%`
  return `${progress.percent}% · ${mb(progress.loaded)} / ${mb(progress.total)} MB`
}

function suffixOf(file: File): string {
  return file.name.split('.').pop()?.toLowerCase() ?? ''
}

// ================= Tab 1: knowledge (OpenViking ingest) =================

function pickKbFile(): void {
  kbFileInput.value?.click()
}

function onKbFileChange(event: Event): void {
  const files = (event.target as HTMLInputElement).files
  if (files?.length) acceptKbFile(files[0])
}

function onKbDrop(event: DragEvent): void {
  kbDragging.value = false
  event.preventDefault()
  const file = event.dataTransfer?.files?.[0]
  if (file) acceptKbFile(file)
}

function acceptKbFile(file: File): void {
  const suffix = suffixOf(file)
  const allowed = ['pdf', 'doc', 'docx', 'txt', 'md', 'mp3', 'wav', 'm4a', 'aac', 'mp4', 'mov', 'webm']
  if (!allowed.includes(suffix)) {
    kbError.value = t('admin.uploadCenter.kb.errFormat')
    return
  }
  kbError.value = ''
  kbPreview.value = null
  kbFile.value = file
  if (!kbTitle.value.trim()) kbTitle.value = file.name.replace(/\.[^.]+$/, '')
  probeKbMedia(file)
}

function clearKbFile(): void {
  kbFile.value = null
  kbMeta.value = { kind: '', duration: '' }
  if (kbMetaUrl) {
    URL.revokeObjectURL(kbMetaUrl)
    kbMetaUrl = ''
  }
  if (kbFileInput.value) kbFileInput.value.value = ''
}

function kbMediaKindOf(file: File): 'doc' | 'audio' | 'video' {
  const suffix = suffixOf(file)
  if (['mp3', 'wav', 'm4a', 'aac'].includes(suffix)) return 'audio'
  if (['mp4', 'mov', 'webm'].includes(suffix)) return 'video'
  return 'doc'
}

/**
 * Auto-detect the media kind and duration straight from the local file
 * (blob URL + loadedmetadata) so the workbench shows type/duration/size
 * before anything is sent.
 */
function probeKbMedia(file: File): void {
  if (kbMetaUrl) {
    URL.revokeObjectURL(kbMetaUrl)
    kbMetaUrl = ''
  }
  kbMeta.value = { kind: '', duration: '' }
  const kind = kbMediaKindOf(file)
  kbMeta.value.kind = t(`admin.uploadCenter.kb.metaKind_${kind}`)
  if (kind === 'doc') return
  const el = document.createElement(kind === 'audio' ? 'audio' : 'video')
  kbMetaUrl = URL.createObjectURL(file)
  el.preload = 'metadata'
  el.onloadedmetadata = () => {
    if (Number.isFinite(el.duration) && el.duration > 0) {
      kbMeta.value.duration = formatDuration(el.duration)
    }
  }
  el.src = kbMetaUrl
}

function guessKbAssetType(file: File): string {
  const suffix = suffixOf(file)
  if (['mp3', 'wav', 'm4a', 'aac'].includes(suffix)) return 'audio'
  if (['mp4', 'mov', 'webm'].includes(suffix)) return 'video'
  if (suffix === 'pdf') return 'pdf'
  if (['doc', 'docx'].includes(suffix)) return 'docx'
  return 'text'
}

async function onKbUpload(): Promise<void> {
  if (!kbCanSubmit.value || kbUploading.value) return
  const file = kbFile.value as File
  const mediaKind = kbMediaKindOf(file)
  kbUploading.value = true
  kbError.value = ''
  kbPreview.value = null
  probeOpen.value = false
  probeResult.value = null
  releaseKbDoneMedia()
  resetPipeline()
  pipeline.upload = 'active'
  kbProgress.value = { loaded: 0, total: file.size, percent: 0 }
  try {
    const result = await uploadKnowledgeAsset({
      file,
      title: kbTitle.value.trim(),
      assetType: guessKbAssetType(file),
      licenseSource: kbLicense.value.trim(),
      autoPublish: isOps && kbAutoPublish.value,
      alsoPublishCatalog: mediaKind !== 'doc' && kbAlsoCatalog.value,
      catalogSection: mediaKind === 'audio' ? 'audio_calm' : mediaKind === 'video' ? 'video_library' : '',
      onProgress: progress => {
        kbProgress.value = progress
      },
    })
    kbProgress.value = { loaded: 1, total: 1, percent: 100 }
    pipeline.upload = 'done'
    pipeline.transcribe = mediaKind === 'doc' ? 'skipped' : 'active'
    if (mediaKind !== 'doc') kbDoneMedia.value = { kind: mediaKind, url: URL.createObjectURL(file) }
    // The upload response carries ids only; the preview holds the OpenViking
    // URI and the extracted text shown right after the progress bar hits 100%.
    kbPreview.value = await fetchPreview(result.version_id)
    seedPipelineFromPreview(kbPreview.value)
    void pollPipeline(result.version_id)
    clearKbFile()
    kbTitle.value = ''
    kbLicense.value = ''
    void refreshAll()
  } catch (error) {
    const apiError = error as AdminApiError
    if (pipeline.upload === 'active') pipeline.upload = 'failed'
    kbError.value =
      apiError.code === 'LICENSE_REQUIRED'
        ? t('admin.uploadCenter.kb.errLicense')
        : t('admin.uploadCenter.kb.errUpload', { msg: apiError.message })
  } finally {
    kbUploading.value = false
  }
}

function releaseKbDoneMedia(): void {
  if (kbDoneMedia.value.url) {
    URL.revokeObjectURL(kbDoneMedia.value.url)
    kbDoneMedia.value = { kind: 'doc', url: '' }
  }
}

function resetPipeline(): void {
  pipeline.running = false
  pipeline.upload = 'pending'
  pipeline.transcribe = 'pending'
  pipeline.structure = 'pending'
  pipeline.ingest = 'pending'
  pipeline.uri = ''
  pipeline.chars = 0
  pipeline.markdown = ''
  pipeline.note = ''
}

/** First synchronous read right after upload so the ladder starts moving. */
function seedPipelineFromPreview(preview: KnowledgePreview): void {
  const text = preview.extracted_preview ?? ''
  pipeline.uri = preview.ov_resource_uri || pipeline.uri
  pipeline.chars = text.length
  pipeline.markdown = text
  pipeline.structure = text ? 'done' : 'pending'
}

/**
 * Derive the stage ladder from the classic preview payload when worker-be's
 * `/pipeline` endpoint has not landed yet: extracted text means ASR + AI
 * structuring finished, a viking:// URI means vector ingestion finished.
 */
async function pipelineFromPreview(versionId: string, mediaHasTrack: boolean): Promise<'done' | 'failed' | 'pending'> {
  const preview = await fetchPreview(versionId)
  kbPreview.value = preview
  const text = preview.extracted_preview ?? ''
  pipeline.uri = preview.ov_resource_uri || pipeline.uri
  pipeline.chars = text.length
  pipeline.markdown = text
  pipeline.transcribe = mediaHasTrack ? (text ? 'done' : 'active') : 'skipped'
  pipeline.structure = text ? 'done' : 'pending'
  pipeline.ingest = preview.ov_resource_uri?.startsWith('viking://') ? 'done' : 'pending'
  if (preview.parse_status === 'failed') {
    pipeline.transcribe = mediaHasTrack ? 'failed' : 'skipped'
    pipeline.structure = 'failed'
    return 'failed'
  }
  return pipeline.ingest === 'done' ? 'done' : 'pending'
}

function applyPipelineStage(stage: KnowledgePipelineStage): void {
  pipeline.upload = 'done'
  const mediaHasTrack = kbDoneMedia.value.kind !== 'doc'
  pipeline.transcribe = !mediaHasTrack ? 'skipped' : stage === 'uploaded' ? 'active' : 'done'
  pipeline.structure =
    stage === 'uploaded' || stage === 'transcribing' ? 'pending' : stage === 'structuring' ? 'active' : 'done'
  pipeline.ingest = stage === 'ingested_ov' || stage === 'published' ? 'done' : 'pending'
  if (stage === 'failed') {
    if (pipeline.transcribe === 'active') pipeline.transcribe = 'failed'
    else if (pipeline.structure === 'active') pipeline.structure = 'failed'
    else pipeline.ingest = 'failed'
  }
}

/**
 * Poll the Wave 9 build pipeline until ingestion lands (or the round budget
 * runs out). Primary source is worker-be's GET .../pipeline; when it 404s the
 * loop nudges the inline worker and falls back to preview-derived stages, so
 * the visualization keeps moving on the current branch either way.
 */
async function pollPipeline(versionId: string): Promise<void> {
  const mediaHasTrack = kbDoneMedia.value.kind !== 'doc'
  pipeline.running = true
  for (let round = 0; round < PIPE_POLL_ROUNDS; round++) {
    if (round > 0) await new Promise(resolve => setTimeout(resolve, PIPE_POLL_INTERVAL_MS))
    try {
      const state = await fetchKnowledgePipeline(versionId)
      if (state) {
        applyPipelineStage(state.stage)
        if (state.ov_resource_uri) pipeline.uri = state.ov_resource_uri
        if (state.preview_markdown) pipeline.markdown = state.preview_markdown
        pipeline.chars = state.transcript_chars || pipeline.chars
        if (state.stage === 'failed') {
          pipeline.note = t('admin.uploadCenter.kb.pipeFailed')
          break
        }
        if (state.stage === 'ingested_ov' || state.stage === 'published') {
          pipeline.note = t('admin.uploadCenter.kb.pipeDone')
          break
        }
        continue
      }
      // Endpoint missing: drive the inline worker, then read the preview.
      await tickJobs().catch(() => undefined)
      const outcome = await pipelineFromPreview(versionId, mediaHasTrack)
      if (outcome !== 'pending') {
        pipeline.note =
          outcome === 'done'
            ? t('admin.uploadCenter.kb.pipeDone')
            : t('admin.uploadCenter.kb.pipeFailed')
        break
      }
    } catch {
      // Preview may 404 while the parse queue spins up; keep polling.
    }
  }
  pipeline.running = false
}

function openProbe(): void {
  probeOpen.value = true
  if (!probeQuery.value.trim()) {
    probeQuery.value = kbPreview.value?.title ? t('admin.uploadCenter.kb.probePreset', { title: kbPreview.value.title }) : ''
  }
}

async function runProbe(): Promise<void> {
  const query = probeQuery.value.trim()
  if (!query || probeSearching.value) return
  probeSearching.value = true
  probeError.value = ''
  probeResult.value = null
  try {
    probeResult.value = await testSearch(query, 5)
  } catch (error) {
    probeError.value = t('admin.uploadCenter.kb.errProbe', { msg: (error as AdminApiError).message })
  } finally {
    probeSearching.value = false
  }
}

function ovMode(preview: KnowledgePreview): 'viking' | 'local' | 'pending' {
  if (preview.ov_resource_uri?.startsWith('viking://')) return 'viking'
  if (preview.ov_resource_uri?.startsWith('local://')) return 'local'
  return 'pending'
}

// Spec 16 M-B2: the 18 seeded parenting books live under the
// viking://resources/parenting-books/ prefix and are whitelisted by
// construction. The backend test-search now marks them in_whitelist; this
// prefix check is a belt-and-braces guard so the badge never flips red for
// them even against an older backend.
function isWhitelisted(uri: string, inWhitelist: boolean | undefined): boolean {
  return Boolean(inWhitelist) || uri.startsWith('viking://resources/parenting-books/')
}

// ================= Tab 2: videos =================

function pickVideoFile(): void {
  videoFileInput.value?.click()
}

function onVideoFileChange(event: Event): void {
  const files = (event.target as HTMLInputElement).files
  if (files?.length) acceptVideoFile(files[0])
}

function onVideoDrop(event: DragEvent): void {
  videoDragging.value = false
  event.preventDefault()
  const file = event.dataTransfer?.files?.[0]
  if (file) acceptVideoFile(file)
}

function acceptVideoFile(file: File): void {
  if (!['mp4', 'mov', 'webm', 'm4v'].includes(suffixOf(file))) {
    videoError.value = t('admin.videos.errFormat')
    return
  }
  videoError.value = ''
  videoDone.value = null
  videoFile.value = file
  if (!videoTitle.value.trim()) videoTitle.value = file.name.replace(/\.[^.]+$/, '')
}

function clearVideoFile(): void {
  videoFile.value = null
  if (videoFileInput.value) videoFileInput.value.value = ''
}

async function onVideoUpload(): Promise<void> {
  if (!videoFile.value || videoUploading.value) return
  videoUploading.value = true
  videoError.value = ''
  videoDone.value = null
  videoProgress.value = { loaded: 0, total: videoFile.value.size, percent: 0 }
  try {
    const result = await uploadVideo({
      file: videoFile.value,
      categoryCode: videoCategory.value,
      titleZh: videoTitle.value.trim() || t('admin.videos.defaultTitle'),
      onProgress: progress => {
        videoProgress.value = progress
      },
    })
    videoProgress.value = { loaded: 1, total: 1, percent: 100 }
    videoDone.value = {
      id: result.item.id,
      playUrl: toCatalogMediaUrl(result.play_url),
      bytes: result.bytes,
      s3Key: result.s3_key ?? '',
      storageBackend: result.storage_backend ?? (result.s3_key ? 's3' : 'local'),
      asrStatus: result.asr_status ?? '',
      markdownSummary: result.markdown_summary ?? '',
      recommendScenarios: Array.isArray(result.recommend_scenarios) ? result.recommend_scenarios : [],
      embeddingIndexed: Boolean(result.embedding_indexed),
    }
    clearVideoFile()
    videoTitle.value = ''
    void refreshAll()
  } catch (error) {
    const apiError = error as AdminApiError
    if (apiError.code === 'UNSUPPORTED_VIDEO_FORMAT') videoError.value = t('admin.videos.errFormat')
    else if (apiError.code === 'VIDEO_TOO_LARGE') videoError.value = t('admin.videos.errTooLarge')
    else videoError.value = t('admin.videos.errUpload', { msg: apiError.message })
  } finally {
    videoUploading.value = false
  }
}

// ================= Tab 3: calm audio =================

function pickAudioFile(): void {
  audioFileInput.value?.click()
}

function onAudioFileChange(event: Event): void {
  const files = (event.target as HTMLInputElement).files
  if (files?.length) acceptAudioFile(files[0])
}

function onAudioDrop(event: DragEvent): void {
  audioDragging.value = false
  event.preventDefault()
  const file = event.dataTransfer?.files?.[0]
  if (file) acceptAudioFile(file)
}

function acceptAudioFile(file: File): void {
  if (!['mp3', 'wav', 'm4a', 'aac', 'ogg'].includes(suffixOf(file))) {
    audioError.value = t('admin.uploadCenter.audio.errFormat')
    return
  }
  audioError.value = ''
  audioDone.value = null
  audioFile.value = file
  if (!audioTitle.value.trim()) audioTitle.value = file.name.replace(/\.[^.]+$/, '')
}

function clearAudioFile(): void {
  audioFile.value = null
  if (audioFileInput.value) audioFileInput.value.value = ''
}

async function onAudioUpload(): Promise<void> {
  if (!audioFile.value || audioUploading.value) return
  audioUploading.value = true
  audioError.value = ''
  audioDone.value = null
  audioProgress.value = { loaded: 0, total: audioFile.value.size, percent: 0 }
  try {
    const result = await uploadAudio({
      file: audioFile.value,
      titleZh: audioTitle.value.trim() || t('admin.uploadCenter.audio.defaultTitle'),
      onProgress: progress => {
        audioProgress.value = progress
      },
    })
    audioProgress.value = { loaded: 1, total: 1, percent: 100 }
    audioDone.value = {
      id: result.item.id,
      playUrl: toCatalogMediaUrl(result.play_url),
      bytes: result.bytes,
    }
    clearAudioFile()
    audioTitle.value = ''
    void refreshAll()
  } catch (error) {
    audioError.value = t('admin.uploadCenter.audio.errUpload', { msg: (error as AdminApiError).message })
  } finally {
    audioUploading.value = false
  }
}

// ================= Tab 4: toolbox (printable PDF + demo video) =================

function pickToolPrintable(): void {
  toolPrintableInput.value?.click()
}

function pickToolDemo(): void {
  toolDemoInput.value?.click()
}

function onToolPrintableChange(event: Event): void {
  const files = (event.target as HTMLInputElement).files
  if (files?.length) acceptToolPrintable(files[0])
}

function onToolDemoChange(event: Event): void {
  const files = (event.target as HTMLInputElement).files
  if (files?.length) acceptToolDemo(files[0])
}

function onToolPrintableDrop(event: DragEvent): void {
  toolDragging.value = ''
  event.preventDefault()
  const file = event.dataTransfer?.files?.[0]
  if (file) acceptToolPrintable(file)
}

function onToolDemoDrop(event: DragEvent): void {
  toolDragging.value = ''
  event.preventDefault()
  const file = event.dataTransfer?.files?.[0]
  if (file) acceptToolDemo(file)
}

function acceptToolPrintable(file: File): void {
  if (!['pdf', 'png', 'jpg', 'jpeg'].includes(suffixOf(file))) {
    toolError.value = t('admin.uploadCenter.toolbox.errPrintableFormat')
    return
  }
  toolError.value = ''
  toolDone.value = null
  toolPrintable.value = file
}

function acceptToolDemo(file: File): void {
  if (!['mp4', 'mov', 'webm'].includes(suffixOf(file))) {
    toolError.value = t('admin.uploadCenter.toolbox.errDemoFormat')
    return
  }
  toolError.value = ''
  toolDone.value = null
  toolDemo.value = file
}

function clearToolPrintable(): void {
  toolPrintable.value = null
  if (toolPrintableInput.value) toolPrintableInput.value.value = ''
}

function clearToolDemo(): void {
  toolDemo.value = null
  if (toolDemoInput.value) toolDemoInput.value.value = ''
}

async function onToolUpload(): Promise<void> {
  if (!toolPrintable.value || toolUploading.value) return
  toolUploading.value = true
  toolError.value = ''
  toolDone.value = null
  const total = (toolPrintable.value?.size ?? 0) + (toolDemo.value?.size ?? 0)
  toolProgress.value = { loaded: 0, total, percent: 0 }
  try {
    const result = await uploadToolbox({
      printableFile: toolPrintable.value as File,
      demoFile: toolDemo.value,
      titleZh: toolTitle.value.trim() || t('admin.uploadCenter.toolbox.defaultTitle'),
      onProgress: progress => {
        toolProgress.value = progress
      },
    })
    toolProgress.value = { loaded: 1, total: 1, percent: 100 }
    toolDone.value = {
      id: result.item.id,
      demoUrl: toCatalogMediaUrl(result.demo_play_url),
      printableUrl: toCatalogMediaUrl(result.printable_url),
    }
    clearToolPrintable()
    clearToolDemo()
    toolTitle.value = ''
    void refreshAll()
  } catch (error) {
    toolError.value = t('admin.uploadCenter.toolbox.errUpload', { msg: (error as AdminApiError).message })
  } finally {
    toolUploading.value = false
  }
}

// ================= Bottom shelf actions =================

async function previewRow(row: ShelfRow): Promise<void> {
  if (!row.catalog || previewingId.value === row.id) return
  previewingId.value = row.id
  previewUrl.value = ''
  previewPrintableUrl.value = ''
  previewError.value = ''
  previewKind.value = row.catalog.section === 'audio_calm' ? 'audio' : 'video'
  try {
    const link = await fetchCatalogPlayUrl(row.id)
    previewUrl.value = toCatalogMediaUrl(link.play_url)
    previewPrintableUrl.value = toCatalogMediaUrl(link.printable_url)
    if (!previewUrl.value && !previewPrintableUrl.value) {
      previewError.value = t('parent.library.notReady')
    }
  } catch {
    previewError.value = t('parent.library.linkFailed')
  }
}

async function probeRow(row: ShelfRow): Promise<void> {
  if (row.kind !== 'knowledge') return
  activeTab.value = 'knowledge'
  probeOpen.value = true
  probeResult.value = null
  probeError.value = ''
  probeQuery.value = t('admin.uploadCenter.kb.probePreset', { title: row.title })
  await runProbe()
  // Wave 11: the shelf sits far above/below the probe panel — bring the
  // result into view and put the caret back in the query box.
  await nextTick()
  probeBoxEl.value?.scrollIntoView({ behavior: 'smooth', block: 'center' })
  probeInputEl.value?.focus({ preventScroll: true })
}

async function downloadRow(row: ShelfRow): Promise<void> {
  if (!row.catalog || downloadingId.value === row.id) return
  downloadingId.value = row.id
  shelfError.value = ''
  try {
    const res = await fetchCatalogDownloadUrl(row.id)
    const href = toCatalogMediaUrl(res.download_url)
    if (href) {
      const link = document.createElement('a')
      link.href = href
      link.download = res.filename || `${row.id}.mp4`
      link.target = '_blank'
      link.rel = 'noopener'
      document.body.appendChild(link)
      link.click()
      link.remove()
    }
  } catch (error) {
    shelfError.value = t('admin.uploadCenter.errDownload', { msg: (error as AdminApiError).message })
  } finally {
    downloadingId.value = ''
  }
}

function requestDeleteRow(row: ShelfRow): void {
  confirmDeleteId.value = row.id
}

function cancelDeleteRow(): void {
  confirmDeleteId.value = ''
}

async function confirmDeleteRow(row: ShelfRow): Promise<void> {
  if (!row.catalog || deletingId.value === row.id) return
  deletingId.value = row.id
  shelfError.value = ''
  try {
    await deleteCatalogItem(row.id)
    confirmDeleteId.value = ''
    if (previewingId.value === row.id) {
      previewingId.value = ''
      previewUrl.value = ''
      previewPrintableUrl.value = ''
    }
    await refreshAll()
  } catch (error) {
    shelfError.value = t('admin.uploadCenter.errDelete', { msg: (error as AdminApiError).message })
  } finally {
    deletingId.value = ''
  }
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

// Wave 11: every lane shows the same two-tone file glyph as the intake forms.
function tabIconKind(key: TabKey): FileTypeIconKind {
  if (key === 'knowledge') return 'doc'
  if (key === 'toolbox') return 'tool'
  return key
}

function shelfIconKind(row: ShelfRow): FileTypeIconKind {
  if (row.kind === 'catalog') {
    if (row.section === 'video_library') return 'video'
    if (row.section === 'audio_calm') return 'audio'
    if (row.section === 'toolbox') return 'tool'
    return 'doc'
  }
  const asset = (row.knowledge?.asset_type ?? '').toLowerCase()
  if (asset.includes('mp4') || asset.includes('video')) return 'video'
  if (asset.includes('mp3') || asset.includes('wav') || asset.includes('audio')) return 'audio'
  if (asset.includes('pdf')) return 'pdf'
  if (asset) return 'doc'
  return 'tool'
}

function sectionTone(section: string): string {
  if (section === 'video_library') return 'blue'
  if (section === 'audio_calm') return 'amber'
  if (section === 'toolbox') return 'violet'
  return 'green'
}

// WP3a: the shelf badge follows the real review gate — pending rows read
// "待审核", rejected ones "未通过", only approved rows still read "已发布".
// Rows seeded before the gate have no review_status and keep the old badge.
function catalogReviewStatus(item: AdminCatalogItem): string {
  return item.review_status ?? 'approved'
}

function catalogReviewLabel(item: AdminCatalogItem): string {
  return statusLabel(catalogReviewStatus(item))
}

function catalogReviewTone(item: AdminCatalogItem): string {
  return publishTone(catalogReviewStatus(item))
}
</script>

<template>
  <div class="upload-center">
    <p v-if="shelfError" class="warn-line">{{ shelfError }}</p>

    <!-- Top category switch cards with live published badges -->
    <section class="tab-row" role="tablist" :aria-label="t('admin.uploadCenter.tabAria')">
      <button
        v-for="tab in TABS"
        :key="tab.key"
        type="button"
        role="tab"
        class="tab-card"
        :class="[`tab-card--${tab.key}`, { 'tab-card--active': activeTab === tab.key }]"
        :aria-selected="activeTab === tab.key"
        @click="activeTab = tab.key"
      >
        <FileTypeIcon :kind="tabIconKind(tab.key)" class="tab-icon" />
        <span class="tab-copy">
          <span class="tab-head">
            <span class="tab-name">{{ t(`admin.uploadCenter.tab_${tab.key}`) }}</span>
            <span class="tab-badge">
              {{ badgesLoading ? '…' : t('admin.uploadCenter.tabLiveCount', { n: counts[tab.key] }) }}
            </span>
          </span>
          <span class="tab-sub">{{ t(`admin.uploadCenter.tab_${tab.key}_sub`) }}</span>
        </span>
      </button>
    </section>

    <!-- Tab 1: knowledge documents (OpenViking ingest) -->
    <section v-show="activeTab === 'knowledge'" class="panel" data-testid="kb-panel">
      <h2 class="panel-title">{{ t('admin.uploadCenter.kb.title') }}</h2>
      <p class="panel-sub">{{ t('admin.uploadCenter.kb.sub') }}</p>

      <div class="work-columns">
        <div>
          <div
            class="dropzone"
            :class="{ 'dropzone--over': kbDragging }"
            role="button"
            tabindex="0"
            :aria-label="t('admin.uploadCenter.kb.dropzoneAria')"
            @click="pickKbFile"
            @keydown.enter="pickKbFile"
            @dragover="event => { kbDragging = true; event.preventDefault() }"
            @dragleave="kbDragging = false"
            @drop="onKbDrop"
          >
            <FileTypeIcon kind="doc" class="dropzone-file-icon" />
            <p class="dropzone-hint">{{ t('admin.uploadCenter.kb.dropzoneHint') }}</p>
            <p class="dropzone-sub">{{ t('admin.uploadCenter.kb.dropzoneFormats') }}</p>
            <input ref="kbFileInput" type="file" class="visually-hidden-input" tabindex="-1" @change="onKbFileChange" />
          </div>

          <p v-if="kbFile" class="picked-file">
            <FileTypeIcon :filename="kbFile.name" />
            <span class="picked-name">{{ kbFile.name }}</span>
            <span v-if="kbMeta.kind" class="picked-meta">{{ kbMeta.kind }}</span>
            <span v-if="kbMeta.duration" class="picked-meta">{{ t('admin.uploadCenter.kb.metaDuration', { d: kbMeta.duration }) }}</span>
            <span class="picked-size">{{ mb(kbFile.size) }} MB</span>
            <button type="button" class="chip-button" @click.stop="clearKbFile">{{ t('admin.knowledge.removeFile') }}</button>
          </p>

          <div class="upload-fields">
            <label class="field">
              <span class="field-label">{{ t('u.titleLabel') }}</span>
              <input v-model="kbTitle" type="text" class="field-input" />
            </label>
            <label class="field">
              <span class="field-label">{{ t('admin.upload.licenseSource') }}</span>
              <input
                v-model="kbLicense"
                type="text"
                :placeholder="t('admin.upload.licensePlaceholder')"
                class="field-input"
              />
            </label>

            <!-- Wave 9: three default-on switches for AV intake; whitelist is ops-only. -->
            <div class="switch-row" data-testid="kb-switches">
              <label class="switch-item">
                <input v-model="kbAutoTranscribe" type="checkbox" />
                <span class="switch-text">
                  <span class="switch-name">{{ t('admin.uploadCenter.kb.swTranscribe') }}</span>
                  <span class="switch-sub">{{ t('admin.uploadCenter.kb.swTranscribeSub') }}</span>
                </span>
              </label>
              <label class="switch-item" :class="{ 'switch-item--off': !kbAlsoCatalogEnabled }">
                <input v-model="kbAlsoCatalog" type="checkbox" :disabled="!kbAlsoCatalogEnabled" />
                <span class="switch-text">
                  <span class="switch-name">{{ t('admin.uploadCenter.kb.swCatalog') }}</span>
                  <span class="switch-sub">{{ t('admin.uploadCenter.kb.swCatalogSub') }}</span>
                </span>
              </label>
              <label v-if="isOps" class="switch-item">
                <input v-model="kbAutoPublish" type="checkbox" data-testid="kb-auto-publish" />
                <span class="switch-text">
                  <span class="switch-name">{{ t('admin.uploadCenter.kb.swAutoPublish') }}</span>
                  <span class="switch-sub">{{ t('admin.uploadCenter.kb.swAutoPublishSub') }}</span>
                </span>
              </label>
              <p v-else class="muted-line switch-queue-note">{{ t('admin.uploadCenter.kb.swQueueNote') }}</p>
            </div>
          </div>

          <div class="action-row kb-action">
            <button type="button" class="primary-button" :disabled="!kbCanSubmit || kbUploading" @click="onKbUpload">
              {{ kbUploading ? t('admin.upload.uploading') : t('admin.upload.uploadAndParse') }}
            </button>
            <span v-if="!kbLicense.trim()" class="muted-line">{{ t('admin.uploadCenter.kb.licenseHint') }}</span>
          </div>
        </div>

        <div class="result-column">
          <!-- Wave 9: the four-stage build ladder, always visible on the workbench. -->
          <div class="pipe-card" data-testid="kb-pipeline">
            <p class="pipe-title">{{ t('admin.uploadCenter.kb.pipeTitle') }}</p>
            <ol class="pipe-steps">
              <li
                v-for="step in pipeSteps"
                :key="step.no"
                class="pipe-step"
                :class="[`pipe-stage--${step.key}`, `pipe-step--${step.state}`]"
              >
                <span class="pipe-index">{{ step.no }}</span>
                <span class="pipe-copy">
                  <span class="pipe-name">{{ step.name }}</span>
                  <span v-if="step.state === 'active'" class="pipe-state">{{ t('admin.uploadCenter.kb.pipeRunning') }}</span>
                  <span v-else-if="step.state === 'done'" class="pipe-state">{{ t('admin.uploadCenter.kb.pipeOk') }}</span>
                  <span v-else-if="step.state === 'skipped'" class="pipe-state">{{ t('admin.uploadCenter.kb.pipeSkipNote') }}</span>
                  <span v-else-if="step.state === 'failed'" class="pipe-state">{{ t('admin.uploadCenter.kb.pipeFailNote') }}</span>
                </span>
              </li>
            </ol>
            <div v-if="pipeline.uri" class="pipe-uri-line">
              <span class="tag" :class="pipeline.uri.startsWith('viking://') ? 'tag--green' : 'tag--amber'">
                {{ pipeline.uri.startsWith('viking://') ? t('admin.uploadCenter.kb.ov_viking') : t('admin.uploadCenter.kb.ov_local') }}
              </span>
              <span class="pipe-uri cv-mono">{{ pipeline.uri }}</span>
            </div>
            <p v-if="pipeline.note" class="ok-line">{{ pipeline.note }}</p>
          </div>

          <!-- Stays visible at 100% after completion so the admin sees the final state. -->
          <div v-if="kbUploading || kbProgress?.percent === 100" class="progress-block">
            <div class="progress-track" aria-hidden="true">
              <div class="progress-fill" :style="{ width: `${kbProgress?.percent ?? 0}%` }"></div>
            </div>
            <p class="progress-label cv-mono">{{ progressLabel(kbProgress) }}</p>
          </div>

          <p v-if="kbError" class="warn-line">{{ kbError }}</p>

          <template v-if="kbPreview">
            <div class="ov-line">
              <span class="tag" :class="`tag--${ovMode(kbPreview) === 'viking' ? 'green' : ovMode(kbPreview) === 'local' ? 'amber' : 'grey'}`">
                {{ t(`admin.uploadCenter.kb.ov_${ovMode(kbPreview)}`) }}
              </span>
              <span class="ov-uri cv-mono">{{ kbPreview.ov_resource_uri || '—' }}</span>
            </div>
            <p class="ok-line">
              {{ t('admin.uploadCenter.kb.doneLine', { id: kbPreview.version_id, parse: kbPreview.parse_status, publish: kbPreview.publish_status }) }}
            </p>

            <div class="extract-box">
              <p class="extract-title">{{ t('admin.uploadCenter.kb.extractTitle') }}</p>
              <p class="extract-body">{{ kbPreview.extracted_preview || t('admin.uploadCenter.kb.extractEmpty') }}</p>
            </div>

            <details class="transcript-box" :open="Boolean(pipeline.chars)">
              <summary>
                {{ t('admin.uploadCenter.kb.transcriptTitle') }}
                <span v-if="pipeline.chars" class="transcript-chars">{{ t('admin.uploadCenter.kb.transcriptChars', { n: pipeline.chars }) }}</span>
              </summary>
              <pre class="transcript-body">{{ pipeline.markdown || kbPreview.extracted_preview || t('admin.uploadCenter.kb.transcriptEmpty') }}</pre>
            </details>

            <div v-if="kbDoneMedia.url" class="kb-media-preview">
              <p class="extract-title">{{ t('admin.uploadCenter.kb.mediaPreviewTitle') }}</p>
              <video
                v-if="kbDoneMedia.kind === 'video'"
                class="preview-player"
                :src="kbDoneMedia.url"
                controls
                muted
                playsinline
                preload="metadata"
              ></video>
              <audio v-else class="preview-audio" :src="kbDoneMedia.url" controls preload="metadata"></audio>
            </div>

            <div class="action-row">
              <button type="button" class="primary-button" @click="openProbe">
                {{ t('admin.uploadCenter.kb.probeAction') }}
              </button>
              <router-link class="ghost-button" to="/admin/review">
                {{ t('admin.uploadCenter.kb.gotoReview') }}
              </router-link>
            </div>
          </template>

          <!-- Wave 11: the probe panel lives outside the upload-result block so
               shelf "试检索" works on a fresh session too (before, the box was
               gated on kbPreview and the click silently did nothing). -->
          <div v-if="probeOpen" ref="probeBoxEl" class="probe-box">
            <p class="probe-title">{{ t('admin.uploadCenter.kb.probeTitle') }}</p>
            <div class="search-row">
              <input
                ref="probeInputEl"
                v-model="probeQuery"
                type="text"
                class="field-input"
                :placeholder="t('admin.knowledge.searchPlaceholder')"
                :data-testid="'upload-center-probe-input'"
                @keydown.enter="runProbe"
              />
              <button
                type="button"
                class="primary-button search-button"
                :disabled="probeSearching || !probeQuery.trim()"
                :data-testid="'upload-center-probe-run'"
                @click="runProbe"
              >
                {{ probeSearching ? t('admin.knowledge.searching') : t('admin.knowledge.searchAction') }}
              </button>
            </div>
            <p v-if="probeError" class="warn-line">{{ probeError }}</p>
            <template v-if="probeResult">
              <p class="search-meta">
                {{ t('admin.knowledge.searchBackend') }} <strong>{{ probeResult.backend }}</strong>
                · {{ t('admin.knowledge.searchLatency', { ms: probeResult.latency_ms }) }}
                · {{ t('admin.knowledge.searchHits', { n: probeResult.count }) }}
              </p>
              <p v-if="probeResult.hits.length === 0" class="muted-line">{{ t('admin.knowledge.searchEmpty') }}</p>
              <ul v-else class="hit-list">
                <li v-for="(hit, index) in probeResult.hits" :key="`${hit.uri}-${index}`" class="hit-card">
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
          </div>
        </div>
      </div>
    </section>

    <!-- Tab 2: parenting videos -->
    <section v-show="activeTab === 'video'" class="panel" data-testid="video-panel">
      <h2 class="panel-title">{{ t('admin.uploadCenter.video.title') }}</h2>
      <p class="panel-sub">{{ t('admin.uploadCenter.video.sub') }}</p>

      <div class="work-columns">
        <div>
          <div
            class="dropzone"
            :class="{ 'dropzone--over': videoDragging }"
            role="button"
            tabindex="0"
            :aria-label="t('admin.videos.dropzoneAria')"
            @click="pickVideoFile"
            @keydown.enter="pickVideoFile"
            @dragover="event => { videoDragging = true; event.preventDefault() }"
            @dragleave="videoDragging = false"
            @drop="onVideoDrop"
          >
            <FileTypeIcon kind="video" class="dropzone-file-icon" />
            <p class="dropzone-hint">{{ t('admin.uploadCenter.video.dropzoneHint') }}</p>
            <p class="dropzone-sub">{{ t('admin.videos.dropzoneFormats') }}</p>
            <input ref="videoFileInput" type="file" accept=".mp4,.mov,.webm,.m4v,video/mp4" class="visually-hidden-input" tabindex="-1" @change="onVideoFileChange" />
          </div>

          <p v-if="videoFile" class="picked-file">
            <FileTypeIcon :filename="videoFile.name" />
            <span class="picked-name">{{ videoFile.name }}</span>
            <span class="picked-size">{{ mb(videoFile.size) }} MB</span>
            <button type="button" class="chip-button" @click.stop="clearVideoFile">{{ t('admin.knowledge.removeFile') }}</button>
          </p>

          <div class="upload-fields">
            <div class="field-grid">
              <label class="field">
                <span class="field-label">{{ t('admin.videos.categoryLabel') }}</span>
                <select v-model="videoCategory" class="field-input">
                  <option v-for="opt in videoCategories" :key="opt.code" :value="opt.code">{{ opt.label }}</option>
                </select>
              </label>
              <label class="field">
                <span class="field-label">{{ t('u.titleLabel') }}</span>
                <input v-model="videoTitle" type="text" class="field-input" />
              </label>
            </div>
          </div>
        </div>

        <div class="result-column">
          <div v-if="videoUploading || videoProgress?.percent === 100" class="progress-block">
            <div class="progress-track" aria-hidden="true">
              <div class="progress-fill" :style="{ width: `${videoProgress?.percent ?? 0}%` }"></div>
            </div>
            <p class="progress-label cv-mono">{{ progressLabel(videoProgress) }}</p>
          </div>

          <p v-if="videoError" class="warn-line">{{ videoError }}</p>

          <div class="action-row">
            <button type="button" class="primary-button" :disabled="!videoFile || videoUploading" @click="onVideoUpload">
              {{ videoUploading ? t('admin.videos.uploading') : t('admin.videos.uploadAction') }}
            </button>
            <router-link v-if="videoDone" class="ghost-button" to="/parent/library">
              {{ t('admin.uploadCenter.video.verifyParent') }}
            </router-link>
          </div>

          <template v-if="videoDone">
            <p class="ok-line">{{ t('admin.uploadCenter.video.doneLine', { mb: mb(videoDone.bytes) }) }}</p>
            <div class="ingest-card" data-testid="video-ingest-card">
              <p class="ingest-card-title">{{ t('admin.uploadCenter.video.ingestTitle') }}</p>
              <dl class="ingest-meta">
                <div class="ingest-meta-row">
                  <dt>{{ t('admin.uploadCenter.video.storageLabel') }}</dt>
                  <dd>
                    <span class="tag" :class="videoDone.storageBackend === 's3' ? 'tag--green' : 'tag--blue'">
                      {{ videoDone.storageBackend === 's3' ? t('admin.uploadCenter.video.storageS3') : t('admin.uploadCenter.video.storageLocal') }}
                    </span>
                    <span v-if="videoDone.s3Key" class="ingest-key cv-mono">{{ videoDone.s3Key }}</span>
                  </dd>
                </div>
                <div v-if="videoDone.asrStatus" class="ingest-meta-row">
                  <dt>{{ t('admin.uploadCenter.video.asrLabel') }}</dt>
                  <dd>
                    <span class="tag" :class="videoDone.asrStatus === 'ok' || videoDone.asrStatus === 'done' ? 'tag--green' : 'tag--amber'">
                      {{ videoDone.asrStatus }}
                    </span>
                  </dd>
                </div>
                <div class="ingest-meta-row">
                  <dt>{{ t('admin.uploadCenter.video.vectorLabel') }}</dt>
                  <dd>
                    <span class="tag" :class="videoDone.embeddingIndexed ? 'tag--green' : 'tag--amber'">
                      {{ videoDone.embeddingIndexed ? t('admin.uploadCenter.video.vectorIndexed') : t('admin.uploadCenter.video.vectorPending') }}
                    </span>
                  </dd>
                </div>
              </dl>
              <div v-if="videoDone.recommendScenarios.length > 0" class="ingest-scenarios">
                <p class="ingest-sublabel">{{ t('admin.uploadCenter.video.scenariosLabel') }}</p>
                <div class="ingest-chips">
                  <span v-for="sc in videoDone.recommendScenarios" :key="sc" class="tag tag--blue">{{ sc }}</span>
                </div>
              </div>
              <div v-if="videoDone.markdownSummary" class="ingest-markdown">
                <p class="ingest-sublabel">{{ t('admin.uploadCenter.video.markdownLabel') }}</p>
                <pre class="ingest-md-body">{{ videoDone.markdownSummary }}</pre>
              </div>
            </div>
            <video class="preview-player" :key="videoDone.playUrl" :src="videoDone.playUrl" controls autoplay muted playsinline preload="metadata"></video>
          </template>
        </div>
      </div>
    </section>

    <!-- Tab 3: calm audio ("for tired you") -->
    <section v-show="activeTab === 'audio'" class="panel" data-testid="audio-panel">
      <h2 class="panel-title">{{ t('admin.uploadCenter.audio.title') }}</h2>
      <p class="panel-sub">{{ t('admin.uploadCenter.audio.sub') }}</p>

      <div class="work-columns">
        <div>
          <div
            class="dropzone"
            :class="{ 'dropzone--over': audioDragging }"
            role="button"
            tabindex="0"
            :aria-label="t('admin.uploadCenter.audio.dropzoneAria')"
            @click="pickAudioFile"
            @keydown.enter="pickAudioFile"
            @dragover="event => { audioDragging = true; event.preventDefault() }"
            @dragleave="audioDragging = false"
            @drop="onAudioDrop"
          >
            <FileTypeIcon kind="audio" class="dropzone-file-icon" />
            <p class="dropzone-hint">{{ t('admin.uploadCenter.audio.dropzoneHint') }}</p>
            <p class="dropzone-sub">{{ t('admin.uploadCenter.audio.dropzoneFormats') }}</p>
            <input ref="audioFileInput" type="file" accept=".mp3,.wav,.m4a,.aac,.ogg,audio/mpeg" class="visually-hidden-input" tabindex="-1" @change="onAudioFileChange" />
          </div>

          <p v-if="audioFile" class="picked-file">
            <FileTypeIcon :filename="audioFile.name" />
            <span class="picked-name">{{ audioFile.name }}</span>
            <span class="picked-size">{{ mb(audioFile.size) }} MB</span>
            <button type="button" class="chip-button" @click.stop="clearAudioFile">{{ t('admin.knowledge.removeFile') }}</button>
          </p>

          <div class="upload-fields">
            <label class="field">
              <span class="field-label">{{ t('u.titleLabel') }}</span>
              <input v-model="audioTitle" type="text" class="field-input" />
            </label>
          </div>
        </div>

        <div class="result-column">
          <div v-if="audioUploading || audioProgress?.percent === 100" class="progress-block">
            <div class="progress-track" aria-hidden="true">
              <div class="progress-fill" :style="{ width: `${audioProgress?.percent ?? 0}%` }"></div>
            </div>
            <p class="progress-label cv-mono">{{ progressLabel(audioProgress) }}</p>
          </div>

          <p v-if="audioError" class="warn-line">{{ audioError }}</p>

          <div class="action-row">
            <button type="button" class="primary-button" :disabled="!audioFile || audioUploading" @click="onAudioUpload">
              {{ audioUploading ? t('admin.videos.uploading') : t('admin.uploadCenter.audio.uploadAction') }}
            </button>
          </div>

          <template v-if="audioDone">
            <p class="ok-line">{{ t('admin.uploadCenter.audio.doneLine', { mb: mb(audioDone.bytes) }) }}</p>
            <audio class="preview-audio" :key="audioDone.playUrl" :src="audioDone.playUrl" controls preload="metadata"></audio>
            <p class="muted-line">{{ t('admin.uploadCenter.audio.parentNote') }}</p>
          </template>
        </div>
      </div>
    </section>

    <!-- Tab 4: toolbox (printable PDF + demo video) -->
    <section v-show="activeTab === 'toolbox'" class="panel" data-testid="toolbox-panel">
      <h2 class="panel-title">{{ t('admin.uploadCenter.toolbox.title') }}</h2>
      <p class="panel-sub">{{ t('admin.uploadCenter.toolbox.sub') }}</p>

      <div class="work-columns">
        <div class="tool-dropzones">
          <div
            class="dropzone dropzone--compact"
            :class="{ 'dropzone--over': toolDragging === 'printable' }"
            role="button"
            tabindex="0"
            :aria-label="t('admin.uploadCenter.toolbox.printableAria')"
            @click="pickToolPrintable"
            @keydown.enter="pickToolPrintable"
            @dragover="event => { toolDragging = 'printable'; event.preventDefault() }"
            @dragleave="toolDragging = ''"
            @drop="onToolPrintableDrop"
          >
            <FileTypeIcon kind="pdf" class="dropzone-file-icon dropzone-file-icon--sm" />
            <p class="dropzone-hint">{{ t('admin.uploadCenter.toolbox.printableHint') }}</p>
            <p class="dropzone-sub">{{ t('admin.uploadCenter.toolbox.printableFormats') }}</p>
            <input ref="toolPrintableInput" type="file" accept=".pdf,.png,.jpg,.jpeg,application/pdf" class="visually-hidden-input" tabindex="-1" @change="onToolPrintableChange" />
          </div>
          <div
            class="dropzone dropzone--compact"
            :class="{ 'dropzone--over': toolDragging === 'demo' }"
            role="button"
            tabindex="0"
            :aria-label="t('admin.uploadCenter.toolbox.demoAria')"
            @click="pickToolDemo"
            @keydown.enter="pickToolDemo"
            @dragover="event => { toolDragging = 'demo'; event.preventDefault() }"
            @dragleave="toolDragging = ''"
            @drop="onToolDemoDrop"
          >
            <FileTypeIcon kind="video" class="dropzone-file-icon dropzone-file-icon--sm" />
            <p class="dropzone-hint">{{ t('admin.uploadCenter.toolbox.demoHint') }}</p>
            <p class="dropzone-sub">{{ t('admin.uploadCenter.toolbox.demoFormats') }}</p>
            <input ref="toolDemoInput" type="file" accept=".mp4,.mov,.webm,video/mp4" class="visually-hidden-input" tabindex="-1" @change="onToolDemoChange" />
          </div>

          <p v-if="toolPrintable" class="picked-file">
            <FileTypeIcon :filename="toolPrintable.name" />
            <span class="picked-name">{{ toolPrintable.name }}</span>
            <span class="picked-size">{{ mb(toolPrintable.size) }} MB</span>
            <button type="button" class="chip-button" @click.stop="clearToolPrintable">{{ t('admin.knowledge.removeFile') }}</button>
          </p>
          <p v-if="toolDemo" class="picked-file">
            <FileTypeIcon :filename="toolDemo.name" />
            <span class="picked-name">{{ toolDemo.name }}</span>
            <span class="picked-size">{{ mb(toolDemo.size) }} MB</span>
            <button type="button" class="chip-button" @click.stop="clearToolDemo">{{ t('admin.knowledge.removeFile') }}</button>
          </p>

          <div class="upload-fields">
            <label class="field">
              <span class="field-label">{{ t('admin.uploadCenter.toolbox.nameLabel') }}</span>
              <input v-model="toolTitle" type="text" class="field-input" />
            </label>
          </div>
        </div>

        <div class="result-column">
          <div v-if="toolUploading || toolProgress?.percent === 100" class="progress-block">
            <div class="progress-track" aria-hidden="true">
              <div class="progress-fill" :style="{ width: `${toolProgress?.percent ?? 0}%` }"></div>
            </div>
            <p class="progress-label cv-mono">{{ progressLabel(toolProgress) }}</p>
          </div>

          <p v-if="toolError" class="warn-line">{{ toolError }}</p>

          <div class="action-row">
            <button type="button" class="primary-button" :disabled="!toolPrintable || toolUploading" @click="onToolUpload">
              {{ toolUploading ? t('admin.videos.uploading') : t('admin.uploadCenter.toolbox.uploadAction') }}
            </button>
          </div>

          <template v-if="toolDone">
            <p class="ok-line">{{ t('admin.uploadCenter.toolbox.doneLine') }}</p>
            <video v-if="toolDone.demoUrl" class="preview-player" :key="toolDone.demoUrl" :src="toolDone.demoUrl" controls autoplay muted playsinline preload="metadata"></video>
            <p v-else class="muted-line">{{ t('admin.uploadCenter.toolbox.noDemo') }}</p>
            <a v-if="toolDone.printableUrl" class="ghost-button" :href="toolDone.printableUrl" target="_blank" rel="noopener">
              {{ t('admin.uploadCenter.toolbox.checkPrintable') }}
            </a>
          </template>
        </div>
      </div>
    </section>

    <!-- Bottom: live unified shelf -->
    <section class="panel">
      <div class="shelf-head">
        <h2 class="panel-title">{{ t('admin.uploadCenter.shelfTitle') }}</h2>
        <label class="filter-label">
          <span class="field-label">{{ t('admin.uploadCenter.filterLabel') }}</span>
          <select v-model="shelfFilter" class="field-input filter-select" :data-testid="'upload-center-shelf-filter'">
            <option value="all">{{ t('admin.uploadCenter.filter_all') }}</option>
            <option value="knowledge">{{ t('admin.uploadCenter.filter_knowledge') }}</option>
            <option value="video_library">{{ t('admin.uploadCenter.filter_video') }}</option>
            <option value="audio_calm">{{ t('admin.uploadCenter.filter_audio') }}</option>
            <option value="toolbox">{{ t('admin.uploadCenter.filter_toolbox') }}</option>
            <option value="article">{{ t('admin.uploadCenter.filter_article') }}</option>
          </select>
        </label>
        <button type="button" class="ghost-button" :disabled="shelfLoading" @click="refreshAll">
          {{ t('u.refresh') }}
        </button>
      </div>

      <p v-if="shelfDegraded" class="muted-line">{{ t('admin.uploadCenter.shelfDegraded') }}</p>
      <p v-if="shelfLoading" class="muted-line">{{ t('u.loading') }}</p>
      <p v-else-if="shelfRows.length === 0" class="muted-line">{{ t('admin.uploadCenter.shelfEmpty') }}</p>

      <div v-else class="table-wrap">
        <table class="wb-table">
          <thead>
            <tr>
              <th scope="col" class="col-content">{{ t('admin.uploadCenter.colContent') }}</th>
              <th scope="col" class="col-lane">{{ t('admin.uploadCenter.colLane') }}</th>
              <th scope="col" class="col-status">{{ t('admin.uploadCenter.colStatus') }}</th>
              <th scope="col" class="col-actions">{{ t('admin.knowledge.colActions') }}</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="row in shelfRows" :key="`${row.kind}-${row.id}`">
              <td>
                <span class="row-file">
                  <FileTypeIcon :kind="shelfIconKind(row)" class="shelf-icon" />
                  <span class="row-copy">
                    <span class="row-title" :title="row.title">{{ row.title }}</span>
                    <span class="row-sub cv-mono">{{ row.id }}</span>
                  </span>
                </span>
              </td>
              <td>
                <span v-if="row.kind === 'catalog'" class="tag" :class="`tag--${sectionTone(row.section)}`">
                  {{ t(`admin.uploadCenter.lane_${row.section}`) }}
                </span>
                <span v-else class="tag tag--green">{{ t('admin.uploadCenter.lane_knowledge') }}</span>
              </td>
              <td>
                <span v-if="row.kind === 'knowledge'" class="tag" :class="`tag--${parseTone(row.knowledge!.parse_status)}`">
                  {{ statusLabel(row.knowledge!.parse_status) }}
                </span>
                <span
                  v-if="row.kind === 'knowledge'"
                  class="tag"
                  :class="`tag--${publishTone(row.knowledge!.publish_status)}`"
                >
                  {{ statusLabel(row.knowledge!.publish_status) }}
                </span>
                <span
                  v-else
                  class="tag"
                  :class="`tag--${catalogReviewTone(row.catalog!)}`"
                  :data-testid="`shelf-review-${row.id}`"
                >
                  {{ catalogReviewLabel(row.catalog!) }}
                </span>
              </td>
              <td class="actions-cell">
                <button
                  v-if="row.kind === 'catalog' && row.catalog?.content_type !== 'article'"
                  type="button"
                  class="chip-button"
                  @click="previewRow(row)"
                >
                  {{ t('admin.uploadCenter.actionPreview') }}
                </button>
                <button
                  v-if="row.kind === 'catalog' && row.catalog?.content_type !== 'article'"
                  type="button"
                  class="chip-button"
                  :data-testid="`shelf-download-${row.id}`"
                  :disabled="downloadingId === row.id"
                  @click="downloadRow(row)"
                >
                  {{ t('admin.uploadCenter.actionDownload') }}
                </button>
                <button
                  v-if="row.kind === 'knowledge'"
                  type="button"
                  class="chip-button"
                  @click="probeRow(row)"
                >
                  {{ t('admin.knowledge.tryRetrieve') }}
                </button>
                <router-link v-if="row.kind === 'knowledge'" class="chip-button" to="/admin/review">
                  {{ t('admin.knowledge.gotoReview') }}
                </router-link>
                <router-link
                  v-if="row.kind === 'catalog' && row.catalog?.content_type === 'article'"
                  class="chip-button"
                  to="/admin/articles"
                >
                  {{ t('admin.articles.editAction') }}
                </router-link>
                <template v-if="row.kind === 'catalog'">
                  <template v-if="confirmDeleteId === row.id">
                    <button
                      type="button"
                      class="chip-button chip-button--danger"
                      :data-testid="`shelf-delete-confirm-${row.id}`"
                      :disabled="deletingId === row.id"
                      @click="confirmDeleteRow(row)"
                    >
                      {{ t('admin.uploadCenter.actionDeleteConfirm') }}
                    </button>
                    <button
                      type="button"
                      class="chip-button"
                      @click="cancelDeleteRow"
                    >
                      {{ t('u.cancel') }}
                    </button>
                  </template>
                  <button
                    v-else
                    type="button"
                    class="chip-button chip-button--danger"
                    :data-testid="`shelf-delete-${row.id}`"
                    :disabled="deletingId === row.id"
                    @click="requestDeleteRow(row)"
                  >
                    {{ t('admin.uploadCenter.actionDelete') }}
                  </button>
                </template>
              </td>
            </tr>
          </tbody>
        </table>
      </div>

      <p v-if="previewError" class="warn-line">{{ previewError }}</p>
      <video
        v-if="previewingId && previewUrl && previewKind === 'video'"
        :key="previewUrl"
        class="preview-player"
        :src="previewUrl"
        controls
        playsinline
        preload="metadata"
      ></video>
      <audio
        v-else-if="previewingId && previewUrl && previewKind === 'audio'"
        :key="previewUrl"
        class="preview-audio"
        :src="previewUrl"
        controls
        preload="metadata"
      ></audio>
      <a
        v-if="previewingId && previewPrintableUrl"
        class="ghost-button shelf-printable"
        :href="previewPrintableUrl"
        target="_blank"
        rel="noopener"
      >
        {{ t('admin.uploadCenter.toolbox.checkPrintable') }}
      </a>
    </section>
  </div>
</template>

<style scoped>
.upload-center {
  display: grid;
  gap: 18px;
}

/* ---- video ingest result card (S3 / ASR / Markdown / vector) ---- */
.ingest-card {
  display: grid;
  gap: 10px;
  border: 1px solid var(--color-admin-border);
  border-radius: 14px;
  background: var(--color-admin-surface);
  padding: 12px 14px;
}

.ingest-card-title {
  margin: 0;
  font-size: 13px;
  font-weight: 600;
  color: var(--color-admin-heading);
}

.ingest-meta {
  margin: 0;
  display: grid;
  gap: 6px;
}

.ingest-meta-row {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.ingest-meta-row dt {
  font-size: 12px;
  color: var(--color-admin-muted);
  min-width: 72px;
}

.ingest-meta-row dd {
  margin: 0;
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}

.ingest-key {
  font-size: 11px;
  color: var(--color-admin-muted);
  word-break: break-all;
}

.ingest-sublabel {
  margin: 0 0 6px;
  font-size: 12px;
  font-weight: 600;
  color: var(--color-admin-muted);
}

.ingest-chips {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.ingest-md-body {
  margin: 0;
  padding: 10px 12px;
  border: 1px solid var(--color-admin-border);
  border-radius: 10px;
  background: var(--color-admin-bg);
  font-family: inherit;
  font-size: 12px;
  line-height: 1.55;
  color: var(--color-admin-heading);
  white-space: pre-wrap;
  word-break: break-word;
  max-height: 180px;
  overflow-y: auto;
}

/* ---- top switch cards ---- */
.tab-row {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 12px;
}

.tab-card {
  display: flex;
  align-items: center;
  gap: 12px;
  border: 1px solid var(--color-admin-border);
  border-radius: 16px;
  background: var(--color-admin-surface);
  padding: 14px 16px 12px;
  text-align: left;
  font-family: inherit;
  cursor: pointer;
  position: relative;
  overflow: hidden;
  transition: border-color 0.15s ease, background 0.15s ease;
}

.tab-icon {
  --fti-size: 40px;
}

.tab-copy {
  display: grid;
  gap: 6px;
  min-width: 0;
}

.tab-head {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.tab-card::before {
  content: '';
  position: absolute;
  inset: 0 auto 0 0;
  width: 4px;
  background: var(--color-admin-deep);
}

.tab-card--video::before {
  background: var(--color-admin-info);
}

.tab-card--audio::before {
  background: var(--color-admin-amber);
}

.tab-card--toolbox::before {
  background: var(--color-admin-violet);
}

.tab-card:hover {
  border-color: var(--color-admin-deep);
}

.tab-card--active {
  background: var(--color-admin-active-bg);
  border-color: var(--color-admin-deep);
}

.tab-name {
  font-size: 14px;
  font-weight: 600;
  color: var(--color-admin-heading);
}

.tab-badge {
  border-radius: 999px;
  background: var(--color-admin-deep);
  color: var(--color-admin-surface);
  padding: 2px 10px;
  font-family: 'Azeret Mono', ui-monospace, monospace;
  font-size: 11px;
}

.tab-sub {
  font-size: 11.5px;
  color: var(--color-admin-text-secondary);
}

/* ---- panels ---- */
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
  margin: 0 0 14px;
  font-size: 12.5px;
  color: var(--color-admin-text-secondary);
}

.work-columns {
  display: grid;
  grid-template-columns: minmax(320px, 5fr) minmax(320px, 5fr);
  gap: 22px;
  align-items: start;
}

.result-column {
  display: grid;
  gap: 12px;
  align-content: start;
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
  border-color: var(--color-admin-deep);
  outline: none;
}

.dropzone--compact {
  padding: 16px 14px;
}

/* Wave 11: the two-tone file glyph replaces the old line-art upload arrow. */
.dropzone-file-icon {
  --fti-size: 56px;
  margin-top: 2px;
}

.dropzone-file-icon--sm {
  --fti-size: 40px;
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

.tool-dropzones {
  display: grid;
  gap: 10px;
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

.picked-meta {
  border: 1px solid var(--color-admin-border);
  border-radius: 999px;
  background: var(--color-admin-active-bg);
  padding: 2px 8px;
  font-size: 11px;
  color: var(--color-admin-deep);
  flex: none;
}

/* ---- Wave 9 publish switches ---- */
.switch-row {
  display: grid;
  gap: 8px;
  border: 1px solid var(--color-admin-border);
  border-radius: 12px;
  background: var(--color-admin-zone-bg);
  padding: 10px 12px;
}

.switch-item {
  display: flex;
  align-items: flex-start;
  gap: 10px;
  cursor: pointer;
}

.switch-item input[type='checkbox'] {
  width: 16px;
  height: 16px;
  margin: 2px 0 0;
  accent-color: var(--color-admin-deep);
  flex: none;
}

.switch-item--off {
  opacity: 0.55;
  cursor: default;
}

.switch-text {
  display: grid;
  gap: 2px;
}

.switch-name {
  font-size: 12.5px;
  font-weight: 600;
  color: var(--color-admin-heading);
}

.switch-sub {
  font-size: 11.5px;
  color: var(--color-admin-text-muted);
}

.switch-queue-note {
  margin: 0;
  font-size: 11.5px;
}

/* ---- Wave 9 four-stage pipeline card ---- */
.pipe-card {
  display: grid;
  gap: 10px;
  border: 1px solid var(--color-admin-border-mint);
  border-radius: 14px;
  background: var(--color-admin-card-tint);
  padding: 14px 16px;
}

.pipe-title {
  margin: 0;
  font-size: 13px;
  font-weight: 700;
  color: var(--color-admin-deep);
}

.pipe-steps {
  list-style: none;
  margin: 0;
  padding: 0;
  display: grid;
  gap: 8px;
}

.pipe-step {
  display: flex;
  align-items: flex-start;
  gap: 10px;
}

.pipe-index {
  width: 22px;
  height: 22px;
  border-radius: 999px;
  display: grid;
  place-items: center;
  font-size: 12px;
  flex: none;
  background: var(--color-admin-track);
  color: var(--color-admin-text-secondary);
}

.pipe-copy {
  display: grid;
  gap: 1px;
  min-width: 0;
}

.pipe-name {
  font-size: 12.5px;
  color: var(--color-admin-text-body);
}

.pipe-state {
  font-size: 11px;
  color: var(--color-admin-text-muted);
}

.pipe-step--active .pipe-index {
  background: var(--color-admin-deep);
  color: var(--color-admin-surface);
}

.pipe-step--active .pipe-name {
  color: var(--color-admin-deep);
  font-weight: 600;
}

.pipe-step--done .pipe-index {
  background: var(--color-admin-pipe-done-bg);
  color: var(--color-admin-deep);
}

.pipe-step--done .pipe-name {
  color: var(--color-admin-heading);
}

.pipe-step--skipped {
  opacity: 0.6;
}

.pipe-step--failed .pipe-index {
  background: var(--color-admin-danger-bg);
  color: var(--color-admin-danger);
}

.pipe-step--failed .pipe-name,
.pipe-step--failed .pipe-state {
  color: var(--color-admin-danger);
}

.pipe-uri-line {
  display: flex;
  align-items: center;
  gap: 10px;
  min-width: 0;
  border-top: 1px dashed var(--color-admin-border-mint);
  padding-top: 10px;
}

.pipe-uri {
  font-size: 11px;
  color: var(--color-admin-deep);
  font-weight: 600;
  word-break: break-all;
}

/* ---- Wave 9 transcript markdown reader ---- */
.transcript-box {
  border: 1px solid var(--color-admin-border);
  border-radius: 12px;
  background: var(--color-admin-surface-soft);
  padding: 10px 14px;
}

.transcript-box summary {
  cursor: pointer;
  font-size: 12.5px;
  font-weight: 600;
  color: var(--color-admin-heading);
}

.transcript-chars {
  margin-left: 8px;
  font-size: 11px;
  font-weight: 400;
  color: var(--color-admin-text-muted);
}

.transcript-body {
  margin: 10px 0 0;
  font-family: inherit;
  font-size: 12.5px;
  line-height: 1.7;
  color: var(--color-admin-text-body);
  white-space: pre-wrap;
  word-break: break-word;
  max-height: 240px;
  overflow-y: auto;
}

.kb-media-preview {
  display: grid;
  gap: 8px;
}

/* ---- fields ---- */
.upload-fields {
  display: grid;
  gap: 10px;
  margin-top: 12px;
}

.field-grid {
  display: grid;
  grid-template-columns: minmax(160px, 220px) minmax(0, 1fr);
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
  border-color: var(--color-admin-deep);
}

/* ---- real byte progress ---- */
.progress-block {
  border: 1px solid var(--color-admin-border);
  border-radius: 12px;
  background: var(--color-admin-zone-bg);
  padding: 12px 14px;
}

.progress-track {
  height: 6px;
  border-radius: 999px;
  background: var(--color-admin-track);
  overflow: hidden;
}

.progress-fill {
  height: 100%;
  border-radius: 999px;
  background: var(--color-admin-deep);
  transition: width 0.2s ease;
}

.progress-label {
  margin: 8px 0 0;
  font-size: 11.5px;
  color: var(--color-admin-text-body);
}

/* ---- buttons ---- */
.action-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 10px;
}

.kb-action {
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
  background: var(--color-admin-deep);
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
  text-decoration: none;
  cursor: pointer;
}

.ghost-button:disabled {
  opacity: 0.5;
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
}

.chip-button:hover {
  border-color: var(--color-admin-deep);
}

.chip-button--danger:hover {
  border-color: var(--color-admin-danger);
  color: var(--color-admin-danger);
}

/* ---- OpenViking result ---- */
.ov-line {
  display: flex;
  align-items: center;
  gap: 10px;
  min-width: 0;
}

.ov-uri {
  font-size: 11px;
  color: var(--color-admin-ok);
  word-break: break-all;
}

.extract-box {
  border: 1px solid var(--color-admin-border);
  border-radius: 12px;
  background: var(--color-admin-surface-soft);
  padding: 12px 14px;
}

.extract-title {
  margin: 0 0 6px;
  font-size: 12px;
  font-weight: 600;
  color: var(--color-admin-heading);
}

.extract-body {
  margin: 0;
  font-size: 12.5px;
  line-height: 1.7;
  color: var(--color-admin-text-body);
  white-space: pre-wrap;
  word-break: break-word;
  max-height: 180px;
  overflow-y: auto;
}

.probe-box {
  border: 1px solid var(--color-admin-border-mint);
  border-radius: 12px;
  background: var(--color-admin-card-tint);
  padding: 12px 14px;
}

.probe-title {
  margin: 0 0 8px;
  font-size: 12.5px;
  font-weight: 600;
  color: var(--color-admin-heading);
}

.search-row {
  display: flex;
  gap: 10px;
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

/* ---- preview players ---- */
.preview-player {
  width: 100%;
  max-width: 720px;
  border-radius: 14px;
  background: var(--color-admin-player-bg);
  aspect-ratio: 16 / 9;
}

.preview-audio {
  width: 100%;
  max-width: 520px;
}

/* ---- shelf ---- */
.shelf-head {
  display: flex;
  align-items: center;
  gap: 14px;
  margin-bottom: 4px;
}

.shelf-head .panel-title {
  margin: 0;
}

.filter-label {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-left: auto;
}

.filter-label .field-label {
  margin: 0;
  white-space: nowrap;
}

.filter-select {
  width: auto;
  min-width: 130px;
}

/* Wave 11: narrow workbenches scroll the shelf sideways instead of squeezing
   the action buttons into vertical text stacks. */
.table-wrap {
  margin-top: 10px;
  border: 1px solid var(--color-admin-border-soft);
  border-radius: 14px;
  overflow-x: auto;
}

/* Round 3 column widths: content column wide (title ellipsizes), lane and
   status fixed-ish so badges stop colliding with the description text.
   Full text stays available via the title attribute. */
.col-content {
  min-width: 260px;
  max-width: 480px;
}

.col-lane {
  width: 130px;
}

.col-status {
  min-width: 170px;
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

.row-title {
  display: block;
  font-weight: 600;
  color: var(--color-admin-heading);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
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

.actions-cell {
  white-space: nowrap;
}

.actions-cell .chip-button {
  margin-right: 8px;
  white-space: nowrap;
  flex-shrink: 0;
}

.tag {
  display: inline-block;
  border-radius: 999px;
  padding: 3px 10px;
  font-size: 11.5px;
  white-space: nowrap;
  margin-right: 4px;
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

.tag--violet {
  background: var(--color-admin-violet-bg);
  color: var(--color-admin-violet);
}

.tag--grey {
  background: var(--color-admin-grey-bg);
  color: var(--color-admin-text-secondary);
}

.shelf-printable {
  justify-self: start;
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
  margin: 0;
  font-size: 12.5px;
  color: var(--color-admin-ok);
}

.cv-mono {
  font-family: 'Azeret Mono', ui-monospace, monospace;
}

@media (max-width: 1100px) {
  .tab-row {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }

  .work-columns {
    grid-template-columns: 1fr;
  }

  .field-grid {
    grid-template-columns: 1fr;
  }
}
</style>
