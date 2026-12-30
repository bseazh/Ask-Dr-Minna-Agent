<script setup lang="ts">
// Parent video library — UI 对齐 07_WEBSITE 改版（Task B11，d11 / d12 / m08）。
// 版式（对照 diff-report §8/§9 逐条修）：
//   d11/m08 页题行：返回 chevron（→ /parent）+ 心形图标 + 分类名大标题；
//     分类胶囊 rail 是我们的保留件（B1 深链 ?category= 依赖），放在页题行下。
//   d11 目录大卡：封面照片（有 cover_url 用真封面；无封面本地拿不到首帧，
//     按 id 稳定轮换 photo-video-tantrum/sofa/reading.jpg 兜底，映射表见
//     evidence/task-B11/notes.md）+ 照片内右下时长 badge（参考几何在右下，
//     任务文中「right-top」按参考稿 d11.badge-* 校正）+ 卡题。
//   d12/m08 播放态（同页展开，点击卡片即播）：页题（桌面在播放器上方居中 /
//     移动在播放器下方）+ 16:9 真播放器（真实 <video controls>，不裁内容）+
//     「提示卡」（配套提示=课程 summary，缺省用 texts/d12 的通用提示逐字）+
//     主按钮「和 Dr Minna 聊聊」→ 先弹模式选择框（TalkModeChooser，与 HomePage 同一个
//     组件；原「→ call-prep，0 分钟回退 voice」的自动分流已下线）+「下一支视频」描边钮
//     （d12）+ m08 行卡（移动端）+ 分钟小字（d12/m08 caption，{n}=真实 remaining_seconds）。
//     看完引导卡（guide-card）里的「和 Dr Minna 聊聊」同样弹这个选择框。
//   播放结束的 Dr Minna 邀请卡（guide-card，wave7 逐字钉死）保留原位。
//   WP3b 文章条保留（token 换色）。断点与 A2 壳同源：≥1280 桌面版式。
import { computed, nextTick, onMounted, ref } from 'vue'
import ParentHeader from '../../components/parent/ParentHeader.vue'
import TalkModeChooser from '../../components/parent/TalkModeChooser.vue'
import { talkModeTarget, type TalkMode } from '../../utils/talkMode'
import { useRoute, useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import {
  fetchHomeCatalog,
  fetchParentArticles,
  fetchPlayUrl,
  formatDuration,
  remainingMinutes,
  toMediaUrl,
  type CatalogItem,
  type HomeCatalog,
  type ParentArticle,
} from '../../services/catalog'
// 参考资产（A1 拷入 src/assets/ref，保留参考原名）：d11 页题心形、
// d12/m08 提示卡人像裁剪、无封面条目的三张兜底照片。
import iconHeartUrl from '../../assets/ref/icon-heart.png'
import portraitDesktopUrl from '../../assets/ref/d12-portrait.jpg'
import portraitMobileUrl from '../../assets/ref/m08-portrait-card.jpg'
import photoTantrumUrl from '../../assets/ref/photo-video-tantrum.jpg'
import photoSofaUrl from '../../assets/ref/photo-video-sofa.jpg'
import photoReadingUrl from '../../assets/ref/photo-video-reading.jpg'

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

const CATEGORY_LABEL_KEYS: Record<string, string> = {
  emotion_behavior: 'parent.home.catEmotion',
  adhd_attention: 'parent.home.catAdhd',
  autism_spectrum: 'parent.home.catAutism',
  learning_difficulty: 'parent.home.catLearning',
  screens_games: 'parent.home.catScreens',
  family_relation: 'parent.home.catFamily',
  school_issues: 'parent.home.catSchool',
  adolescence: 'parent.home.catAdolescence',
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
      const labelKey = CATEGORY_LABEL_KEYS[code]
      const label = labelKey
        ? t(labelKey).replace(/\n/g, zh.value ? '' : ' ')
        : sample.category_label_zh || code
      list.push({
        code,
        label,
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

// d11 页题=当前分类名（参考 heading 即分类名，非「视频库」页名）。
const activeHeading = computed(() =>
  categories.value.find(category => category.code === activeCategory.value)?.label ?? '',
)

// d12/m08 分钟小字（本月面对面聊天还剩 {n} 分钟）取真实 remaining_seconds。
const remaining = computed(() => remainingMinutes(catalog.value?.remaining_seconds ?? 0))

// 「下一支视频」= 当前分类里 selected 的下一条（末尾回绕到第一条）。
const nextItem = computed<CatalogItem | null>(() => {
  if (currentItems.value.length < 2) return null
  const index = currentItems.value.findIndex(item => item.id === selected.value?.id)
  return currentItems.value[(index + 1) % currentItems.value.length] ?? null
})

// 提示卡内容：优先该视频配套提示（现有 summary 数据），缺省用 texts/d12
// 的通用提示逐字（d12.prompt，与播放结束邀请卡同源文案）。
const promptText = computed(() => itemSummary(selected.value) || t('parent.library.promptGeneric'))

function itemTitle(item: CatalogItem | null): string {
  if (!item) return ''
  return zh.value ? item.title_zh || item.title_en : item.title_en || item.title_zh
}

function itemSummary(item: CatalogItem | null): string {
  if (!item) return ''
  const summary = zh.value ? item.summary_zh || item.summary_en : item.summary_en || item.summary_zh
  return summary || ''
}

// 封面映射（约定，不自造逻辑）：cover_url 在 → 真封面（toMediaUrl 前缀代理）；
// 不在 → 本地拿不到首帧，按 id 字符码和稳定轮换三张参考照片兜底
// （tantrum / sofa / reading），映射表记录在 evidence/task-B11/notes.md。
const FALLBACK_COVERS = [photoTantrumUrl, photoSofaUrl, photoReadingUrl]

function fallbackCover(id: string): string {
  let sum = 0
  for (let index = 0; index < id.length; index += 1) sum += id.charCodeAt(index)
  return FALLBACK_COVERS[sum % FALLBACK_COVERS.length]
}

function coverFor(item: CatalogItem | null): string {
  if (!item) return FALLBACK_COVERS[0]
  return toMediaUrl(item.cover_url ?? null) || fallbackCover(item.id)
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
      // 卡片在播放器下方：开播后把播放态带回视口（同页展开的 d11→d12 过渡）。
      video?.scrollIntoView({ block: 'center', behavior: 'smooth' })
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

// 「和 Dr Minna 聊聊」（提示卡主按钮 + 看完引导卡按钮）先弹模式选择框（产品负责人定案
// 2026-12-25），选完再跳转（onTalkSelect）。
// 下线：原来按 remaining 自动分流的「有分钟去 /parent/call-prep、0 分钟回退 /parent/voice」
// ——分钟用完时选择框照常弹出，数字人置灰并写明原因，语音恒可点（判定在 utils/talkMode）。
const talkOpen = ref(false)
const talkSeconds = computed(() => catalog.value?.remaining_seconds ?? null)

function openTalk(): void {
  talkOpen.value = true
}

function onTalkSelect(mode: TalkMode): void {
  void router.push(talkModeTarget(mode))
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
      <!-- d11/m08 页题行：返回 + 心形 + 分类名（参考稿无独立「视频库」页名）。 -->
      <header v-if="state === 'ready'" class="cat-head">
        <button type="button" class="cat-back" :aria-label="t('parent.library.backAria')" @click="guideHome">
          <svg viewBox="6 3.5 11 17" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
            <path d="m15 5-7 7 7 7" />
          </svg>
        </button>
        <img class="cat-heart" :src="iconHeartUrl" alt="" aria-hidden="true">
        <h1 class="cat-heading">{{ activeHeading }}</h1>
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
        <!-- 分类胶囊 rail（保留件：B1 深链 ?category= 依赖，页首换类）。 -->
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
          <!-- 播放态（d12/m08，同页展开）：真播放器 + 提示卡 + 聊聊 + 下一支。 -->
          <section class="theater" data-testid="library-theater">
            <!-- 页题：桌面在播放器上方居中（d12.title）；移动在播放器下方（m08.title）。 -->
            <h2 class="theater-title">{{ itemTitle(selected) }}</h2>

            <div class="theater-screen">
              <img
                v-if="playingId !== selected?.id"
                class="theater-poster"
                :src="coverFor(selected)"
                alt=""
                aria-hidden="true"
              >
              <video
                v-if="playingId === selected?.id && playerUrl"
                :key="playerUrl"
                class="theater-player"
                :src="playerUrl"
                :poster="coverFor(selected) || undefined"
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

            <!-- 提示卡：桌面=整卡 d12（头像+提示+双钮+小字同卡）；
                 移动=m08 卡只含头像+提示，双钮/小字落在卡外全宽。 -->
            <div class="theater-meta">
              <div class="meta-card">
                <img class="meta-avatar is-desktop" :src="portraitDesktopUrl" alt="" aria-hidden="true">
                <img class="meta-avatar is-mobile" :src="portraitMobileUrl" alt="" aria-hidden="true">
                <div class="meta-copy">
                  <p class="meta-prompt">{{ promptText }}</p>
                  <button type="button" class="ask-button" @click="askAboutCourse">
                    {{ t('parent.library.askButton') }}
                  </button>
                </div>
              </div>
              <div class="meta-actions">
                <div class="meta-buttons">
                  <button type="button" class="talk-button" @click="openTalk">
                    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
                      <path d="M20 11.5a7.5 7.5 0 0 1-11 6.6L4.5 19.5l1.4-4A7.5 7.5 0 1 1 20 11.5z" />
                    </svg>
                    <span>{{ t('parent.library.guideTalk') }}</span>
                  </button>
                  <button
                    v-if="nextItem"
                    type="button"
                    class="next-button"
                    :aria-label="t('parent.library.nextVideoAria')"
                    @click="play(nextItem)"
                  >
                    {{ itemTitle(nextItem) }}
                  </button>
                </div>
                <p class="meta-caption">{{ t('parent.library.minutesLeft', { n: remaining }) }}</p>
              </div>
            </div>

            <!-- m08「下一支视频」行卡（移动端；桌面 d12 只有描边钮）。 -->
            <button
              v-if="nextItem"
              type="button"
              class="next-row"
              :aria-label="t('parent.library.nextVideoAria')"
              @click="play(nextItem)"
            >
              <span class="next-thumb">
                <img :src="coverFor(nextItem)" alt="" loading="lazy">
                <span class="next-thumb-play" aria-hidden="true">
                  <svg viewBox="0 0 24 24" aria-hidden="true">
                    <circle cx="12" cy="12" r="11" fill="var(--color-call-on-green)" />
                    <path d="M9.5 7v10l8-5z" fill="var(--color-heading)" />
                  </svg>
                </span>
              </span>
              <span class="next-copy">
                <span class="next-title">{{ itemTitle(nextItem) }}</span>
                <span class="next-dur">{{ formatDuration(nextItem.duration_sec) }}</span>
              </span>
              <svg class="next-chevron" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
                <path d="m8 4 8 8-8 8" />
              </svg>
            </button>
          </section>
        </template>

        <!-- Dr Minna's post-video invitation (prototype P1, verbatim copy). -->
        <div v-if="guideOpen" class="guide-card" role="dialog" aria-labelledby="guide-title">
          <p id="guide-title" class="guide-copy">{{ t('parent.library.guideCopy') }}</p>
          <div class="guide-actions">
            <button type="button" class="guide-button guide-button--primary" @click="guideStay">
              {{ t('parent.library.guideSameCategory') }}
            </button>
            <button type="button" class="guide-button" @click="openTalk">
              {{ t('parent.library.guideTalk') }}
            </button>
            <button type="button" class="guide-button guide-button--ghost" @click="guideHome">
              {{ t('parent.library.guideHome') }}
            </button>
          </div>
        </div>

        <!-- 参考大卡目录（d11）：封面照片 + 时长 badge + 卡题。 -->
        <ul v-if="currentItems.length" class="card-grid" data-testid="library-grid">
          <li v-for="item in currentItems" :key="item.id">
            <button
              type="button"
              class="course-card"
              :class="{ 'course-card--playing': playingId === item.id }"
              @click="play(item)"
            >
              <span class="course-cover">
                <img class="course-cover-img" :src="coverFor(item)" alt="" loading="lazy">
                <span class="course-duration">{{ formatDuration(item.duration_sec) }}</span>
              </span>
              <span class="course-title">{{ itemTitle(item) }}</span>
            </button>
          </li>
        </ul>

        <!-- WP3b: approved article cards, below the course grid. -->
        <section v-if="articles.length" class="article-section" data-testid="library-articles" :aria-label="t('parent.articles.sectionAria')">
          <h2 class="article-section-title">{{ t('parent.articles.title') }}</h2>
          <ul class="article-strip">
            <li v-for="item in articles.slice(0, 6)" :key="item.id">
              <button type="button" class="article-card" @click="openArticle(item)">
                <span class="article-thumb">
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

    <!-- 「和 Dr Minna 聊聊」模式选择框：全站四个同名按钮共用的同一个组件（遮罩居中）。 -->
    <TalkModeChooser
      :open="talkOpen"
      :remaining-seconds="talkSeconds"
      @close="talkOpen = false"
      @select="onTalkSelect"
    />
  </div>
</template>

<style scoped>
/* 手机版式（m08，780×1560@2x 逐层几何 ÷2）在前；≥1280 切 d11/d12 桌面版式
   （1440×810，d11 目录 / d12 播放态）。 */
.library-shell {
  min-height: 100dvh;
  background: var(--color-cat-page-mobile);
}

.parent-page {
  max-width: 414px;
  margin: 0 auto;
  padding: 10px 12px 40px;
  color: var(--color-heading);
  font-family: var(--font-sans);
  box-sizing: border-box;
}

/* ---- 页题行（d11 / m08：返回 + 心形 + 分类名） ---- */
.cat-head {
  display: flex;
  align-items: center;
  gap: 14px;
  padding: 6px 0 2px;
}

.cat-back {
  flex: none;
  display: grid;
  place-items: center;
  width: 36px;
  height: 36px;
  border: none;
  border-radius: 50%;
  background: transparent;
  color: var(--color-cat-back);
  cursor: pointer;
}

.cat-back svg {
  width: 12px;
  height: 18px;
}

.cat-heart {
  flex: none;
  width: 23px;
  height: auto;
}

.cat-heading {
  margin: 0;
  min-width: 0;
  font-size: 18px;
  line-height: 1.35;
  font-weight: 600;
  color: var(--color-cat-heading);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

/* ---- 分类胶囊 rail（保留件，token 换色） ---- */
.cat-rail {
  display: flex;
  gap: 8px;
  overflow-x: auto;
  padding: 8px 2px 10px;
  scrollbar-width: thin;
}

.cat-pill {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  flex: none;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-pill);
  background: var(--color-panel);
  color: var(--color-primary);
  font-family: inherit;
  font-size: 13px;
  padding: 8px 14px;
  cursor: pointer;
  white-space: nowrap;
}

.cat-pill.active {
  background: var(--color-primary);
  border-color: var(--color-primary);
  color: var(--color-call-on-green);
}

.cat-icon {
  width: 16px;
  height: 16px;
  color: var(--color-sage-soft);
  flex: none;
}

.cat-pill.active .cat-icon {
  color: var(--color-call-on-green);
}

.cat-count {
  font-size: 11px;
  color: var(--color-muted-soft);
  background: var(--color-note-bg);
  border-radius: var(--radius-pill);
  padding: 1px 7px;
}

.cat-pill.active .cat-count {
  background: rgba(255, 255, 255, 0.2);
  color: var(--color-call-on-green);
}

/* ---- 播放态（d12/m08） ---- */
/* flex 列 + order 实现 m08 的「播放器 → 页题 → 提示卡」序（桌面在媒体查询里
   把页题 order 归 0，回到 d12 的「页题 → 播放器 → 提示卡」）。 */
.theater {
  display: flex;
  flex-direction: column;
}

.theater-title {
  order: 1;
  margin: 14px 2px 0;
  font-size: 22px;
  line-height: 1.4;
  font-weight: 600;
  color: var(--color-cat-heading);
}

.theater-screen {
  order: 0;
  position: relative;
  display: flex;
  align-items: center;
  justify-content: center;
  width: 100%;
  min-height: 280px;
  max-height: 68vh;
  border-radius: 16px;
  overflow: hidden;
  background: var(--color-stage);
}

.theater-poster,
.theater-player {
  position: relative;
  width: 100%;
  max-width: 100%;
  max-height: 68vh;
  height: auto;
  object-fit: contain;
  object-position: center center;
  display: block;
}

.theater-play {
  position: absolute;
  left: 50%;
  top: 50%;
  transform: translate(-50%, -50%);
  width: 58px;
  height: 58px;
  border: none;
  border-radius: 50%;
  background: rgba(253, 250, 244, 0.92);
  color: var(--color-heading);
  display: grid;
  place-items: center;
  cursor: pointer;
  box-shadow: var(--shadow-cat-card-mobile);
}

.theater-play svg {
  width: 26px;
  height: 26px;
  margin-left: 3px;
}

.theater-play:active {
  background: var(--color-call-chip);
}

.theater-note {
  position: absolute;
  left: 0;
  right: 0;
  bottom: 0;
  margin: 0;
  padding: 10px 14px;
  background: rgba(20, 36, 27, 0.72);
  color: var(--color-call-on-green);
  font-size: 12.5px;
}

.theater-note.error {
  background: rgba(90, 44, 24, 0.78);
}

.inline-retry {
  border: none;
  background: transparent;
  font-family: inherit;
  font-size: 12px;
  color: var(--color-call-on-green);
  text-decoration: underline;
  text-underline-offset: 3px;
  cursor: pointer;
}

/* 提示卡（移动 m08：卡只含头像+提示；按钮/小字在卡外全宽）。 */
.theater-meta {
  order: 2;
  margin-top: 14px;
}

.meta-card {
  display: flex;
  align-items: center;
  gap: 16px;
  background: var(--color-card);
  border-radius: 16px;
  padding: 12px;
  box-shadow: var(--shadow-cat-card-mobile);
}

.meta-avatar {
  flex: none;
  width: 88px;
  height: 88px;
  border-radius: 50%;
  overflow: hidden;
  object-fit: cover;
  display: block;
}

.meta-avatar.is-desktop {
  display: none;
}

.meta-copy {
  min-width: 0;
}

.meta-prompt {
  margin: 0;
  font-size: 14.5px;
  line-height: 1.55;
  color: var(--color-heading);
}

.ask-button {
  margin-top: 8px;
  border: none;
  background: transparent;
  padding: 0;
  font-family: inherit;
  font-size: 12.5px;
  color: var(--color-primary);
  text-decoration: underline;
  text-underline-offset: 3px;
  cursor: pointer;
}

/* 聊聊主钮 / 下一支描边钮 / 分钟小字（m08 全宽列；meta-buttons 摊平进网格）。 */
.meta-actions {
  display: grid;
  gap: 10px;
  margin-top: 14px;
}

.meta-buttons {
  display: contents;
}

.talk-button {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 9px;
  width: 100%;
  min-height: 45px;
  border: none;
  border-radius: 22px;
  background: var(--color-video-chat-mobile);
  color: var(--color-call-on-green);
  font-family: inherit;
  font-size: 18px;
  font-weight: 500;
  cursor: pointer;
  box-shadow: 0 3px 8px rgba(70, 90, 60, 0.18);
}

.talk-button svg {
  width: 19px;
  height: 19px;
  flex: none;
}

.talk-button:active {
  background: var(--color-primary-active);
}

.next-button {
  width: 100%;
  min-height: 43px;
  border: 1.5px solid var(--color-video-next-border-mobile);
  border-radius: 21px;
  background: transparent;
  color: var(--color-primary);
  font-family: inherit;
  font-size: 18px;
  font-weight: 600;
  padding: 0 16px;
  cursor: pointer;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.meta-caption {
  margin: 2px 0 0;
  text-align: center;
  font-size: 14px;
  color: var(--color-video-caption-mobile);
}

/* m08「下一支视频」行卡（移动端）。 */
.next-row {
  order: 3;
  display: flex;
  align-items: center;
  gap: 15px;
  width: 100%;
  margin-top: 14px;
  border: none;
  border-radius: 14px;
  background: var(--color-card);
  padding: 7px;
  box-shadow: var(--shadow-cat-card-mobile);
  font-family: inherit;
  text-align: left;
  cursor: pointer;
}

.next-thumb {
  position: relative;
  flex: none;
  width: 78px;
  aspect-ratio: 3 / 4;
  border-radius: 11px;
  overflow: hidden;
  background: var(--color-stage);
}

.next-thumb img {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  object-fit: cover;
  object-position: 50% 18%;
  display: block;
}

.next-thumb-play {
  position: absolute;
  left: 6px;
  bottom: 6px;
  width: 26px;
  height: 26px;
  border-radius: 50%;
  background: rgba(35, 30, 25, 0.72);
  display: grid;
  place-items: center;
}

.next-thumb-play svg {
  width: 13px;
  height: 13px;
}

.next-copy {
  min-width: 0;
  flex: 1;
  display: grid;
  gap: 4px;
}

.next-title {
  font-size: 17px;
  line-height: 1.35;
  font-weight: 600;
  color: var(--color-primary);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.next-dur {
  font-size: 14px;
  color: var(--color-video-dur);
}

.next-chevron {
  flex: none;
  width: 12px;
  height: 16px;
  color: var(--color-video-dur);
}

/* ---- 目录大卡（d11） ---- */
.card-grid {
  list-style: none;
  margin: 20px 0 0;
  padding: 0;
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  gap: 12px;
}

.course-card {
  width: 100%;
  border: none;
  border-radius: 18px;
  background: var(--color-cat-card);
  padding: 7px 7px 0;
  overflow: hidden;
  font-family: inherit;
  text-align: left;
  cursor: pointer;
  box-shadow: var(--shadow-cat-card-mobile);
  transition: transform 120ms ease, box-shadow 120ms ease;
}

.course-card:hover {
  transform: translateY(-2px);
}

.course-card--playing {
  box-shadow: var(--shadow-cat-card-mobile), 0 0 0 2px var(--color-primary);
}

.course-cover {
  position: relative;
  display: block;
  aspect-ratio: 4 / 5;
  border-radius: 12px;
  overflow: hidden;
  background: var(--color-blob);
}

.course-cover-img {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  object-fit: cover;
  object-position: 50% 18%;
  display: block;
}

.course-duration {
  position: absolute;
  right: 8px;
  bottom: 8px;
  display: inline-flex;
  align-items: center;
  border-radius: 8px;
  background: var(--color-cat-badge);
  color: var(--color-call-on-green);
  font-size: 14px;
  padding: 3px 10px;
}

.course-title {
  display: block;
  padding: 13px 8px 15px;
  font-size: 17px;
  line-height: 1.4;
  color: var(--color-cat-title);
  font-weight: 500;
}

/* ---- 播放结束邀请卡（逐字文案钉死，token 换色） ---- */
.guide-card {
  margin-top: 18px;
  border: 1px solid var(--color-border);
  border-radius: 18px;
  background: var(--color-card);
  padding: 16px 14px;
  box-shadow: var(--shadow-cat-card-mobile);
}

.guide-copy {
  margin: 0;
  font-size: 14px;
  line-height: 1.7;
  color: var(--color-heading);
}

.guide-actions {
  display: grid;
  gap: 8px;
  margin-top: 12px;
}

.guide-button {
  width: 100%;
  border: 1px solid var(--color-primary);
  border-radius: var(--radius-pill);
  background: transparent;
  color: var(--color-primary);
  font-family: inherit;
  font-size: 13.5px;
  padding: 10px 14px;
  cursor: pointer;
  white-space: nowrap;
}

.guide-button--primary {
  background: var(--color-primary);
  border-color: var(--color-primary);
  color: var(--color-call-on-green);
}

.guide-button--primary:active {
  background: var(--color-primary-active);
}

.guide-button--ghost {
  border-color: var(--color-border);
  color: var(--color-secondary);
}

/* ---- WP3b 文章条（保留，token 换色） ---- */
.article-section {
  margin-top: 22px;
}

.article-section-title {
  margin: 0 0 10px;
  font-size: 16px;
  color: var(--color-heading);
  font-weight: 700;
}

.article-strip {
  list-style: none;
  margin: 0;
  padding: 0;
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  gap: 12px;
}

.article-card {
  width: 100%;
  display: flex;
  gap: 12px;
  border: 1px solid var(--color-border);
  border-radius: 16px;
  background: var(--color-card);
  padding: 10px;
  font-family: inherit;
  text-align: left;
  cursor: pointer;
  transition: transform 120ms ease, box-shadow 120ms ease;
}

.article-card:hover {
  transform: translateY(-2px);
  box-shadow: var(--shadow-cat-card-mobile);
}

.article-thumb {
  position: relative;
  flex: none;
  width: 132px;
  aspect-ratio: 16 / 9;
  border-radius: 10px;
  overflow: hidden;
  background: var(--color-blob);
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
  color: var(--color-primary);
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
  color: var(--color-heading);
  font-weight: 600;
}

.article-card-summary {
  font-size: 11.5px;
  line-height: 1.55;
  color: var(--color-secondary);
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
}

.article-read {
  justify-self: start;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-pill);
  background: var(--color-mint-panel);
  color: var(--color-primary);
  font-size: 11px;
  padding: 2px 10px;
}

/* ---- 加载 / 错误态 ---- */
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
  color: var(--color-secondary);
}

.empty-text {
  margin: 8px 2px;
  font-size: 13px;
  color: var(--color-secondary);
}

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

/* ---- 桌面（≥1280，d11 / d12 几何） ---- */
@media (min-width: 1280px) {
  .library-shell {
    background: linear-gradient(180deg, var(--color-cat-page) 0%, var(--color-cat-page-alt) 100%);
  }

  /* 桌面容器对齐 d11/d12 画布：max-width 1440 + border-box 48px 内边距 →
     内容 1344（卡片 (1344-35)/2 = 654.5 ≈ d11 的 654；播放器 1244 居中 x=98）。 */
  .parent-page {
    max-width: 1440px;
    padding: 0 48px 56px;
  }

  /* 页题行：d11 back[52,168] heart[136,146,110,98] heading[280,158,59px]。 */
  .cat-head {
    gap: 32px;
    padding: 30px 0 0 2px;
  }

  .cat-back {
    width: 50px;
    height: 50px;
    /* d11 的 chevron 描边为深鼠尾草绿（= tokens.css 的 --color-primary；
       m08 是更浅的灰绿，移动端保留深色）。 */
    color: var(--color-primary);
  }

  .cat-back svg {
    width: 22px;
    height: 34px;
  }

  .cat-heart {
    width: 110px;
  }

  .cat-heading {
    font-size: 59px;
    line-height: 70px;
    white-space: normal;
  }

  /* 我们的保留件（参考 d11 无 rail）：分类胶囊 rail 在页题行下。 */
  .cat-rail {
    margin-top: 18px;
    padding: 0 2px 6px;
  }

  .cat-pill {
    font-size: 15px;
    padding: 10px 18px;
  }

  /* d12：页题在播放器上方居中（order 归 0，回到 DOM 序：题 → 播放器 → 卡）。 */
  .theater {
    margin-top: 22px;
  }

  .theater-title,
  .theater-meta {
    order: 0;
  }

  .theater-title {
    align-self: center;
    max-width: 1000px;
    margin: 0 0 26px;
    font-size: 50px;
    line-height: 60px;
    font-weight: 600;
    color: var(--color-video-title);
    text-align: center;
    /* 单行省略（-webkit-line-clamp 截断无省略号提示）。 */
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  .theater-screen {
    max-width: 1244px;
    width: 100%;
    margin: 0 auto;
    border-radius: 28px;
    box-shadow: var(--shadow-video-player);
    /* 真视频不裁内容：参考 d12 画布是 1244×440 的 2.83:1 海报裁切，
       真播放器按内容保 16:9（偏差记录在 notes.md）。 */
  }

  .theater-play {
    width: 72px;
    height: 72px;
  }

  .theater-play svg {
    width: 32px;
    height: 32px;
  }

  /* 提示卡=整卡（d12.card [100,572,1242,212] r30）。 */
  .theater-meta {
    max-width: 1242px;
    width: 100%;
    margin: 26px auto 0;
    background: var(--color-video-prompt-card);
    border-radius: 30px;
    padding: 18px 28px 18px 33px;
    box-shadow: var(--shadow-video-prompt);
    display: flex;
    align-items: center;
    gap: 33px;
    box-sizing: border-box;
  }

  /* 移动端的子卡壳在桌面上摊平进整卡。 */
  .meta-card {
    display: contents;
  }

  .meta-avatar {
    width: 175px;
    height: 175px;
  }

  .meta-avatar.is-desktop {
    display: block;
  }

  .meta-avatar.is-mobile {
    display: none;
  }

  .meta-copy {
    flex: 1;
    min-width: 0;
  }

  .meta-prompt {
    font-size: 25px;
    line-height: 1.6;
    color: var(--color-cat-title);
  }

  .ask-button {
    margin-top: 10px;
    font-size: 16px;
  }

  .meta-actions {
    flex: none;
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: 0;
    margin-top: 0;
  }

  /* d12：分钟小字居中在按钮组正下方（caption 盒 320 宽，中心对齐按钮组）。 */
  .meta-buttons {
    display: flex;
    align-items: flex-start;
    gap: 23px;
  }

  .talk-button {
    width: auto;
    min-height: 74px;
    padding: 0 34px;
    border-radius: 37px;
    background: var(--color-video-chat);
    font-size: 22px;
    box-shadow: 0 4px 10px rgba(70, 100, 75, 0.25);
  }

  .talk-button svg {
    width: 24px;
    height: 24px;
  }

  .next-button {
    width: auto;
    min-height: 74px;
    max-width: 320px;
    padding: 0 40px;
    border: 2px solid var(--color-video-next-border);
    border-radius: 37px;
    font-size: 23px;
    font-weight: 400;
  }

  .meta-caption {
    margin-top: 8px;
    font-size: 20px;
    color: var(--color-video-caption);
  }

  /* m08 行卡只在移动端（d12 无此件）。 */
  .next-row {
    display: none;
  }

  /* 桌面视频目录卡：三列竖版 4:5，完整保留 Dr Minna 头像与顶部标题，不裁头。 */
  .card-grid {
    grid-template-columns: repeat(3, minmax(0, 1fr));
    gap: 28px;
    margin-top: 34px;
  }

  .course-card {
    border-radius: 24px;
    padding: 9px 9px 0;
    box-shadow: var(--shadow-cat-card);
  }

  .course-cover {
    border-radius: 18px;
  }

  .course-duration {
    right: 14px;
    bottom: 15px;
    min-width: 78px;
    height: 42px;
    border-radius: 10px;
    font-size: 26px;
    padding: 0 14px;
    box-sizing: border-box;
  }

  .course-title {
    padding: 18px 14px 20px;
    font-size: 22px;
    line-height: 30px;
    font-weight: 500;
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
