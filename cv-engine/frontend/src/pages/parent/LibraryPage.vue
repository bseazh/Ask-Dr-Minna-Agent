<script setup lang="ts">
// Parent video course library (Spec 16 M-C2): a commercial-grade course page —
// a horizontal pill rail for the eight fixed categories (icon + course count),
// a large 16:9 theatre player on top (HD cover poster, controls, playsinline),
// a course-card grid below (3 columns on desktop, 1-2 on mobile, dark duration
// corner badge, hover play layer, deep-green "now playing" border), and Dr
// Minna's post-video invitation card. Browsing never touches the face-to-face
// allowance. cover_url / summary_zh arrive with the backend's rich-media seed;
// the page renders a graceful cream fallback until they land.
import { computed, nextTick, onMounted, ref } from 'vue'
import ParentHeader from '../../components/parent/ParentHeader.vue'
import { useRoute, useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import {
  fetchHomeCatalog,
  fetchParentArticles,
  fetchPlayUrl,
  formatDuration,
  toMediaUrl,
  type CatalogItem,
  type HomeCatalog,
  type ParentArticle,
} from '../../services/catalog'

type LoadState = 'loading' | 'ready' | 'error'

const { locale, t } = useI18n()
const router = useRouter()
const route = useRoute()
const zh = computed(() => locale.value.startsWith('zh'))

const state = ref<LoadState>('loading')
const catalog = ref<HomeCatalog | null>(null)
const articles = ref<ParentArticle[]>([])
const activeCategory = ref('')
const playingId = ref('')
const playerUrl = ref('')
const playerLoading = ref(false)
const playerError = ref('')
const guideOpen = ref(false)
const selectedId = ref('')

// Linear icon paths per category code — same icon set as the home page cards
// (keys mirror the backend VIDEO_CATEGORY_ORDER).
const CATEGORY_ICONS: Record<string, string[]> = {
  emotion_behavior: ['M12 20.5 4.8 13a4.7 4.7 0 0 1 7.2-6l.5.5.5-.5a4.7 4.7 0 0 1 7.2 6Z'],
  adhd_attention: ['M12 4a8 8 0 1 1 0 16 8 8 0 0 1 0-16Z', 'M12 8.6a3.4 3.4 0 1 1 0 6.8 3.4 3.4 0 0 1 0-6.8Z'],
  autism_spectrum: ['M4 18.5a8 8 0 0 1 16 0', 'M7.6 18.5a4.4 4.4 0 0 1 8.8 0', 'M11 18.5a1 1 0 0 1 2 0'],
  learning_difficulty: ['M12 6.8C10.1 5.3 7.6 4.7 4.5 4.7v13c3.1 0 5.6.6 7.5 2.1 1.9-1.5 4.4-2.1 7.5-2.1v-13c-3.1 0-5.6.6-7.5 2.1Z', 'M12 6.8v13'],
  screens_games: ['M4 5h16v11H4V5Z', 'M9 20h6M12 16v4', 'M8.5 10.5h3M10 9v3'],
  family_relation: ['M8.6 7.4a2.5 2.5 0 1 1-5 0 2.5 2.5 0 0 1 5 0Z', 'M2.6 18.8c.5-3 2.7-4.7 6-4.7s5.5 1.7 6 4.7', 'M17.7 11.3a1.9 1.9 0 1 1-3.8 0 1.9 1.9 0 0 1 3.8 0Z', 'M14.6 18.8c.3-1.9 1.6-3 3.5-3 1.3 0 2.3.5 2.9 1.3'],
  school_issues: ['M12 5 2.5 9.3 12 13.6l9.5-4.3L12 5Z', 'M6.5 11.4v3.8c0 1.3 2.5 2.5 5.5 2.5s5.5-1.2 5.5-2.5v-3.8', 'M21.5 9.3v4.5'],
  adolescence: ['M4 19l5.3-5.6 3.4 3.4L19 10.6', 'M14.8 10h4.4v4.5'],
}
const FALLBACK_ICON = ['M12 4a8 8 0 1 1 0 16 8 8 0 0 1 0-16Z']

function categoryIconPaths(code: string): string[] {
  return CATEGORY_ICONS[code] ?? FALLBACK_ICON
}

interface CategoryEntry {
  code: string
  label: string
  count: number
}

const categories = computed<CategoryEntry[]>(() => {
  const items = catalog.value?.video_library ?? []
  const order = catalog.value?.video_category_order ?? []
  const seen = new Set<string>()
  const list: CategoryEntry[] = []
  for (const code of [...order, ...items.map(item => item.category_code)]) {
    if (!code || seen.has(code)) continue
    const sample = items.find(candidate => candidate.category_code === code)
    if (sample) {
      seen.add(code)
      list.push({
        code,
        label: sample.category_label_zh || code,
        count: items.filter(item => item.category_code === code).length,
      })
    }
  }
  return list
})

const currentItems = computed<CatalogItem[]>(() =>
  (catalog.value?.video_library ?? []).filter(item => item.category_code === activeCategory.value),
)

const selected = computed<CatalogItem | null>(() =>
  currentItems.value.find(item => item.id === selectedId.value) ?? currentItems.value[0] ?? null,
)

function itemTitle(item: CatalogItem | null): string {
  if (!item) return ''
  return zh.value ? item.title_zh || item.title_en : item.title_en || item.title_zh
}

function itemSummary(item: CatalogItem | null): string {
  if (!item) return ''
  const summary = zh.value ? item.summary_zh || item.summary_en : item.summary_en || item.summary_zh
  return summary || ''
}

// Covers arrive as root-relative media paths; toMediaUrl adds the
// /business-api proxy prefix so the poster never 404s on the public site.
function itemCover(item: CatalogItem | null): string {
  return toMediaUrl(item?.cover_url ?? null)
}

// WP3b: approved articles surface as a side entry below the course grid; the
// fetch is best-effort so an articles outage never blocks the video library.
function articleTitle(item: ParentArticle): string {
  return zh.value ? item.title_zh || item.title_en : item.title_en || item.title_zh
}

function articleSummary(item: ParentArticle): string {
  const text = zh.value ? item.summary_zh || item.summary_en : item.summary_en || item.summary_zh
  return text || ''
}

function articleCover(item: ParentArticle): string {
  return toMediaUrl(item.cover_url ?? null)
}

async function loadArticles(): Promise<void> {
  try {
    articles.value = (await fetchParentArticles()).articles
  } catch {
    articles.value = []
  }
}

async function load(): Promise<void> {
  state.value = 'loading'
  try {
    catalog.value = await fetchHomeCatalog()
    const requested = typeof route.query.category === 'string' ? route.query.category : ''
    const codes = categories.value.map(category => category.code)
    activeCategory.value = codes.includes(requested) ? requested : codes[0] ?? ''
    state.value = 'ready'
  } catch {
    state.value = 'error'
  }
}

function selectCategory(code: string): void {
  if (activeCategory.value === code) return
  activeCategory.value = code
  guideOpen.value = false
  stopPlayback()
}

function stopPlayback(): void {
  playingId.value = ''
  playerUrl.value = ''
  playerError.value = ''
  playerLoading.value = false
}

// Prototype P1: selecting a card starts playback immediately - the element
// mounts with autoplay and we also nudge play() once the signed URL lands.
async function play(item: CatalogItem): Promise<void> {
  if (playerLoading.value) return
  guideOpen.value = false
  selectedId.value = item.id
  playingId.value = item.id
  playerUrl.value = ''
  playerError.value = ''
  playerLoading.value = true
  try {
    const link = await fetchPlayUrl(item.id)
    playerUrl.value = toMediaUrl(link.play_url)
    if (!playerUrl.value) {
      playerError.value = t('parent.library.notReady')
    } else {
      await nextTick()
      const video = document.querySelector<HTMLVideoElement>('video.theater-player')
      await video?.play().catch(() => {})
    }
  } catch {
    playerError.value = t('parent.library.linkFailed')
  } finally {
    playerLoading.value = false
  }
}

// Prototype closing line after a video ends: invite the parent to talk or
// keep browsing the same category (wording approved verbatim by Dr Minna).
function onPlayerEnded(): void {
  guideOpen.value = true
}

function guideStay(): void {
  guideOpen.value = false
  stopPlayback()
}

function guideTalk(): void {
  void router.push('/parent/voice')
}

function guideHome(): void {
  void router.push('/parent')
}

function openArticle(item: ParentArticle): void {
  void router.push(`/parent/articles/${item.id}`)
}

function askAboutCourse(): void {
  const title = itemTitle(selected.value)
  const question = title ? `${title} — ${t('parent.library.askAboutCourse')}` : t('parent.library.askAboutCourse')
  void router.push({ path: '/parent/chat', query: { q: question } })
}

onMounted(() => {
  void load()
  void loadArticles()
})
</script>

<template>
  <div class="library-shell">
    <ParentHeader />
    <main class="parent-page">
      <header class="page-head">
        <p class="page-mark">Ask Dr Minna</p>
        <h1 class="page-title">{{ t('parent.library.title') }}</h1>
        <p class="page-sub">{{ t('parent.library.pageSub') }}</p>
      </header>

      <div v-if="state === 'loading'" class="state-block" aria-busy="true">
        <div class="skeleton line-skeleton"></div>
        <div class="skeleton line-skeleton short"></div>
        <p class="state-text">{{ t('parent.library.preparing') }}</p>
      </div>

      <div v-else-if="state === 'error'" class="state-block">
        <p class="state-text">{{ t('u.loadFailed') }}</p>
        <button type="button" class="ghost-button" @click="load">{{ t('u.retry') }}</button>
      </div>

      <template v-else-if="catalog">
        <!-- Spec 16 M-C2: horizontal category pill rail with icon + count. -->
        <nav class="cat-rail" :aria-label="t('parent.library.catAria')">
          <button
            v-for="category in categories"
            :key="category.code"
            type="button"
            class="cat-pill"
            :class="{ active: category.code === activeCategory }"
            @click="selectCategory(category.code)"
          >
            <svg class="cat-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
              <path v-for="(d, i) in categoryIconPaths(category.code)" :key="i" :d="d" />
            </svg>
            <span class="cat-label">{{ category.label }}</span>
            <span class="cat-count">{{ category.count }}</span>
          </button>
        </nav>

        <p v-if="currentItems.length === 0" class="empty-text">
          {{ t('parent.library.catEmpty') }}
        </p>

        <template v-else>
          <!-- Theatre player: 16:9 rounded card with HD cover poster. -->
          <section class="theater" data-testid="library-theater">
            <div class="theater-screen">
              <img
                v-if="itemCover(selected) && playingId !== selected?.id"
                class="theater-poster"
                :src="itemCover(selected)"
                alt=""
                aria-hidden="true"
              >
              <div v-if="!playingId && !playerLoading && !itemCover(selected)" class="theater-cover-fallback" aria-hidden="true">
                <span class="theater-cover-title">{{ itemTitle(selected) }}</span>
              </div>
              <video
                v-if="playingId === selected?.id && playerUrl"
                :key="playerUrl"
                class="theater-player"
                :src="playerUrl"
                :poster="itemCover(selected) || undefined"
                controls
                autoplay
                playsinline
                preload="metadata"
                @ended="onPlayerEnded"
              ></video>
              <button
                v-if="!playingId && !playerLoading"
                type="button"
                class="theater-play"
                :aria-label="t('parent.library.play')"
                @click="selected && play(selected)"
              >
                <svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
                  <path d="M8.5 5.5 18 12l-9.5 6.5Z" />
                </svg>
              </button>
              <p v-if="playingId === selected?.id && playerLoading" class="theater-note">
                {{ t('parent.library.gettingLink') }}
              </p>
              <p v-if="playingId === selected?.id && playerError" class="theater-note error">
                {{ playerError }}
                <button type="button" class="inline-retry" @click="selected && play(selected)">{{ t('u.retry') }}</button>
              </p>
            </div>

            <div class="theater-meta">
              <div class="theater-meta-head">
                <h2 class="theater-title">{{ itemTitle(selected) }}</h2>
                <span class="theater-duration">{{ formatDuration(selected?.duration_sec ?? 0) }}</span>
              </div>
              <span v-if="selected" class="theater-tag">{{ selected.category_label_zh }}</span>
              <p v-if="itemSummary(selected)" class="theater-summary">{{ itemSummary(selected) }}</p>
              <p v-else class="theater-summary theater-summary--empty">{{ t('parent.library.summaryPending') }}</p>
              <button type="button" class="ask-button" @click="askAboutCourse">
                {{ t('parent.library.askButton') }}
              </button>
            </div>
          </section>

          <!-- Course card grid: 3 columns on desktop, 1-2 on mobile. -->
          <ul class="card-grid" data-testid="library-grid">
            <li v-for="item in currentItems" :key="item.id">
              <button
                type="button"
                class="course-card"
                :class="{ 'course-card--playing': playingId === item.id }"
                @click="play(item)"
              >
                <span class="course-cover" :style="itemCover(item) ? undefined : { background: 'linear-gradient(135deg, #dde9d5, #f0e9d8)' }">
                  <img v-if="itemCover(item)" class="course-cover-img" :src="itemCover(item)" alt="" loading="lazy">
                  <span v-else class="course-cover-fallback">{{ itemTitle(item) }}</span>
                  <span class="course-duration">{{ formatDuration(item.duration_sec) }}</span>
                  <span class="course-hover" aria-hidden="true">
                    <svg viewBox="0 0 24 24" fill="currentColor">
                      <path d="M8.5 5.5 18 12l-9.5 6.5Z" />
                    </svg>
                  </span>
                </span>
                <span class="course-body">
                  <span class="course-title">{{ itemTitle(item) }}</span>
                  <span v-if="itemSummary(item)" class="course-summary">{{ itemSummary(item) }}</span>
                </span>
              </button>
            </li>
          </ul>
        </template>

        <!-- Dr Minna's post-video invitation (prototype P1, verbatim copy). -->
        <div v-if="guideOpen" class="guide-card" role="dialog" aria-labelledby="guide-title">
          <p id="guide-title" class="guide-copy">{{ t('parent.library.guideCopy') }}</p>
          <div class="guide-actions">
            <button type="button" class="guide-button guide-button--primary" @click="guideStay">
              {{ t('parent.library.guideSameCategory') }}
            </button>
            <button type="button" class="guide-button" @click="guideTalk">
              {{ t('parent.library.guideTalk') }}
            </button>
            <button type="button" class="guide-button guide-button--ghost" @click="guideHome">
              {{ t('parent.library.guideHome') }}
            </button>
          </div>
        </div>

        <!-- WP3b: approved article cards, below the course grid. -->
        <section v-if="articles.length" class="article-section" data-testid="library-articles" :aria-label="t('parent.articles.sectionAria')">
          <h2 class="article-section-title">{{ t('parent.articles.title') }}</h2>
          <ul class="article-strip">
            <li v-for="item in articles.slice(0, 6)" :key="item.id">
              <button type="button" class="article-card" @click="openArticle(item)">
                <span class="article-thumb" :style="articleCover(item) ? undefined : { background: 'linear-gradient(135deg, #dde9d5, #f0e9d8)' }">
                  <img v-if="articleCover(item)" :src="articleCover(item)" alt="" loading="lazy">
                  <span v-else class="article-thumb-fallback">{{ articleTitle(item) }}</span>
                </span>
                <span class="article-copy">
                  <span class="article-card-title">{{ articleTitle(item) }}</span>
                  <span v-if="articleSummary(item)" class="article-card-summary">{{ articleSummary(item) }}</span>
                  <span class="article-read">{{ t('parent.articles.readArticle') }}</span>
                </span>
              </button>
            </li>
          </ul>
        </section>
      </template>
    </main>
  </div>
</template>

<style scoped>
.library-shell {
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

.page-mark {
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

/* Category rail: pills on one row, scrollable when narrow. */
.cat-rail {
  display: flex;
  gap: 8px;
  overflow-x: auto;
  padding: 2px 2px 10px;
  scrollbar-width: thin;
}

.cat-pill {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  flex: none;
  border: 1px solid #dfe5d9;
  border-radius: 999px;
  background: #fffdf7;
  color: #445c4e;
  font-family: inherit;
  font-size: 13px;
  padding: 8px 14px;
  cursor: pointer;
  white-space: nowrap;
}

.cat-pill.active {
  background: #1b4332;
  border-color: #1b4332;
  color: #f6f4ec;
}

.cat-icon {
  width: 16px;
  height: 16px;
  color: #3f7a5e;
  flex: none;
}

.cat-pill.active .cat-icon {
  color: #dcebdd;
}

.cat-count {
  font-family: 'Azeret Mono', ui-monospace, monospace;
  font-size: 11px;
  color: #7d8b80;
  background: #f1efe3;
  border-radius: 999px;
  padding: 1px 7px;
}

.cat-pill.active .cat-count {
  background: rgba(246, 244, 236, 0.2);
  color: #dcebdd;
}

/* Theatre player card. */
.theater {
  border: 1px solid #e3ddc9;
  border-radius: 22px;
  background: #fffdf7;
  overflow: hidden;
  box-shadow: 0 14px 34px rgba(27, 67, 50, 0.1);
}

.theater-screen {
  position: relative;
  aspect-ratio: 16 / 9;
  background: #1f2d24;
}

.theater-poster,
.theater-player {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  object-fit: cover;
  display: block;
}

.theater-cover-fallback {
  position: absolute;
  inset: 0;
  display: grid;
  place-items: center;
  background: linear-gradient(135deg, #294d39, #3f7a5e);
  padding: 24px;
  text-align: center;
}

.theater-cover-title {
  color: #f6f4ec;
  font-size: 18px;
  line-height: 1.5;
  font-weight: 600;
}

.theater-play {
  position: absolute;
  left: 50%;
  top: 50%;
  transform: translate(-50%, -50%);
  width: 64px;
  height: 64px;
  border: none;
  border-radius: 50%;
  background: rgba(255, 253, 247, 0.92);
  color: #1b4332;
  display: grid;
  place-items: center;
  cursor: pointer;
  box-shadow: 0 10px 26px rgba(27, 67, 50, 0.35);
}

.theater-play svg {
  width: 28px;
  height: 28px;
  margin-left: 3px;
}

.theater-play:active {
  background: #dcebdd;
}

.theater-note {
  position: absolute;
  left: 0;
  right: 0;
  bottom: 0;
  margin: 0;
  padding: 10px 14px;
  background: rgba(31, 45, 36, 0.72);
  color: #f6f4ec;
  font-size: 12.5px;
}

.theater-note.error {
  background: rgba(96, 44, 24, 0.78);
}

.inline-retry {
  border: none;
  background: transparent;
  font-family: inherit;
  font-size: 12px;
  color: #f2dcae;
  text-decoration: underline;
  text-underline-offset: 3px;
  cursor: pointer;
}

.theater-meta {
  padding: 16px 18px 18px;
}

.theater-meta-head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 12px;
}

.theater-title {
  margin: 0;
  font-size: 19px;
  line-height: 1.45;
  color: #1b4332;
  font-weight: 700;
}

.theater-duration {
  flex: none;
  font-family: 'Azeret Mono', ui-monospace, monospace;
  font-size: 12.5px;
  color: #6b7a6f;
}

.theater-tag {
  display: inline-block;
  margin-top: 8px;
  border: 1px solid #cfe0cf;
  border-radius: 999px;
  background: #e7f2e4;
  color: #2f6b4c;
  font-size: 11.5px;
  padding: 3px 11px;
}

.theater-summary {
  margin: 10px 0 0;
  font-size: 13.5px;
  line-height: 1.75;
  color: #445c4e;
}

.theater-summary--empty {
  color: #93a096;
}

.ask-button {
  margin-top: 14px;
  width: 100%;
  border: none;
  border-radius: 999px;
  background: #294d39;
  color: #f6f4ec;
  font-family: inherit;
  font-size: 13.5px;
  font-weight: 600;
  padding: 12px 16px;
  cursor: pointer;
}

.ask-button:active {
  background: #1b4332;
}

/* Course card grid. */
.card-grid {
  list-style: none;
  margin: 18px 0 0;
  padding: 0;
  display: grid;
  grid-template-columns: 1fr;
  gap: 12px;
}

.course-card {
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

.course-card:hover {
  transform: translateY(-2px);
  box-shadow: 0 12px 26px rgba(27, 67, 50, 0.12);
}

.course-card--playing {
  border: 2px solid #294d39;
  box-shadow: 0 12px 26px rgba(27, 67, 50, 0.16);
}

.course-cover {
  position: relative;
  display: block;
  aspect-ratio: 16 / 9;
  overflow: hidden;
}

.course-cover-img {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  object-fit: cover;
  display: block;
}

.course-cover-fallback {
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

.course-duration {
  position: absolute;
  right: 8px;
  bottom: 8px;
  border-radius: 8px;
  background: rgba(15, 26, 20, 0.66);
  color: #f6f4ec;
  font-family: 'Azeret Mono', ui-monospace, monospace;
  font-size: 10.5px;
  padding: 3px 7px;
}

.course-hover {
  position: absolute;
  inset: 0;
  display: grid;
  place-items: center;
  background: rgba(27, 43, 34, 0.28);
  color: #fffdf7;
  opacity: 0;
  transition: opacity 120ms ease;
}

.course-hover svg {
  width: 34px;
  height: 34px;
  background: rgba(255, 253, 247, 0.9);
  color: #1b4332;
  border-radius: 50%;
  padding: 8px;
  box-sizing: content-box;
}

.course-card:hover .course-hover {
  opacity: 1;
}

.course-body {
  display: block;
  padding: 12px 14px 14px;
}

.course-title {
  display: block;
  font-size: 14.5px;
  line-height: 1.5;
  color: #1b4332;
  font-weight: 600;
}

.course-summary {
  display: block;
  margin-top: 5px;
  font-size: 12px;
  line-height: 1.6;
  color: #6b7a6f;
}

/* Dr Minna's post-video invitation card. */
.guide-card {
  margin-top: 18px;
  border: 1px solid #dfe5d9;
  border-radius: 18px;
  background: #fffdf7;
  padding: 16px 14px;
  box-shadow: 0 10px 24px rgba(43, 75, 58, 0.12);
}

/* WP3b article strip. */
.article-section {
  margin-top: 22px;
}

.article-section-title {
  margin: 0 0 10px;
  font-size: 16px;
  color: #1b4332;
  font-weight: 700;
}

.article-strip {
  list-style: none;
  margin: 0;
  padding: 0;
  display: grid;
  grid-template-columns: 1fr;
  gap: 12px;
}

.article-card {
  width: 100%;
  display: flex;
  gap: 12px;
  border: 1px solid #e3ddc9;
  border-radius: 16px;
  background: #fffdf7;
  padding: 10px;
  font-family: inherit;
  text-align: left;
  cursor: pointer;
  transition: transform 120ms ease, box-shadow 120ms ease;
}

.article-card:hover {
  transform: translateY(-2px);
  box-shadow: 0 10px 22px rgba(27, 67, 50, 0.12);
}

.article-thumb {
  position: relative;
  flex: none;
  width: 132px;
  aspect-ratio: 16 / 9;
  border-radius: 10px;
  overflow: hidden;
}

.article-thumb img {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  object-fit: cover;
  display: block;
}

.article-thumb-fallback {
  position: absolute;
  inset: 0;
  display: grid;
  place-items: center;
  padding: 8px;
  text-align: center;
  color: #294d39;
  font-size: 10.5px;
  line-height: 1.4;
  font-weight: 600;
}

.article-copy {
  min-width: 0;
  display: grid;
  gap: 4px;
  align-content: start;
}

.article-card-title {
  font-size: 13.5px;
  line-height: 1.5;
  color: #1b4332;
  font-weight: 600;
}

.article-card-summary {
  font-size: 11.5px;
  line-height: 1.55;
  color: #6b7a6f;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
}

.article-read {
  justify-self: start;
  border: 1px solid #cfe0cf;
  border-radius: 999px;
  background: #e7f2e4;
  color: #2f6b4c;
  font-size: 11px;
  padding: 2px 10px;
}

.guide-copy {
  margin: 0;
  font-size: 14px;
  line-height: 1.7;
  color: #294d39;
}

.guide-actions {
  display: grid;
  gap: 8px;
  margin-top: 12px;
}

.guide-button {
  width: 100%;
  border: 1px solid #3f7a5e;
  border-radius: 999px;
  background: transparent;
  color: #3f7a5e;
  font-family: inherit;
  font-size: 13.5px;
  padding: 10px 14px;
  cursor: pointer;
  white-space: nowrap;
}

.guide-button--primary {
  background: #294d39;
  border-color: #294d39;
  color: #f6f4ec;
}

.guide-button--primary:active {
  background: #1b4332;
}

.guide-button--ghost {
  border-color: #dfe5d9;
  color: #445c4e;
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

/* Tablet: two card columns. */
@media (min-width: 560px) {
  .card-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}

/* Desktop: wider canvas and three card columns (Spec 16 M-C2). */
@media (min-width: 900px) {
  .parent-page {
    max-width: 1080px;
    padding: 30px 32px 56px;
  }

  .card-grid {
    grid-template-columns: repeat(3, minmax(0, 1fr));
    gap: 16px;
  }

  .article-strip {
    grid-template-columns: repeat(2, minmax(0, 1fr));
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
