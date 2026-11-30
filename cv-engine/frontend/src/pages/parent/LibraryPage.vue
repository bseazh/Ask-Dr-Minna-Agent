<script setup lang="ts">
// Parent video library (Spec 04): the eight fixed categories, a title list with
// durations, and in-page playback through the 15-minute signed play_url.
// Browsing never touches the face-to-face allowance.
import { computed, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import {
  fetchHomeCatalog,
  fetchPlayUrl,
  formatDuration,
  toMediaUrl,
  type CatalogItem,
  type HomeCatalog,
} from '../../services/catalog'

type LoadState = 'loading' | 'ready' | 'error'

const { locale } = useI18n()
const router = useRouter()
const route = useRoute()
const zh = computed(() => locale.value.startsWith('zh'))

const state = ref<LoadState>('loading')
const catalog = ref<HomeCatalog | null>(null)
const activeCategory = ref('')
const playingId = ref('')
const playerUrl = ref('')
const playerLoading = ref(false)
const playerError = ref('')

const categories = computed(() => {
  const items = catalog.value?.video_library ?? []
  const order = catalog.value?.video_category_order ?? []
  const seen = new Set<string>()
  const list: { code: string; label: string }[] = []
  for (const code of [...order, ...items.map(item => item.category_code)]) {
    if (!code || seen.has(code)) continue
    const item = items.find(candidate => candidate.category_code === code)
    if (item) {
      seen.add(code)
      list.push({ code, label: item.category_label_zh || code })
    }
  }
  return list
})

const currentItems = computed<CatalogItem[]>(() =>
  (catalog.value?.video_library ?? []).filter(item => item.category_code === activeCategory.value),
)

function itemTitle(item: CatalogItem): string {
  return zh.value ? item.title_zh || item.title_en : item.title_en || item.title_zh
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
  stopPlayback()
}

function stopPlayback(): void {
  playingId.value = ''
  playerUrl.value = ''
  playerError.value = ''
  playerLoading.value = false
}

async function play(item: CatalogItem): Promise<void> {
  if (playerLoading.value) return
  playingId.value = item.id
  playerUrl.value = ''
  playerError.value = ''
  playerLoading.value = true
  try {
    const link = await fetchPlayUrl(item.id)
    playerUrl.value = toMediaUrl(link.play_url)
    if (!playerUrl.value) playerError.value = zh.value ? '视频还没有准备好。' : 'This video is not ready yet.'
  } catch {
    playerError.value = zh.value ? '播放地址获取失败，请重试。' : 'Could not get the playback link. Please retry.'
  } finally {
    playerLoading.value = false
  }
}

function goBack(): void {
  void router.push('/parent')
}

onMounted(() => {
  void load()
})
</script>

<template>
  <main class="parent-page">
    <header class="page-head">
      <button type="button" class="back-link" @click="goBack">{{ zh ? '返回' : 'Back' }}</button>
      <p class="page-mark">Ask Dr Minna</p>
      <h1 class="page-title">{{ zh ? '育儿视频库' : 'Parenting video library' }}</h1>
    </header>

    <div v-if="state === 'loading'" class="state-block" aria-busy="true">
      <div class="skeleton line-skeleton"></div>
      <div class="skeleton line-skeleton short"></div>
      <p class="state-text">{{ zh ? '正在整理视频…' : 'Preparing the videos…' }}</p>
    </div>

    <div v-else-if="state === 'error'" class="state-block">
      <p class="state-text">{{ zh ? '内容加载失败，请稍后再试。' : 'Could not load the content. Please try again later.' }}</p>
      <button type="button" class="ghost-button" @click="load">{{ zh ? '重试' : 'Retry' }}</button>
    </div>

    <template v-else-if="catalog">
      <nav class="category-grid" :aria-label="zh ? '视频分类' : 'Video categories'">
        <button
          v-for="category in categories"
          :key="category.code"
          type="button"
          class="category-chip"
          :class="{ active: category.code === activeCategory }"
          @click="selectCategory(category.code)"
        >
          {{ category.label }}
        </button>
      </nav>

      <p v-if="currentItems.length === 0" class="empty-text">
        {{ zh ? '这个分类的视频正在整理中。' : 'Videos in this category are being prepared.' }}
      </p>

      <ul v-else class="video-list">
        <li v-for="item in currentItems" :key="item.id">
          <button type="button" class="video-row" @click="play(item)">
            <span class="video-title">{{ itemTitle(item) }}</span>
            <span class="duration">{{ formatDuration(item.duration_sec) }}</span>
          </button>
          <p v-if="playingId === item.id && playerLoading" class="player-note">
            {{ zh ? '正在获取播放地址…' : 'Getting the playback link…' }}
          </p>
          <p v-if="playingId === item.id && playerError" class="player-note error">
            {{ playerError }}
            <button type="button" class="inline-retry" @click="play(item)">{{ zh ? '重试' : 'Retry' }}</button>
          </p>
          <video
            v-if="playingId === item.id && playerUrl"
            :key="playerUrl"
            class="player"
            :src="playerUrl"
            controls
            playsinline
            preload="metadata"
          ></video>
        </li>
      </ul>
    </template>
  </main>
</template>

<style scoped>
.parent-page {
  max-width: 375px;
  margin: 0 auto;
  min-height: 100vh;
  padding: 20px 16px 32px;
  background: #f7f6ee;
  color: #2b4b3a;
  font-family: 'Noto Serif SC', 'Songti SC', serif;
  box-sizing: border-box;
}

.page-head {
  margin-bottom: 16px;
}

.back-link {
  border: none;
  background: transparent;
  font-family: inherit;
  font-size: 13px;
  color: #445c4e;
  padding: 0;
  margin-bottom: 8px;
  text-decoration: underline;
  text-underline-offset: 3px;
  cursor: pointer;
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
  margin: 4px 0 0;
  font-size: 20px;
  color: #294d39;
  font-weight: 600;
}

.category-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 8px;
  margin-bottom: 18px;
}

.category-chip {
  border: 1px solid #dfe5d9;
  border-radius: 999px;
  background: #fffdf5;
  color: #445c4e;
  font-family: inherit;
  font-size: 13px;
  padding: 9px 10px;
  text-align: center;
  cursor: pointer;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.category-chip.active {
  background: #3d5d49;
  border-color: #3d5d49;
  color: #fffdf5;
}

.video-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: grid;
  gap: 10px;
}

.video-row {
  width: 100%;
  display: flex;
  justify-content: space-between;
  align-items: baseline;
  gap: 10px;
  border: 1px solid #dfe5d9;
  border-radius: 14px;
  background: #fffdf5;
  padding: 12px 14px;
  font-family: inherit;
  text-align: left;
  cursor: pointer;
}

.video-row.active {
  border-color: #3d5d49;
}

.video-title {
  font-size: 15px;
  line-height: 1.5;
  color: #294d39;
  font-weight: 600;
}

.duration {
  font-family: 'Azeret Mono', ui-monospace, monospace;
  font-size: 12px;
  color: #6b7a6f;
  flex-shrink: 0;
}

.player {
  width: 100%;
  margin-top: 8px;
  border-radius: 14px;
  background: #1f2d24;
  aspect-ratio: 16 / 9;
}

.player-note {
  margin: 8px 0 0;
  font-size: 12px;
  color: #6b7a6f;
}

.player-note.error {
  color: #a4562f;
}

.inline-retry {
  border: none;
  background: transparent;
  font-family: inherit;
  font-size: 12px;
  color: #3d5d49;
  text-decoration: underline;
  text-underline-offset: 3px;
  cursor: pointer;
}

.ghost-button {
  border: 1px solid #3d5d49;
  border-radius: 999px;
  background: transparent;
  color: #3d5d49;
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
