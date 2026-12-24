<script setup lang="ts">
// Knowledge review backoffice (Spec 03 D-3 separation of duties). Rendered
// inside the Wave 6 AdminLayout shell via the /admin parent route. Reviewers
// see the pending queue, read the extracted preview, then approve / reject /
// unpublish with the full decision history per version.
// WP3a extends the page with the content review queue: catalog uploads
// (videos / calm audio / toolbox) and articles that wait for a human decision
// before parents can see them. The ops super admin may review their own
// uploads; those decisions carry the self_review stamp shown in the list.
import { computed, onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import {
  fetchPreview,
  fetchWhitelist,
  getAdminToken,
  listVersions,
  reviewVersion,
  type AdminApiError,
  type KnowledgePreview,
  type KnowledgeVersionRow,
} from '../../services/adminKnowledge'
import {
  fetchCatalogPlayUrl,
  fetchReviewQueue,
  reviewCatalogItem,
  toCatalogMediaUrl,
  type AdminCatalogItem,
  type ReviewDecision,
} from '../../services/adminCatalog'

const { t } = useI18n()

const DECISIONS = ['approved', 'rejected', 'unpublished'] as const
type Decision = (typeof DECISIONS)[number]

// --- review workspace state ---
const pending = ref<KnowledgeVersionRow[]>([])
const loadingQueue = ref(false)
const queueError = ref('')
const preview = ref<KnowledgePreview | null>(null)
const comment = ref('')
// C5: 「Dr Minna 已看过并确认内容」确认框（d19.check）；批准发布时随 payload 上报。
const minnaConfirmed = ref(false)
const acting = ref(false)
const actionMessage = ref('')
const actionError = ref('')
const whitelist = ref<string[]>([])

// --- WP3a: content review queue state ---
const contentQueue = ref<AdminCatalogItem[]>([])
const contentLoading = ref(false)
const contentError = ref('')
const contentPicked = ref<AdminCatalogItem | null>(null)
const contentComment = ref('')
const contentActing = ref(false)
const contentMessage = ref('')
const contentActionError = ref('')
const contentPreviewUrl = ref('')
const contentPreviewPrintable = ref('')
const contentPreviewKind = ref<'video' | 'audio'>('video')
const contentPreviewError = ref('')

const whitelistCount = computed(() => whitelist.value.length)
const parsedPending = computed(() => pending.value.filter(row => row.parse_status === 'ready' || row.parse_status === 'parsed').length)

const DECISION_KEYS: Record<string, string> = {
  approved: 'admin.review.decisionApproved',
  rejected: 'admin.review.decisionRejected',
  unpublished: 'admin.review.decisionUnpublished',
}

const decisionLabel = (decision: string): string => {
  const key = DECISION_KEYS[decision]
  return key ? t(key) : decision
}

// Wave 11: pipeline statuses render as localized pills, never raw English enums.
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

const statusLabel = (status: string): string => {
  const key = STATUS_KEYS[status]
  return key ? t(key) : status
}

onMounted(async () => {
  if (getAdminToken()) {
    await refreshQueue()
    await refreshContentQueue()
  }
})

async function refreshQueue() {
  loadingQueue.value = true
  queueError.value = ''
  try {
    pending.value = (await listVersions('all', 'pending_review')).versions
    whitelist.value = (await fetchWhitelist()).published_uris
  } catch (error) {
    const apiError = error as AdminApiError
    queueError.value = apiError.status === 401
      ? t('u.sessionExpired')
      : t('admin.review.errQueue', { msg: apiError.message })
  } finally {
    loadingQueue.value = false
  }
}

async function openPreview(row: KnowledgeVersionRow) {
  actionError.value = ''
  actionMessage.value = ''
  // C5 fix round 1: switching versions must not carry the previous preview's
  // state — a checked 「Dr Minna 已看过并确认内容」box (or a draft comment)
  // from version A must not be submitted for version B.
  minnaConfirmed.value = false
  comment.value = ''
  try {
    preview.value = await fetchPreview(row.version_id)
  } catch (error) {
    const apiError = error as AdminApiError
    actionError.value = t('admin.review.errPreview', { msg: apiError.message })
  }
}

async function decide(decision: Decision) {
  if (!preview.value || acting.value) return
  acting.value = true
  actionError.value = ''
  actionMessage.value = ''
  try {
    const result = await reviewVersion(
      preview.value.version_id,
      decision,
      comment.value.trim(),
      decision === 'approved' && minnaConfirmed.value,
    )
    actionMessage.value = t('admin.review.decidedMsg', {
      decision: decisionLabel(decision),
      status: result.publish_status,
      extra: result.ov_delete_queued ? t('admin.review.ovDeleteQueued') : '',
    })
    comment.value = ''
    minnaConfirmed.value = false
    preview.value = await fetchPreview(preview.value.version_id)
    await refreshQueue()
  } catch (error) {
    const apiError = error as AdminApiError
    actionError.value =
      apiError.code === 'SELF_APPROVAL_FORBIDDEN'
        ? t('admin.review.errSelfApproval')
        : t('admin.alerts.errAction', { msg: apiError.message })
  } finally {
    acting.value = false
  }
}

// ================= WP3a: content review queue =================

async function refreshContentQueue(): Promise<void> {
  contentLoading.value = true
  contentError.value = ''
  try {
    const body = await fetchReviewQueue()
    contentQueue.value = body.items
  } catch (error) {
    const apiError = error as AdminApiError
    contentError.value =
      apiError.code === 'SELF_APPROVAL_FORBIDDEN'
        ? t('admin.contentReview.errSelfApproval')
        : t('admin.contentReview.errQueue', { msg: apiError.message })
  } finally {
    contentLoading.value = false
  }
}

/** Article rows render their body inline; media rows fetch a signed preview. */
async function pickContent(item: AdminCatalogItem): Promise<void> {
  contentPicked.value = item
  contentMessage.value = ''
  contentActionError.value = ''
  contentComment.value = ''
  contentPreviewUrl.value = ''
  contentPreviewPrintable.value = ''
  contentPreviewError.value = ''
  if (item.content_type === 'article') return
  contentPreviewKind.value = item.section === 'audio_calm' ? 'audio' : 'video'
  try {
    const link = await fetchCatalogPlayUrl(item.id)
    contentPreviewUrl.value = toCatalogMediaUrl(link.play_url)
    contentPreviewPrintable.value = toCatalogMediaUrl(link.printable_url)
    if (!contentPreviewUrl.value && !contentPreviewPrintable.value) {
      contentPreviewError.value = t('admin.contentReview.linkFailed')
    }
  } catch {
    contentPreviewError.value = t('admin.contentReview.linkFailed')
  }
}

async function decideContent(decision: ReviewDecision): Promise<void> {
  const item = contentPicked.value
  if (!item || contentActing.value) return
  contentActing.value = true
  contentActionError.value = ''
  contentMessage.value = ''
  try {
    const result = await reviewCatalogItem(item.id, decision, contentComment.value.trim())
    contentMessage.value = t('admin.contentReview.decidedMsg', {
      title: contentTitle(item),
      decision: decision === 'approved' ? t('admin.review.decisionApproved') : t('admin.review.decisionRejected'),
      extra: result.self_review ? t('admin.contentReview.decidedSelfExtra') : '',
    })
    contentPicked.value = null
    contentComment.value = ''
    await refreshContentQueue()
  } catch (error) {
    const apiError = error as AdminApiError
    contentActionError.value =
      apiError.code === 'SELF_APPROVAL_FORBIDDEN'
        ? t('admin.contentReview.errSelfApproval')
        : t('admin.contentReview.errDecide', { msg: apiError.message })
  } finally {
    contentActing.value = false
  }
}

const CONTENT_LANE_KEYS: Record<string, string> = {
  video_library: 'admin.uploadCenter.lane_video_library',
  audio_calm: 'admin.uploadCenter.lane_audio_calm',
  toolbox: 'admin.uploadCenter.lane_toolbox',
  article: 'admin.uploadCenter.lane_article',
}

function contentLaneLabel(item: AdminCatalogItem): string {
  const key = CONTENT_LANE_KEYS[item.section]
  return key ? t(key) : item.section
}

function contentLaneTone(item: AdminCatalogItem): string {
  if (item.section === 'video_library') return 'blue'
  if (item.section === 'audio_calm') return 'amber'
  if (item.section === 'toolbox') return 'violet'
  return 'green'
}

function contentTitle(item: AdminCatalogItem): string {
  return item.title_zh || item.title_en || item.id
}
</script>

<template>
  <div class="review-page">
      <!-- KPI cards -->
      <section class="kpi-row">
        <article class="kpi-card kpi-card--amber">
          <span class="kpi-value">{{ pending.length }}</span>
          <span class="kpi-label">{{ t('admin.review.kpiPending') }}</span>
        </article>
        <article class="kpi-card kpi-card--green">
          <span class="kpi-value">{{ parsedPending }}</span>
          <span class="kpi-label">{{ t('admin.review.kpiParsed') }}</span>
        </article>
        <article class="kpi-card kpi-card--blue">
          <span class="kpi-value">{{ whitelistCount }}</span>
          <span class="kpi-label">{{ t('admin.review.kpiWhitelist') }}</span>
        </article>
        <article class="kpi-card" data-testid="content-review-kpi">
          <span class="kpi-value">{{ contentQueue.length }}</span>
          <span class="kpi-label">{{ t('admin.contentReview.pendingKpi') }}</span>
        </article>
      </section>

      <div class="review-columns">
        <!-- Pending queue -->
        <section class="panel">
          <div class="panel-head">
            <h2 class="panel-title">{{ t('admin.review.queueTitle') }}</h2>
            <button type="button" class="ghost-button" :disabled="loadingQueue" @click="refreshQueue">
              {{ t('u.refresh') }}
            </button>
          </div>

          <p v-if="queueError" class="warn-line">{{ queueError }}</p>
          <p v-else-if="loadingQueue" class="muted-line">{{ t('u.loading') }}</p>
          <p v-else-if="!pending.length" class="muted-line">
            {{ t('admin.review.queueEmpty') }}
          </p>

          <ul v-else class="pending-list divide-y">
            <li v-for="row in pending" :key="row.version_id" class="pending-item">
              <button
                type="button"
                class="pending-button"
                :class="{ 'pending-button--active': preview?.version_id === row.version_id }"
                @click="openPreview(row)"
              >
                <span class="pending-title">{{ row.title || row.version_id }}</span>
                <span class="pending-meta">
                  {{ row.asset_type }} · {{ statusLabel(row.parse_status) }} · {{ row.uploader_id.slice(0, 10) }}
                </span>
              </button>
            </li>
          </ul>

          <div class="whitelist-box">
            <p class="mono-label">{{ t('admin.review.whitelistTitle') }}</p>
            <p class="whitelist-count">{{ whitelistCount }} {{ t('admin.review.publishedCount') }}</p>
            <ul class="whitelist-uris">
              <li v-for="uri in whitelist.slice(0, 6)" :key="uri">{{ uri }}</li>
            </ul>
          </div>
        </section>

        <!-- Preview & decisions -->
        <section class="panel preview-panel">
          <template v-if="!preview">
            <p class="muted-line">{{ t('admin.review.pickHint') }}</p>
          </template>

          <template v-else>
            <h2 class="preview-title">{{ preview.title || preview.version_id }}</h2>
            <dl class="preview-meta">
              <div class="meta-row">
                <dt>{{ t('admin.review.publishStatus') }}</dt>
                <dd><span class="tag" :class="preview.publish_status === 'published' ? 'tag--green' : 'tag--amber'">{{ statusLabel(preview.publish_status) }}</span></dd>
              </div>
              <div class="meta-row">
                <dt>{{ t('admin.review.parseStatus') }}</dt>
                <dd>{{ statusLabel(preview.parse_status) }}</dd>
              </div>
              <div class="meta-row">
                <dt>{{ t('admin.review.licenseSource') }}</dt>
                <dd>{{ preview.license_source }}</dd>
              </div>
              <div class="meta-row">
                <dt>{{ t('admin.review.knowledgeUri') }}</dt>
                <dd class="mono">{{ preview.ov_resource_uri || '—' }}</dd>
              </div>
            </dl>

            <pre class="preview-body">{{ preview.extracted_preview || t('admin.review.noPreviewText') }}</pre>

            <label class="comment-field">
              <span class="field-label">{{ t('admin.review.commentLabel') }}</span>
              <textarea v-model="comment" rows="2" class="comment-input" />
            </label>

            <!-- C5: d19.check「Dr Minna 已看过并确认内容」确认框（发布面板新增） -->
            <label class="confirm-row" data-testid="minna-confirm-row">
              <input v-model="minnaConfirmed" type="checkbox" class="confirm-input" />
              <span class="confirm-box" aria-hidden="true">
                <svg
                  v-if="minnaConfirmed"
                  viewBox="0 0 24 24"
                  fill="none"
                  stroke="currentColor"
                  stroke-width="3"
                  stroke-linecap="round"
                  stroke-linejoin="round"
                >
                  <path d="m5 12.5 4.5 4.5L19 7.5" />
                </svg>
              </span>
              <span class="confirm-text">{{ t('admin.review.minnaConfirmed') }}</span>
            </label>

            <div class="decision-row">
              <button
                type="button"
                class="primary-button"
                :disabled="acting"
                @click="decide('approved')"
              >
                {{ t('admin.review.approve') }}
              </button>
              <button type="button" class="ghost-button" :disabled="acting" @click="decide('rejected')">
                {{ t('admin.review.reject') }}
              </button>
              <button
                type="button"
                class="danger-button"
                :disabled="acting"
                @click="decide('unpublished')"
              >
                {{ t('admin.review.unpublish') }}
              </button>
            </div>

            <p v-if="actionMessage" class="ok-line">{{ actionMessage }}</p>
            <p v-if="actionError" class="warn-line">{{ actionError }}</p>

            <div class="history-box">
              <p class="mono-label">{{ t('admin.review.historyTitle') }}</p>
              <p v-if="!preview.reviews.length" class="muted-line">
                {{ t('admin.review.historyEmpty') }}
              </p>
              <ul v-else class="history-list">
                <li v-for="entry in preview.reviews" :key="entry.id">
                  <span class="mono">{{ entry.created_at?.slice(0, 19) }}</span>
                  <span class="history-decision">{{ decisionLabel(entry.decision) }}</span>
                  <span class="mono">{{ entry.reviewer_id.slice(0, 10) }}</span>
                  <span v-if="entry.comment" class="history-comment">{{ entry.comment }}</span>
                </li>
              </ul>
            </div>
          </template>
        </section>
      </div>

      <!-- WP3a: content review queue (catalog uploads + articles) -->
      <section class="panel" data-testid="content-review-panel">
        <div class="panel-head">
          <div>
            <h2 class="panel-title">{{ t('admin.contentReview.panelTitle') }}</h2>
            <p class="panel-sub">{{ t('admin.contentReview.panelSub') }}</p>
          </div>
          <button type="button" class="ghost-button" :disabled="contentLoading" @click="refreshContentQueue">
            {{ t('u.refresh') }}
          </button>
        </div>

        <p v-if="contentError" class="warn-line">{{ contentError }}</p>
        <p v-else-if="contentLoading" class="muted-line">{{ t('u.loading') }}</p>
        <p v-else-if="!contentQueue.length" class="muted-line">{{ t('admin.contentReview.empty') }}</p>

        <div v-else class="content-columns">
          <ul class="content-list">
            <li v-for="item in contentQueue" :key="item.id">
              <button
                type="button"
                class="content-button"
                :class="{ 'content-button--active': contentPicked?.id === item.id }"
                :data-testid="`content-queue-${item.id}`"
                @click="pickContent(item)"
              >
                <span class="content-head">
                  <span class="content-title">{{ contentTitle(item) }}</span>
                  <span v-if="item.self_review" class="tag tag--grey">{{ t('admin.status.selfReview') }}</span>
                </span>
                <span class="content-meta">
                  <span class="tag" :class="`tag--${contentLaneTone(item)}`">{{ contentLaneLabel(item) }}</span>
                  <span class="mono">{{ item.uploader_id ? item.uploader_id.slice(0, 10) : '—' }}</span>
                </span>
              </button>
            </li>
          </ul>

          <div class="content-detail">
            <template v-if="!contentPicked">
              <p class="muted-line">{{ t('admin.contentReview.pickHint') }}</p>
            </template>
            <template v-else>
              <h3 class="content-detail-title">{{ contentTitle(contentPicked) }}</h3>
              <dl class="preview-meta">
                <div class="meta-row">
                  <dt>{{ t('admin.contentReview.uploaderLabel') }}</dt>
                  <dd class="mono">{{ contentPicked.uploader_id || '—' }}</dd>
                </div>
                <div class="meta-row">
                  <dt>{{ t('admin.uploadCenter.colLane') }}</dt>
                  <dd>{{ contentLaneLabel(contentPicked) }}</dd>
                </div>
              </dl>

              <p v-if="contentPicked.summary_zh" class="content-summary">{{ contentPicked.summary_zh }}</p>

              <!-- Articles render their body; media rows stream a signed preview. -->
              <template v-if="contentPicked.content_type === 'article'">
                <p class="mono-label">{{ t('admin.contentReview.articleBodyTitle') }}</p>
                <pre class="content-body">{{ contentPicked.body_zh || '—' }}</pre>
              </template>
              <template v-else>
                <p v-if="contentPreviewError" class="muted-line">{{ contentPreviewError }}</p>
                <video
                  v-else-if="contentPreviewUrl && contentPreviewKind === 'video'"
                  :key="contentPreviewUrl"
                  class="content-player"
                  :src="contentPreviewUrl"
                  controls
                  muted
                  playsinline
                  preload="metadata"
                ></video>
                <audio
                  v-else-if="contentPreviewUrl && contentPreviewKind === 'audio'"
                  :key="contentPreviewUrl"
                  class="content-audio"
                  :src="contentPreviewUrl"
                  controls
                  preload="metadata"
                ></audio>
                <a
                  v-if="contentPreviewPrintable"
                  class="ghost-button content-printable"
                  :href="contentPreviewPrintable"
                  target="_blank"
                  rel="noopener"
                >
                  {{ t('admin.uploadCenter.toolbox.checkPrintable') }}
                </a>
              </template>

              <label class="comment-field">
                <span class="field-label">{{ t('admin.contentReview.commentLabel') }}</span>
                <textarea v-model="contentComment" rows="2" class="comment-input" />
              </label>

              <div class="decision-row">
                <button type="button" class="primary-button" :disabled="contentActing" @click="decideContent('approved')">
                  {{ t('admin.contentReview.decideApproved') }}
                </button>
                <button type="button" class="danger-button" :disabled="contentActing" @click="decideContent('rejected')">
                  {{ t('admin.contentReview.decideRejected') }}
                </button>
              </div>

              <p v-if="contentMessage" class="ok-line">{{ contentMessage }}</p>
              <p v-if="contentActionError" class="warn-line">{{ contentActionError }}</p>
            </template>
          </div>
        </div>
      </section>
    </div>
</template>

<style scoped>
.review-page {
  display: grid;
  gap: 18px;
}

.kpi-row {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 14px;
}

.kpi-card {
  display: grid;
  gap: 4px;
  border: 1px solid #dfe5d9;
  border-radius: 16px;
  background: #fffdf5;
  padding: 16px 20px 14px;
  position: relative;
  overflow: hidden;
}

.kpi-card::before {
  content: '';
  position: absolute;
  inset: 0 auto 0 0;
  width: 4px;
  background: #2d6a4f;
}

.kpi-card--amber::before {
  background: #c98a2d;
}

.kpi-card--green::before {
  background: #40618e;
}

.kpi-value {
  font-size: 26px;
  font-weight: 600;
  color: #294d39;
  line-height: 1.15;
}

.kpi-label {
  font-size: 12.5px;
  color: #6b7a6f;
}

.review-columns {
  display: grid;
  grid-template-columns: minmax(280px, 360px) minmax(0, 1fr);
  gap: 18px;
  align-items: start;
}

.panel {
  border: 1px solid #dfe5d9;
  border-radius: 16px;
  background: #fffdf5;
  padding: 20px 22px;
}

.panel-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}

.panel-title {
  margin: 0;
  font-size: 15px;
  font-weight: 600;
  color: #294d39;
}

.pending-list {
  list-style: none;
  margin: 12px 0 0;
  padding: 0;
}

.pending-item {
  padding: 0;
}

.pending-button {
  display: block;
  width: 100%;
  border: none;
  background: transparent;
  padding: 12px 6px;
  font-family: inherit;
  text-align: left;
  cursor: pointer;
}

.pending-button--active .pending-title {
  color: #2d6a4f;
}

.pending-title {
  display: block;
  font-size: 13.5px;
  font-weight: 600;
  color: #294d39;
}

.pending-meta {
  display: block;
  margin-top: 3px;
  font-family: 'Azeret Mono', ui-monospace, monospace;
  font-size: 11px;
  color: #7d8b80;
}

.whitelist-box {
  margin-top: 18px;
  border-top: 1px solid #dfe5d9;
  padding-top: 14px;
}

.mono-label {
  margin: 0;
  font-family: 'Azeret Mono', ui-monospace, monospace;
  font-size: 11px;
  letter-spacing: 0.14em;
  text-transform: uppercase;
  color: #7d8b80;
}

.whitelist-count {
  margin: 6px 0 0;
  font-size: 13.5px;
  color: #294d39;
}

.whitelist-uris {
  list-style: none;
  margin: 8px 0 0;
  padding: 0;
  display: grid;
  gap: 4px;
}

.whitelist-uris li {
  font-family: 'Azeret Mono', ui-monospace, monospace;
  font-size: 10.5px;
  color: #7d8b80;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.preview-title {
  margin: 0;
  font-size: 17px;
  font-weight: 600;
  color: #294d39;
}

.preview-meta {
  margin: 12px 0 0;
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 6px 24px;
}

.meta-row {
  display: flex;
  gap: 8px;
  font-size: 12.5px;
}

.meta-row dt {
  color: #6b7a6f;
  flex: none;
}

.meta-row dd {
  margin: 0;
  color: #294d39;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.meta-row dd.mono {
  font-family: 'Azeret Mono', ui-monospace, monospace;
  font-size: 11px;
}

.tag {
  display: inline-block;
  border-radius: 999px;
  padding: 2px 10px;
  font-size: 11.5px;
}

/* C5: 徽章三态贴 d19 —— 已发布 #e4ecdd/#335a3d、待审核 #fae7c0/#7a4200、
   草稿 toolbox #f6ead8/#8a5a2b（草稿态 token 备用，当前数据模型暂无 draft 状态）。 */
.tag--green {
  background: var(--color-admin-badge-published);
  color: var(--color-admin-badge-published-text);
}

.tag--amber {
  background: var(--color-admin-badge-pending);
  color: var(--color-admin-badge-pending-text);
}

.preview-body {
  margin: 14px 0 0;
  max-height: 300px;
  overflow: auto;
  white-space: pre-wrap;
  border: 1px solid #dfe5d9;
  border-radius: 12px;
  background: #fafbf6;
  padding: 14px;
  font-family: inherit;
  font-size: 13px;
  line-height: 1.75;
  color: #294d39;
}

.comment-field {
  display: block;
  margin-top: 14px;
}

.field-label {
  display: block;
  margin-bottom: 4px;
  font-size: 12.5px;
  color: #6b7a6f;
}

.comment-input {
  width: 100%;
  border: 1px solid #dfe5d9;
  border-radius: 10px;
  background: #fafbf6;
  padding: 10px 12px;
  font-family: inherit;
  font-size: 13px;
  color: #294d39;
  resize: vertical;
  box-sizing: border-box;
  outline: none;
}

.comment-input:focus {
  border-color: #2d6a4f;
}

/* C5: 发布面板确认框，d19.checkbox 采样（28px 方框 / #c9c9c4 描边 / sage 勾） */
.confirm-row {
  position: relative;
  display: flex;
  align-items: center;
  gap: 14px;
  margin-top: 14px;
  cursor: pointer;
}

.confirm-input {
  position: absolute;
  width: 1px;
  height: 1px;
  opacity: 0;
  pointer-events: none;
}

.confirm-box {
  display: grid;
  place-items: center;
  width: 28px;
  height: 28px;
  flex: none;
  border: 2px solid var(--color-admin-check-border);
  border-radius: 7px;
  background: var(--color-panel);
  color: var(--color-admin-sage);
  box-sizing: border-box;
}

.confirm-box svg {
  width: 20px;
  height: 20px;
}

.confirm-input:focus-visible + .confirm-box {
  outline: 2px solid var(--color-primary);
  outline-offset: 2px;
}

.confirm-text {
  font-size: 13px;
  color: var(--color-heading);
}

.decision-row {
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
  color: #fffdf5;
  background: #2d6a4f;
  cursor: pointer;
}

.primary-button:disabled {
  opacity: 0.5;
}

.ghost-button {
  border: 1px solid #dfe5d9;
  border-radius: 999px;
  background: #fffdf5;
  padding: 9px 16px;
  font-size: 12.5px;
  font-family: inherit;
  color: #3d5d49;
  cursor: pointer;
}

.danger-button {
  border: 1px solid #e2c3ac;
  border-radius: 999px;
  background: #fbf1e6;
  padding: 9px 16px;
  font-size: 12.5px;
  font-family: inherit;
  color: #a4553f;
  cursor: pointer;
}

.history-box {
  margin-top: 20px;
  border-top: 1px solid #dfe5d9;
  padding-top: 14px;
}

.history-list {
  list-style: none;
  margin: 8px 0 0;
  padding: 0;
  display: grid;
  gap: 6px;
}

.history-list li {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  font-size: 12px;
  color: #294d39;
}

.mono {
  font-family: 'Azeret Mono', ui-monospace, monospace;
  font-size: 11px;
  color: #7d8b80;
}

.history-decision {
  font-weight: 600;
}

.history-comment {
  color: #6b7a6f;
}

.warn-line {
  margin: 12px 0 0;
  font-size: 12.5px;
  color: #a4553f;
}

.muted-line {
  margin: 10px 0 0;
  font-size: 12.5px;
  color: #7d8b80;
}

.ok-line {
  margin: 12px 0 0;
  font-size: 12.5px;
  color: #3d6b4f;
}

@media (max-width: 1100px) {
  .review-columns,
  .content-columns {
    grid-template-columns: 1fr;
  }
}

/* ---- WP3a content review queue ---- */
.panel-sub {
  margin: 4px 0 0;
  font-size: 12.5px;
  color: #6b7a6f;
}

.content-columns {
  display: grid;
  grid-template-columns: minmax(280px, 360px) minmax(0, 1fr);
  gap: 18px;
  align-items: start;
  margin-top: 12px;
}

.content-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: grid;
  gap: 6px;
}

.content-button {
  display: block;
  width: 100%;
  border: 1px solid #dfe5d9;
  border-radius: 12px;
  background: #fafbf6;
  padding: 10px 12px;
  font-family: inherit;
  text-align: left;
  cursor: pointer;
}

.content-button--active {
  border-color: #2d6a4f;
  background: #eef3e2;
}

.content-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.content-title {
  font-size: 13.5px;
  font-weight: 600;
  color: #294d39;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.content-meta {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-top: 6px;
}

.content-detail-title {
  margin: 0;
  font-size: 16px;
  font-weight: 600;
  color: #294d39;
}

.content-summary {
  margin: 10px 0 0;
  font-size: 13px;
  line-height: 1.65;
  color: #445c4e;
}

.content-body {
  margin: 8px 0 0;
  max-height: 300px;
  overflow: auto;
  white-space: pre-wrap;
  border: 1px solid #dfe5d9;
  border-radius: 12px;
  background: #fafbf6;
  padding: 14px;
  font-family: inherit;
  font-size: 13px;
  line-height: 1.75;
  color: #294d39;
}

.content-player {
  width: 100%;
  max-width: 640px;
  margin-top: 10px;
  border-radius: 14px;
  background: #14231b;
  aspect-ratio: 16 / 9;
}

.content-audio {
  width: 100%;
  max-width: 480px;
  margin-top: 10px;
}

.content-printable {
  display: inline-block;
  margin-top: 10px;
}

.tag--blue {
  background: #e3ecf5;
  color: #40618e;
}

.tag--violet {
  background: #ece6f4;
  color: #7d5ba6;
}

.tag--grey {
  background: #eef0e8;
  color: #6b7a6f;
}
</style>
