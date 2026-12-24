<script setup lang="ts">
// WP3b parent article reader (Q-3 图文页): one page serving both the article
// list (/parent/articles) and the reading view (/parent/articles/:id). Only
// approved+published articles ever reach this page — the backend 404s
// everything else, and the reader renders a gentle not-found state for those.
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import ParentHeader from '../../components/parent/ParentHeader.vue'
import {
  fetchParentArticle,
  fetchParentArticles,
  toMediaUrl,
  type ParentArticle,
} from '../../services/catalog'

type LoadState = 'loading' | 'ready' | 'error'

const { locale, t } = useI18n()
const route = useRoute()
const router = useRouter()
const zh = computed(() => locale.value.startsWith('zh'))

const articleId = computed(() => (typeof route.params.id === 'string' ? route.params.id : ''))

const state = ref<LoadState>('loading')
const list = ref<ParentArticle[]>([])
const article = ref<ParentArticle | null>(null)
const notFound = ref(false)

function title(item: ParentArticle | null): string {
  if (!item) return ''
  return zh.value ? item.title_zh || item.title_en : item.title_en || item.title_zh
}

function summary(item: ParentArticle | null): string {
  if (!item) return ''
  const text = zh.value ? item.summary_zh || item.summary_en : item.summary_en || item.summary_zh
  return text || ''
}

function cover(item: ParentArticle | null): string {
  return toMediaUrl(item?.cover_url ?? null)
}

/** body_zh paragraphs are separated by blank lines (backend contract). */
const paragraphs = computed<string[]>(() =>
  (article.value?.body_zh ?? '')
    .split(/\n\s*\n/)
    .map(p => p.trim())
    .filter(Boolean),
)

async function loadList(): Promise<void> {
  state.value = 'loading'
  try {
    list.value = (await fetchParentArticles()).articles
    state.value = 'ready'
  } catch {
    state.value = 'error'
  }
}

async function loadArticle(): Promise<void> {
  state.value = 'loading'
  notFound.value = false
  try {
    article.value = (await fetchParentArticle(articleId.value)).article
    state.value = 'ready'
  } catch {
    article.value = null
    notFound.value = true
    state.value = 'ready'
  }
}

function open(item: ParentArticle): void {
  void router.push(`/parent/articles/${item.id}`)
}

function backToList(): void {
  void router.push('/parent/articles')
}

onMounted(() => {
  if (articleId.value) void loadArticle()
  else void loadList()
})

watch(articleId, id => {
  if (id) void loadArticle()
  else void loadList()
})
</script>

<template>
  <div class="article-shell">
    <ParentHeader />
    <main class="parent-page">
      <!-- Reading view: /parent/articles/:id -->
      <template v-if="articleId">
        <div v-if="state === 'loading'" class="state-block" aria-busy="true">
          <div class="skeleton line-skeleton"></div>
          <div class="skeleton line-skeleton short"></div>
          <p class="state-text">{{ t('parent.articles.loading') }}</p>
        </div>

        <div v-else-if="notFound" class="state-block">
          <p class="state-text">{{ t('parent.articles.notFound') }}</p>
          <button type="button" class="ghost-button" @click="backToList">
            {{ t('parent.articles.backToList') }}
          </button>
        </div>

        <article v-else-if="article" class="reader" data-testid="article-reader">
          <header class="reader-head">
            <p class="page-mark">Ask Dr Minna</p>
            <h1 class="reader-title">{{ title(article) }}</h1>
            <p v-if="summary(article)" class="reader-summary">{{ summary(article) }}</p>
          </header>
          <img v-if="cover(article)" class="reader-cover" :src="cover(article)" alt="" loading="lazy">
          <div class="reader-body" data-testid="article-body">
            <p v-for="(para, index) in paragraphs" :key="index" class="reader-para">{{ para }}</p>
          </div>
          <button type="button" class="ghost-button back-button" @click="backToList">
            {{ t('parent.articles.backToList') }}
          </button>
        </article>
      </template>

      <!-- List view: /parent/articles -->
      <template v-else>
        <header class="page-head">
          <p class="page-mark">Ask Dr Minna</p>
          <h1 class="page-title">{{ t('parent.articles.title') }}</h1>
          <p class="page-sub">{{ t('parent.articles.pageSub') }}</p>
        </header>

        <div v-if="state === 'loading'" class="state-block" aria-busy="true">
          <div class="skeleton line-skeleton"></div>
          <div class="skeleton line-skeleton short"></div>
        </div>

        <div v-else-if="state === 'error'" class="state-block">
          <p class="state-text">{{ t('u.loadFailed') }}</p>
          <button type="button" class="ghost-button" @click="loadList">{{ t('u.retry') }}</button>
        </div>

        <template v-else>
          <p v-if="!list.length" class="empty-text">{{ t('parent.articles.empty') }}</p>
          <ul v-else class="article-grid" data-testid="article-list" :aria-label="t('parent.articles.sectionAria')">
            <li v-for="item in list" :key="item.id">
              <button type="button" class="article-card" @click="open(item)">
                <span class="article-cover" :class="{ 'article-cover--fallback': !cover(item) }">
                  <img v-if="cover(item)" :src="cover(item)" alt="" loading="lazy">
                  <span v-else class="article-cover-fallback">{{ title(item) }}</span>
                </span>
                <span class="article-body">
                  <span class="article-title">{{ title(item) }}</span>
                  <span v-if="summary(item)" class="article-summary">{{ summary(item) }}</span>
                  <span class="article-read">{{ t('parent.articles.readArticle') }}</span>
                </span>
              </button>
            </li>
          </ul>
        </template>
      </template>
    </main>
  </div>
</template>

<style scoped>
/* B12 modern 对齐（UI 对齐 07_WEBSITE）：颜色只引用 token（hex 闸：本页
   24 → 0，含模板内联渐变改 CSS 类）；标题桌面宋体衬线（d13/d15 惯例）；
   卡片 --radius-card/--shadow-card；AM8：页内 900px 断点并入壳 1280。
   功能不动：列表/阅读双视图、骨架屏、未发布 404 兜底。 */
.article-shell {
  min-height: 100dvh;
  background: var(--color-page);
}

.parent-page {
  max-width: 760px;
  margin: 0 auto;
  padding: 24px 18px 48px;
  color: var(--color-heading);
  font-family: var(--font-sans);
  box-sizing: border-box;
}

.page-head {
  margin-bottom: 18px;
}

.page-mark,
.reader-head .page-mark {
  margin: 0;
  font-size: 11px;
  letter-spacing: 0.18em;
  text-transform: uppercase;
  color: var(--color-muted-soft);
}

.page-title {
  margin: 6px 0 0;
  font-size: var(--text-title);
  color: var(--color-heading);
  font-weight: 600;
}

.page-sub {
  margin: 6px 0 0;
  font-size: var(--text-note);
  line-height: 1.6;
  color: var(--color-body);
}

/* ---- reading view ---- */
.reader-head {
  margin-bottom: 16px;
}

.reader-title {
  margin: 8px 0 0;
  font-size: 26px;
  line-height: 1.4;
  color: var(--color-heading);
  font-weight: 600;
}

.reader-summary {
  margin: 10px 0 0;
  font-size: 14px;
  line-height: 1.7;
  color: var(--color-body);
}

.reader-cover {
  width: 100%;
  border-radius: var(--radius-card);
  display: block;
  margin-bottom: 16px;
}

.reader-body {
  border-top: 1px solid var(--color-border);
  padding-top: 18px;
}

.reader-para {
  margin: 0 0 16px;
  font-size: 15px;
  line-height: 1.9;
  color: var(--color-body);
}

.back-button {
  margin-top: 8px;
}

/* ---- list view ---- */
.article-grid {
  list-style: none;
  margin: 0;
  padding: 0;
  display: grid;
  grid-template-columns: 1fr;
  gap: 12px;
}

.article-card {
  width: 100%;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-card);
  background: var(--color-card);
  box-shadow: var(--shadow-card);
  padding: 0;
  overflow: hidden;
  font-family: inherit;
  text-align: left;
  cursor: pointer;
  transition: transform 120ms ease, border-color 120ms ease;
}

.article-card:hover {
  transform: translateY(-2px);
  border-color: var(--color-primary);
}

.article-cover {
  position: relative;
  display: block;
  aspect-ratio: 16 / 9;
  overflow: hidden;
}

/* 无封面时的占位底：token 渐变（原模板内联 hex 改入 CSS，hex 闸归零）。 */
.article-cover--fallback {
  background: linear-gradient(135deg, var(--color-chip-bg), var(--color-note-bg));
}

.article-cover img {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  object-fit: cover;
  display: block;
}

.article-cover-fallback {
  position: absolute;
  inset: 0;
  display: grid;
  place-items: center;
  padding: 12px;
  text-align: center;
  color: var(--color-heading);
  font-size: 12.5px;
  line-height: 1.5;
  font-weight: 600;
}

.article-body {
  display: block;
  padding: 12px 14px 14px;
}

.article-title {
  display: block;
  font-size: 14.5px;
  line-height: 1.5;
  color: var(--color-heading);
  font-weight: 600;
}

.article-summary {
  display: block;
  margin-top: 5px;
  font-size: 12px;
  line-height: 1.6;
  color: var(--color-body);
}

.article-read {
  display: inline-block;
  margin-top: 10px;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-pill);
  background: var(--color-mint-panel);
  color: var(--color-primary);
  font-size: 11.5px;
  padding: 3px 11px;
}

/* 描边胶囊按参考惯例走主绿描边（d09/B4 语言）。 */
.ghost-button {
  border: 1px solid var(--color-primary);
  border-radius: var(--radius-pill);
  background: transparent;
  color: var(--color-primary);
  font-family: inherit;
  font-size: 13px;
  padding: 7px 16px;
  cursor: pointer;
}

.state-block {
  padding: 24px 0;
  text-align: center;
}

.skeleton {
  border-radius: 12px;
  background: var(--color-border);
  animation: pulse 1.4s ease-in-out infinite;
}

.line-skeleton {
  height: 14px;
  margin: 8px auto;
  width: 70%;
}

.line-skeleton.short {
  width: 45%;
}

.state-text {
  margin: 14px 0;
  font-size: 13px;
  line-height: 1.6;
  color: var(--color-body);
}

.empty-text {
  margin: 0;
  font-size: 13px;
  color: var(--color-body);
}

/* AM8 sweep：页内 900px 查询并入壳的 1280/1279 —— 900–1279（汉堡头
   窗口）渲染与手机一致的单列版式；桌面宽栏/衬线标题只属于 ≥1280，
   列表走双列卡栅（参考卡片语言），阅读视图保持舒适单列。 */
@media (min-width: 1280px) {
  .parent-page {
    max-width: 1080px;
    padding: 30px 32px 56px;
  }

  /* The reading view stays on a comfortable single column. */
  .reader {
    max-width: 720px;
    margin: 0 auto;
  }

  .article-grid {
    grid-template-columns: 1fr 1fr;
    gap: 16px;
  }

  .page-title,
  .reader-title {
    font-family: var(--font-serif);
    font-weight: 700;
  }

  .page-title {
    font-size: 34px;
  }
}

@keyframes pulse {
  0%,
  100% {
    opacity: 1;
  }
  50% {
    opacity: 0.55;
  }
}
</style>
