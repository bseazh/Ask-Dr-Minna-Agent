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
                <span class="article-cover" :style="cover(item) ? undefined : { background: 'linear-gradient(135deg, #dde9d5, #f0e9d8)' }">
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
.article-shell {
  min-height: 100dvh;
  background: #f6f4ec;
}

.parent-page {
  max-width: 760px;
  margin: 0 auto;
  padding: 24px 18px 48px;
  color: #294d39;
  font-family: 'Noto Serif SC', 'Songti SC', serif;
  box-sizing: border-box;
}

.page-head {
  margin-bottom: 18px;
}

.page-mark,
.reader-head .page-mark {
  margin: 0;
  font-family: 'Azeret Mono', ui-monospace, monospace;
  font-size: 11px;
  letter-spacing: 0.18em;
  text-transform: uppercase;
  color: #7d8b80;
}

.page-title {
  margin: 6px 0 0;
  font-size: 24px;
  color: #1b4332;
  font-weight: 700;
}

.page-sub {
  margin: 6px 0 0;
  font-size: 13px;
  line-height: 1.6;
  color: #6b7a6f;
}

/* ---- reading view ---- */
.reader-head {
  margin-bottom: 16px;
}

.reader-title {
  margin: 8px 0 0;
  font-size: 26px;
  line-height: 1.4;
  color: #1b4332;
  font-weight: 700;
}

.reader-summary {
  margin: 10px 0 0;
  font-size: 14px;
  line-height: 1.7;
  color: #6b7a6f;
}

.reader-cover {
  width: 100%;
  border-radius: 18px;
  display: block;
  margin-bottom: 16px;
}

.reader-body {
  border-top: 1px solid #e3ddc9;
  padding-top: 18px;
}

.reader-para {
  margin: 0 0 16px;
  font-size: 15px;
  line-height: 1.9;
  color: #2f4a3a;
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
  border: 1px solid #e3ddc9;
  border-radius: 18px;
  background: #fffdf7;
  padding: 0;
  overflow: hidden;
  font-family: inherit;
  text-align: left;
  cursor: pointer;
  transition: transform 120ms ease, box-shadow 120ms ease;
}

.article-card:hover {
  transform: translateY(-2px);
  box-shadow: 0 12px 26px rgba(27, 67, 50, 0.12);
}

.article-cover {
  position: relative;
  display: block;
  aspect-ratio: 16 / 9;
  overflow: hidden;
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
  color: #294d39;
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
  color: #1b4332;
  font-weight: 600;
}

.article-summary {
  display: block;
  margin-top: 5px;
  font-size: 12px;
  line-height: 1.6;
  color: #6b7a6f;
}

.article-read {
  display: inline-block;
  margin-top: 10px;
  border: 1px solid #cfe0cf;
  border-radius: 999px;
  background: #e7f2e4;
  color: #2f6b4c;
  font-size: 11.5px;
  padding: 3px 11px;
}

.ghost-button {
  border: 1px solid #3f7a5e;
  border-radius: 999px;
  background: transparent;
  color: #3f7a5e;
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
  background: #e4e9dd;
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
  color: #6b7a6f;
}

.empty-text {
  margin: 0;
  font-size: 13px;
  color: #6b7a6f;
}

@media (min-width: 560px) {
  .article-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}

@media (min-width: 900px) {
  .parent-page {
    max-width: 1080px;
    padding: 30px 32px 56px;
  }

  .article-grid {
    grid-template-columns: repeat(3, minmax(0, 1fr));
    gap: 16px;
  }

  /* The reading view stays on a comfortable single column. */
  .reader {
    max-width: 720px;
    margin: 0 auto;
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
