<script setup lang="ts">
// Knowledge review backoffice (Spec 03 D-3 separation of duties). Rendered
// inside the Wave 6 AdminLayout shell via the /admin parent route. Reviewers
// see the pending queue, read the extracted preview, then approve / reject /
// unpublish with the full decision history per version.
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

const { t } = useI18n()

const DECISIONS = ['approved', 'rejected', 'unpublished'] as const
type Decision = (typeof DECISIONS)[number]

// --- review workspace state ---
const pending = ref<KnowledgeVersionRow[]>([])
const loadingQueue = ref(false)
const queueError = ref('')
const preview = ref<KnowledgePreview | null>(null)
const comment = ref('')
const acting = ref(false)
const actionMessage = ref('')
const actionError = ref('')
const whitelist = ref<string[]>([])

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
    const result = await reviewVersion(preview.value.version_id, decision, comment.value.trim())
    actionMessage.value = t('admin.review.decidedMsg', {
      decision: decisionLabel(decision),
      status: result.publish_status,
      extra: result.ov_delete_queued ? t('admin.review.ovDeleteQueued') : '',
    })
    comment.value = ''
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
    </div>
</template>

<style scoped>
.review-page {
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

.tag--green {
  background: #e6efe4;
  color: #3d6b4f;
}

.tag--amber {
  background: #f4ead6;
  color: #92641c;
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
  .review-columns {
    grid-template-columns: 1fr;
  }
}
</style>
