<script setup lang="ts">
// Parent home (Spec 04): static avatar placeholder, talk entry, video library,
// calm audio and the toolbox box. Browsing is always free; the balance shown
// above the talk button comes from GET /catalog/home and is never deducted here.
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import {
  fetchHomeCatalog,
  formatDuration,
  remainingMinutes,
  type CatalogItem,
  type HomeCatalog,
} from '../../services/catalog'
import type { ParentApiError } from '../../services/parentAuth'

type LoadState = 'loading' | 'ready' | 'error'

const { locale } = useI18n()
const router = useRouter()
const zh = computed(() => locale.value.startsWith('zh'))

const state = ref<LoadState>('loading')
const catalog = ref<HomeCatalog | null>(null)
const errorMessage = ref('')
const toolboxOpen = ref(false)

const remaining = computed(() => remainingMinutes(catalog.value?.remaining_seconds ?? 0))
const ruleNote = computed(() => catalog.value?.billing_rule_note_zh ?? '')

function itemTitle(item: CatalogItem): string {
  return zh.value ? item.title_zh || item.title_en : item.title_en || item.title_zh
}

function categoryLabel(item: CatalogItem): string {
  return item.category_label_zh
}

async function load(): Promise<void> {
  state.value = 'loading'
  errorMessage.value = ''
  try {
    catalog.value = await fetchHomeCatalog()
    state.value = 'ready'
  } catch (error) {
    errorMessage.value = friendlyError(error)
    state.value = 'error'
  }
}

function openTalk(): void {
  void router.push('/parent/voice')
}

function openLibrary(categoryCode: string): void {
  void router.push({ path: '/parent/library', query: { category: categoryCode } })
}

function openAudio(): void {
  void router.push('/parent/audio')
}

function openToolbox(itemId?: string): void {
  void router.push(itemId ? { path: '/parent/toolbox', query: { item: itemId } } : '/parent/toolbox')
}

function friendlyError(error: unknown): string {
  const apiError = error as ParentApiError
  if (apiError?.status === 0) {
    return zh.value ? '网络不太顺畅，请检查后重试。' : 'The network seems offline. Please try again.'
  }
  return zh.value ? '内容加载失败，请稍后再试。' : 'Could not load the content. Please try again later.'
}

onMounted(() => {
  void load()
})
</script>

<template>
  <main class="parent-page">
    <p class="page-mark">Ask Dr Minna</p>

    <!-- State: loading -->
    <div v-if="state === 'loading'" class="state-block" aria-busy="true">
      <div class="skeleton avatar-skeleton"></div>
      <div class="skeleton line-skeleton"></div>
      <div class="skeleton line-skeleton short"></div>
      <p class="state-text">{{ zh ? '正在准备首页…' : 'Preparing the home screen…' }}</p>
    </div>

    <!-- State: offline / failure with retry -->
    <div v-else-if="state === 'error'" class="state-block">
      <p class="state-text">{{ errorMessage }}</p>
      <button type="button" class="ghost-button" @click="load">
        {{ zh ? '重试' : 'Retry' }}
      </button>
    </div>

    <!-- State: ready -->
    <template v-else-if="catalog">
      <section class="hero">
        <div class="avatar" role="img" :aria-label="zh ? 'Dr Minna 数字人形象' : 'Dr Minna avatar'">
          <span class="avatar-face"></span>
        </div>
        <p class="avatar-caption">Dr Minna</p>

        <div class="talk-entry">
          <p class="minute-note">
            <strong>
              {{ zh ? `本月面对面聊天还剩 ${remaining} 分钟` : `${remaining} minute${remaining === 1 ? '' : 's'} left this month` }}
            </strong>
            <small v-if="ruleNote">{{ zh ? ruleNote : '20 minutes each month with Dr Minna. The clock starts only when you begin to speak. Afterwards you can keep talking by voice.' }}</small>
          </p>
          <button type="button" class="talk-button" @click="openTalk">
            {{ zh ? '和 Dr Minna 聊聊' : 'Talk with Dr Minna' }}
          </button>
          <p class="timer-hint">{{ zh ? '首次开口才计时' : 'The timer starts at your first word' }}</p>
        </div>
      </section>

      <!-- Block 1: video library, eight categories in the fixed order -->
      <section class="block">
        <h2 class="block-title">{{ zh ? '育儿视频库' : 'Parenting video library' }}</h2>
        <p v-if="catalog.video_library.length === 0" class="empty-text">
          {{ zh ? '视频正在整理中，很快可以观看。' : 'Videos are being prepared and will be ready soon.' }}
        </p>
        <ul v-else class="topic-list">
          <li v-for="item in catalog.video_library" :key="item.id">
            <button type="button" class="topic-row" @click="openLibrary(item.category_code)">
              <span class="topic-head">
                <span class="topic-label">{{ categoryLabel(item) }}</span>
                <span class="topic-duration">{{ formatDuration(item.duration_sec) }}</span>
              </span>
              <span class="topic-title">{{ itemTitle(item) }}</span>
            </button>
          </li>
        </ul>
      </section>

      <!-- Block 2: calm audio -->
      <section class="block audio-block">
        <h2 class="block-title">{{ zh ? '给疲惫的你' : 'For the tired you' }}</h2>
        <p class="block-copy">{{ zh ? '听一段来自 Dr Minna 的温暖声音' : 'A warm voice from Dr Minna' }}</p>
        <p v-if="catalog.audio_calm.length === 0" class="empty-text">
          {{ zh ? '录音正在整理中，很快可以收听。' : 'Recordings are being prepared and will be ready soon.' }}
        </p>
        <ul v-else class="audio-list">
          <li v-for="item in catalog.audio_calm" :key="item.id">
            <span class="audio-title">{{ itemTitle(item) }}</span>
            <span class="topic-duration">{{ formatDuration(item.duration_sec) }}</span>
            <button type="button" class="ghost-button" @click="openAudio">
              {{ zh ? '听一听' : 'Listen' }}
            </button>
          </li>
        </ul>
      </section>

      <!-- Block 3: toolbox box -->
      <section class="block toolbox-block">
        <button type="button" class="toolbox-head" @click="toolboxOpen = !toolboxOpen">
          <h2 class="block-title">{{ zh ? '实用工具箱' : 'Practical toolbox' }}</h2>
          <span class="toolbox-toggle">{{ toolboxOpen ? (zh ? '收起' : 'Close') : zh ? '打开' : 'Open' }}</span>
        </button>
        <p v-if="!toolboxOpen" class="block-copy">
          {{ zh ? '可以打印的小工具，先用起来。' : 'Printable tools you can start using today.' }}
        </p>
        <template v-else>
          <p v-if="catalog.toolbox.length === 0" class="empty-text">
            {{ zh ? '工具正在整理中，很快可以使用。' : 'Tools are being prepared and will be ready soon.' }}
          </p>
          <ul v-else class="tool-list">
            <li v-for="item in catalog.toolbox" :key="item.id">
              <button type="button" class="tool-row" @click="openToolbox(item.id)">
                <span class="tool-name">{{ itemTitle(item) }}</span>
                <span class="tool-meta">
                  <span>{{ zh ? '先看演示视频' : 'Watch the demo first' }}</span>
                  <span class="topic-duration">{{ formatDuration(item.duration_sec) }}</span>
                </span>
              </button>
            </li>
          </ul>
        </template>
      </section>

      <nav class="footer-nav">
        <button type="button" class="nav-link" @click="openAudio">{{ zh ? '音频' : 'Audio' }}</button>
        <button type="button" class="nav-link" @click="openToolbox()">{{ zh ? '工具箱' : 'Toolbox' }}</button>
        <button type="button" class="nav-link" @click="openLibrary('')">{{ zh ? '全部视频' : 'All videos' }}</button>
      </nav>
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

.page-mark {
  margin: 0 0 12px;
  font-family: 'Azeret Mono', ui-monospace, monospace;
  font-size: 11px;
  letter-spacing: 0.18em;
  text-transform: uppercase;
  color: #7d8b80;
}

.hero {
  border-radius: 18px;
  background: linear-gradient(115deg, #e4eddd, #f3eddf 74%, #eceee7);
  padding: 20px 16px 18px;
  text-align: center;
}

.avatar {
  width: 104px;
  height: 104px;
  margin: 0 auto;
  border-radius: 50%;
  background: radial-gradient(circle at 34% 30%, #e9f3e4, #b9cdb4 58%, #8fae97 100%);
  display: grid;
  place-items: center;
  box-shadow: 0 10px 24px rgba(43, 75, 58, 0.14);
}

.avatar-face {
  width: 64px;
  height: 64px;
  border-radius: 50%;
  background: radial-gradient(circle at 40% 32%, #fdfdf8, #d7e4d2 68%, #a9c2ae 100%);
}

.avatar-caption {
  margin: 10px 0 16px;
  font-size: 12px;
  letter-spacing: 0.12em;
  color: #6b7a6f;
}

.talk-entry {
  background: #fffdf5;
  border: 1px solid #dfe5d9;
  border-radius: 16px;
  padding: 14px 14px 12px;
}

.minute-note {
  margin: 0 0 12px;
  text-align: left;
}

.minute-note strong {
  display: block;
  font-size: 15px;
  color: #294d39;
}

.minute-note small {
  display: block;
  margin-top: 4px;
  font-size: 12px;
  line-height: 1.6;
  color: #6b7a6f;
}

.talk-button {
  width: 100%;
  border: none;
  border-radius: 999px;
  padding: 13px 16px;
  font-size: 16px;
  font-family: inherit;
  color: #fffdf5;
  background: #3d5d49;
  cursor: pointer;
}

.talk-button:active {
  background: #2f4d3a;
}

.timer-hint {
  margin: 8px 0 0;
  font-size: 11px;
  color: #7d8b80;
}

.block {
  margin-top: 22px;
}

.block-title {
  margin: 0 0 10px;
  font-size: 18px;
  color: #294d39;
  font-weight: 600;
}

.block-copy {
  margin: 0 0 10px;
  font-size: 13px;
  line-height: 1.6;
  color: #6b7a6f;
}

.topic-list,
.audio-list,
.tool-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: grid;
  gap: 8px;
}

.topic-row {
  width: 100%;
  text-align: left;
  border: 1px solid #dfe5d9;
  border-radius: 14px;
  background: #fffdf5;
  padding: 12px 14px;
  font-family: inherit;
  cursor: pointer;
}

.topic-head {
  display: flex;
  justify-content: space-between;
  align-items: baseline;
  gap: 8px;
}

.topic-label {
  font-size: 15px;
  color: #294d39;
  font-weight: 600;
}

.topic-duration {
  font-family: 'Azeret Mono', ui-monospace, monospace;
  font-size: 12px;
  color: #6b7a6f;
}

.topic-title {
  display: block;
  margin-top: 4px;
  font-size: 13px;
  line-height: 1.5;
  color: #445c4e;
}

.audio-block {
  border-radius: 18px;
  background: linear-gradient(115deg, #e4eddd, #f3eddf 74%, #e9dfc9);
  padding: 16px;
}

.audio-block .block-title {
  margin-bottom: 4px;
}

.audio-list li {
  display: flex;
  align-items: center;
  gap: 8px;
  background: #fffdf5;
  border-radius: 14px;
  padding: 10px 12px;
}

.audio-title {
  flex: 1;
  font-size: 14px;
  color: #294d39;
  text-align: left;
}

.ghost-button {
  border: 1px solid #3d5d49;
  border-radius: 999px;
  background: transparent;
  color: #3d5d49;
  font-family: inherit;
  font-size: 13px;
  padding: 7px 14px;
  cursor: pointer;
}

.ghost-button:active {
  background: rgba(61, 93, 73, 0.1);
}

.toolbox-block {
  border: 1px solid #dfe5d9;
  border-radius: 18px;
  background: #fffdf5;
  padding: 4px 16px 16px;
}

.toolbox-head {
  width: 100%;
  display: flex;
  justify-content: space-between;
  align-items: baseline;
  gap: 8px;
  background: transparent;
  border: none;
  padding: 14px 0 0;
  font-family: inherit;
  text-align: left;
  cursor: pointer;
}

.toolbox-head .block-title {
  margin: 0;
}

.toolbox-toggle {
  font-size: 12px;
  color: #3d5d49;
}

.tool-list li {
  margin-top: 8px;
}

.tool-row {
  width: 100%;
  text-align: left;
  border: 1px solid #e2e4da;
  border-radius: 14px;
  background: #f4f5ef;
  padding: 11px 13px;
  font-family: inherit;
  cursor: pointer;
}

.tool-name {
  display: block;
  font-size: 15px;
  color: #294d39;
  font-weight: 600;
}

.tool-meta {
  display: flex;
  justify-content: space-between;
  gap: 8px;
  margin-top: 4px;
  font-size: 12px;
  color: #6b7a6f;
}

.footer-nav {
  display: flex;
  gap: 12px;
  margin-top: 22px;
  justify-content: center;
}

.nav-link {
  border: none;
  background: transparent;
  font-family: inherit;
  font-size: 13px;
  color: #445c4e;
  text-decoration: underline;
  text-underline-offset: 3px;
  cursor: pointer;
}

.state-block {
  padding: 32px 0;
  text-align: center;
}

.skeleton {
  border-radius: 12px;
  background: #e4e9dd;
  animation: pulse 1.4s ease-in-out infinite;
}

.avatar-skeleton {
  width: 104px;
  height: 104px;
  border-radius: 50%;
  margin: 0 auto 16px;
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
