<script setup lang="ts">
// WP3b article backoffice (Q-3 图文页): create and edit the long-form parent
// articles. Every save re-enters the pending-review queue — parents see the
// article again only after a reviewer approves the new version. Rendering
// conventions mirror the other workbench pages (KPI cards + two columns).
import { computed, onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import {
  createArticle,
  fetchAdminArticles,
  reviewCatalogItem,
  updateArticle,
  type AdminArticleEntry,
} from '../../services/adminCatalog'
import type { AdminApiError } from '../../services/adminKnowledge'

const { t } = useI18n()

const articles = ref<AdminArticleEntry[]>([])
const loading = ref(false)
const loadError = ref('')
const filter = ref<'all' | 'pending_review' | 'approved'>('all')

// Editor state; editingId='' means a fresh draft.
const editingId = ref('')
const editTitle = ref('')
const editTitleEn = ref('')
const editSummary = ref('')
const editSummaryEn = ref('')
const editBody = ref('')
const saving = ref(false)
const saveMessage = ref('')
const saveError = ref('')

const visibleArticles = computed(() => {
  if (filter.value === 'all') return articles.value
  return articles.value.filter(item => (item.review_status ?? 'approved') === filter.value)
})

const pendingCount = computed(
  () => articles.value.filter(item => (item.review_status ?? 'approved') === 'pending_review').length,
)
const publishedCount = computed(
  () => articles.value.filter(item => (item.review_status ?? 'approved') === 'approved').length,
)

onMounted(() => {
  void refresh()
})

async function refresh(): Promise<void> {
  loading.value = true
  loadError.value = ''
  try {
    articles.value = (await fetchAdminArticles()).items
  } catch (error) {
    loadError.value = t('admin.articles.errSave', { msg: (error as AdminApiError).message })
  } finally {
    loading.value = false
  }
}

function startNew(): void {
  editingId.value = ''
  editTitle.value = ''
  editTitleEn.value = ''
  editSummary.value = ''
  editSummaryEn.value = ''
  editBody.value = ''
  saveMessage.value = ''
  saveError.value = ''
}

function startEdit(item: AdminArticleEntry): void {
  editingId.value = item.id
  editTitle.value = item.title_zh || ''
  editTitleEn.value = item.title_en || ''
  editSummary.value = item.summary_zh || ''
  editSummaryEn.value = item.summary_en || ''
  editBody.value = item.body_zh || ''
  saveMessage.value = ''
  saveError.value = ''
}

const canSave = computed(() => Boolean(editTitle.value.trim() && editBody.value.trim()))

async function save(): Promise<void> {
  if (!canSave.value || saving.value) return
  saving.value = true
  saveMessage.value = ''
  saveError.value = ''
  try {
    const payload = {
      titleZh: editTitle.value.trim(),
      titleEn: editTitleEn.value.trim(),
      summaryZh: editSummary.value.trim(),
      summaryEn: editSummaryEn.value.trim(),
      bodyZh: editBody.value,
    }
    if (editingId.value) {
      await updateArticle(editingId.value, payload)
    } else {
      const created = await createArticle(payload)
      editingId.value = created.item.id
    }
    saveMessage.value = t('admin.articles.savedMsg')
    await refresh()
  } catch (error) {
    const apiError = error as AdminApiError
    saveError.value =
      apiError.code === 'ARTICLE_BODY_REQUIRED'
        ? t('admin.articles.errBodyRequired')
        : t('admin.articles.errSave', { msg: apiError.message })
  } finally {
    saving.value = false
  }
}

/** Quick-approve straight from the list row (reviewer/ops roles only). */
async function quickApprove(item: AdminArticleEntry): Promise<void> {
  try {
    await reviewCatalogItem(item.id, 'approved', '')
    await refresh()
  } catch (error) {
    loadError.value = t('admin.contentReview.errDecide', { msg: (error as AdminApiError).message })
  }
}

function statusTone(item: AdminArticleEntry): string {
  const status = item.review_status ?? 'approved'
  return status === 'approved' ? 'green' : status === 'pending_review' ? 'amber' : 'red'
}

const STATUS_LABEL_KEYS: Record<string, string> = {
  approved: 'admin.status.published',
  pending_review: 'admin.status.pendingReview',
  rejected: 'admin.status.rejected',
}

function statusText(item: AdminArticleEntry): string {
  const status = item.review_status ?? 'approved'
  const key = STATUS_LABEL_KEYS[status]
  return key ? t(key) : status
}
</script>

<template>
  <div class="articles-page">
    <section class="kpi-row">
      <article class="kpi-card">
        <span class="kpi-value">{{ articles.length }}</span>
        <span class="kpi-label">{{ t('admin.articles.kpiTotal') }}</span>
      </article>
      <article class="kpi-card kpi-card--amber">
        <span class="kpi-value">{{ pendingCount }}</span>
        <span class="kpi-label">{{ t('admin.articles.kpiPending') }}</span>
      </article>
      <article class="kpi-card kpi-card--green">
        <span class="kpi-value">{{ publishedCount }}</span>
        <span class="kpi-label">{{ t('admin.articles.kpiPublished') }}</span>
      </article>
    </section>

    <div class="articles-columns">
      <!-- List -->
      <section class="panel">
        <div class="panel-head">
          <h2 class="panel-title">{{ t('admin.articles.listTitle') }}</h2>
          <div class="panel-actions">
            <select v-model="filter" class="filter-select" data-testid="article-filter">
              <option value="all">{{ t('admin.uploadCenter.filter_all') }}</option>
              <option value="pending_review">{{ t('admin.status.pendingReview') }}</option>
              <option value="approved">{{ t('admin.status.published') }}</option>
            </select>
            <button type="button" class="primary-button" data-testid="article-new" @click="startNew">
              {{ t('admin.articles.newAction') }}
            </button>
          </div>
        </div>

        <p v-if="loadError" class="warn-line">{{ loadError }}</p>
        <p v-if="loading" class="muted-line">{{ t('u.loading') }}</p>
        <p v-else-if="!visibleArticles.length" class="muted-line">{{ t('admin.articles.listEmpty') }}</p>

        <ul v-else class="article-list">
          <li v-for="item in visibleArticles" :key="item.id" class="article-row">
            <button type="button" class="article-open" @click="startEdit(item)">
              <span class="article-row-title">{{ item.title_zh || item.title_en || item.id }}</span>
              <span class="article-row-meta">
                <span class="tag" :class="`tag--${statusTone(item)}`" :data-testid="`article-status-${item.id}`">
                  {{ statusText(item) }}
                </span>
                <span v-if="item.self_review" class="tag tag--grey">{{ t('admin.status.selfReview') }}</span>
                <span class="mono">{{ item.id }}</span>
              </span>
            </button>
            <button
              v-if="(item.review_status ?? 'approved') !== 'approved'"
              type="button"
              class="chip-button"
              :data-testid="`article-approve-${item.id}`"
              @click="quickApprove(item)"
            >
              {{ t('admin.contentReview.decideApproved') }}
            </button>
          </li>
        </ul>
      </section>

      <!-- Editor -->
      <section class="panel" data-testid="article-editor">
        <h2 class="panel-title">
          {{ editingId ? t('admin.articles.editAction') : t('admin.articles.newAction') }}
        </h2>
        <p class="panel-sub">{{ t('admin.articles.saveHint') }}</p>

        <div class="editor-grid">
          <label class="field">
            <span class="field-label">{{ t('admin.articles.titleLabel') }}</span>
            <input v-model="editTitle" type="text" class="field-input" data-testid="article-title" />
          </label>
          <label class="field">
            <span class="field-label">{{ t('admin.articles.titleEnLabel') }}</span>
            <input v-model="editTitleEn" type="text" class="field-input" />
          </label>
          <label class="field">
            <span class="field-label">{{ t('admin.articles.summaryLabel') }}</span>
            <input v-model="editSummary" type="text" class="field-input" />
          </label>
          <label class="field">
            <span class="field-label">{{ t('admin.articles.summaryEnLabel') }}</span>
            <input v-model="editSummaryEn" type="text" class="field-input" />
          </label>
          <label class="field field--full">
            <span class="field-label">{{ t('admin.articles.bodyLabel') }}</span>
            <textarea
              v-model="editBody"
              rows="14"
              class="field-input body-input"
              :placeholder="t('admin.articles.bodyPlaceholder')"
              data-testid="article-body"
            ></textarea>
          </label>
        </div>

        <div class="action-row">
          <button type="button" class="primary-button" :disabled="!canSave || saving" data-testid="article-save" @click="save">
            {{ t('admin.articles.saveAction') }}
          </button>
          <span v-if="!editBody.trim()" class="muted-line">{{ t('admin.articles.errBodyRequired') }}</span>
        </div>

        <p v-if="saveMessage" class="ok-line">{{ saveMessage }}</p>
        <p v-if="saveError" class="warn-line">{{ saveError }}</p>
      </section>
    </div>
  </div>
</template>

<style scoped>
.articles-page {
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

.kpi-card--green::before {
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

.articles-columns {
  display: grid;
  grid-template-columns: minmax(280px, 380px) minmax(0, 1fr);
  gap: 18px;
  align-items: start;
}

.panel {
  border: 1px solid var(--color-admin-border);
  border-radius: 16px;
  background: var(--color-admin-surface);
  padding: 20px 22px;
}

.panel-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
}

.panel-title {
  margin: 0;
  font-size: 15px;
  font-weight: 600;
  color: var(--color-admin-heading);
}

.panel-sub {
  margin: 4px 0 14px;
  font-size: 12.5px;
  color: var(--color-admin-text-secondary);
}

.panel-actions {
  display: flex;
  align-items: center;
  gap: 8px;
}

.filter-select {
  border: 1px solid var(--color-admin-border);
  border-radius: 10px;
  background: var(--color-admin-surface-soft);
  padding: 7px 10px;
  font-family: inherit;
  font-size: 12.5px;
  color: var(--color-admin-heading);
}

.article-list {
  list-style: none;
  margin: 12px 0 0;
  padding: 0;
  display: grid;
  gap: 8px;
}

.article-row {
  display: flex;
  align-items: center;
  gap: 8px;
}

.article-open {
  flex: 1;
  min-width: 0;
  border: 1px solid var(--color-admin-border);
  border-radius: 12px;
  background: var(--color-admin-surface-soft);
  padding: 10px 12px;
  font-family: inherit;
  text-align: left;
  cursor: pointer;
}

.article-open:hover {
  border-color: var(--color-success);
}

.article-row-title {
  display: block;
  font-size: 13.5px;
  font-weight: 600;
  color: var(--color-admin-heading);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.article-row-meta {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-top: 6px;
}

.editor-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 12px;
}

.field {
  display: block;
}

.field--full {
  grid-column: 1 / -1;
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

.body-input {
  resize: vertical;
  line-height: 1.7;
}

.action-row {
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
  opacity: 0.5;
  cursor: default;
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
}

.chip-button:hover {
  border-color: var(--color-success);
}

.tag {
  display: inline-block;
  border-radius: 999px;
  padding: 2px 10px;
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

.tag--grey {
  background: var(--color-admin-grey-bg);
  color: var(--color-admin-text-secondary);
}

.mono {
  font-family: 'Azeret Mono', ui-monospace, monospace;
  font-size: 10.5px;
  color: var(--color-admin-text-muted);
}

.warn-line {
  margin: 10px 0 0;
  font-size: 12.5px;
  color: var(--color-admin-danger);
}

.muted-line {
  margin: 10px 0 0;
  font-size: 12.5px;
  color: var(--color-admin-text-muted);
}

.ok-line {
  margin: 10px 0 0;
  font-size: 12.5px;
  color: var(--color-admin-ok);
}

@media (max-width: 1100px) {
  .articles-columns,
  .editor-grid {
    grid-template-columns: 1fr;
  }
}
</style>
