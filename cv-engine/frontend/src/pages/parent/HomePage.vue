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

const { locale, t } = useI18n()
const router = useRouter()
const zh = computed(() => locale.value.startsWith('zh'))

const state = ref<LoadState>('loading')
const catalog = ref<HomeCatalog | null>(null)
const errorMessage = ref('')
const toolboxOpen = ref(false)
const audioOpen = ref(false)

const remaining = computed(() => remainingMinutes(catalog.value?.remaining_seconds ?? 0))
const ruleNote = computed(() =>
  zh.value ? catalog.value?.billing_rule_note_zh || t('parent.home.minuteRule') : t('parent.home.minuteRule'),
)

function itemTitle(item: CatalogItem): string {
  return zh.value ? item.title_zh || item.title_en : item.title_en || item.title_zh
}

function categoryLabel(item: CatalogItem): string {
  // Backend ships Simplified-Chinese category labels only; they fall through
  // for zh-TW/en until the catalog data grows localized labels.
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

function openPlan(): void {
  void router.push('/parent/plan')
}

function openLibrary(categoryCode: string): void {
  void router.push({ path: '/parent/library', query: { category: categoryCode } })
}

function openAudio(itemId?: string): void {
  void router.push(itemId ? { path: '/parent/audio', query: { item: itemId } } : '/parent/audio')
}

// Sample playback of the confirmed two-minute reminder copy (no server asset).
function previewReminder(): void {
  const line = zh.value
    ? '这个月我们还能面对面聊两分钟。你可以慢慢说，之后我们还可以用语音接着聊。'
    : 'We have two minutes left together this month. Take your time; we can continue by voice afterwards.'
  if (typeof window !== 'undefined' && 'speechSynthesis' in window) {
    window.speechSynthesis.cancel()
    const utterance = new SpeechSynthesisUtterance(line)
    utterance.lang = zh.value ? 'zh-CN' : 'en-US'
    window.speechSynthesis.speak(utterance)
  }
}

function openToolbox(itemId?: string): void {
  void router.push(itemId ? { path: '/parent/toolbox', query: { item: itemId } } : '/parent/toolbox')
}

function friendlyError(error: unknown): string {
  const apiError = error as ParentApiError
  if (apiError?.status === 0) return t('u.netOffline')
  return t('u.loadFailed')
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
      <p class="state-text">{{ t('parent.home.preparing') }}</p>
    </div>

    <!-- State: offline / failure with retry -->
    <div v-else-if="state === 'error'" class="state-block">
      <p class="state-text">{{ errorMessage }}</p>
      <button type="button" class="ghost-button" @click="load">
        {{ t('u.retry') }}
      </button>
    </div>

    <!-- State: ready -->
    <template v-else-if="catalog">
      <section class="hero">
        <div class="hero-copy">
          <h1 class="hero-title">Ask Dr Minna</h1>
          <div class="talk-entry">
            <p class="minute-note">
              <strong>{{ t('parent.home.minuteNote', { n: remaining }) }}</strong>
              <small v-if="ruleNote">{{ ruleNote }}</small>
            </p>
            <button type="button" class="talk-button" @click="openTalk">
              {{ t('parent.home.talkButton') }}
            </button>
          </div>
        </div>
        <figure class="avatar-figure">
          <div class="avatar" role="img" :aria-label="t('parent.home.avatarAlt')">
            <span class="avatar-face"></span>
          </div>
          <figcaption class="avatar-caption">Dr Minna</figcaption>
        </figure>
      </section>

      <div class="home-actions">
        <button type="button" class="listen-chip" @click="openPlan">
          {{ t('parent.home.myPlan') }}
        </button>
        <button type="button" class="listen-chip" @click="previewReminder">
          {{ t('parent.home.reminderPreview') }}
        </button>
      </div>

      <!-- Block 1: video library, eight categories in the fixed prototype order -->
      <section class="block">
        <h2 class="block-title library-title">{{ t('parent.home.videoLibTitle') }}</h2>
        <p v-if="catalog.video_library.length === 0" class="empty-text">
          {{ t('parent.home.videoEmpty') }}
        </p>
        <nav v-else class="topic-grid" :aria-label="t('parent.home.videoLibTitle')">
          <button
            v-for="item in catalog.video_library"
            :key="item.id"
            type="button"
            class="topic-card"
            @click="openLibrary(item.category_code)"
          >
            <span class="topic-label">{{ categoryLabel(item) }}</span>
            <span class="topic-duration">{{ formatDuration(item.duration_sec) }}</span>
          </button>
        </nav>
      </section>

      <!-- Block 2: calm audio; the list opens on 听一听, lengths beside titles -->
      <section class="block audio-block">
        <svg class="headphones" viewBox="0 0 88 88" fill="none" stroke="currentColor" aria-hidden="true">
          <path d="M15 55V42a29 29 0 0 1 58 0v13" stroke-width="7"></path>
          <rect x="9" y="46" width="16" height="28" rx="7" stroke-width="4"></rect>
          <rect x="63" y="46" width="16" height="28" rx="7" stroke-width="4"></rect>
        </svg>
        <h2 class="block-title">{{ t('parent.audio.title') }}</h2>
        <p class="block-copy">{{ t('parent.audio.copy') }}</p>
        <p v-if="catalog.audio_calm.length === 0" class="empty-text">
          {{ t('parent.home.audioEmpty') }}
        </p>
        <template v-else>
          <button
            v-if="!audioOpen"
            type="button"
            class="listen-chip"
            @click="audioOpen = true"
          >
            {{ t('parent.audio.listen') }}
          </button>
          <ul v-else class="audio-list">
            <li v-for="item in catalog.audio_calm" :key="item.id">
              <button type="button" class="audio-row" @click="openAudio(item.id)">
                <span class="audio-title">{{ itemTitle(item) }}</span>
                <span class="topic-duration">{{ formatDuration(item.duration_sec) }}</span>
              </button>
            </li>
          </ul>
        </template>
      </section>

      <!-- Block 3: toolbox drawn as a case; opening the lid reveals the tools -->
      <section class="block toolbox-block">
        <button
          type="button"
          class="toolbox-head"
          :aria-expanded="toolboxOpen"
          @click="toolboxOpen = !toolboxOpen"
        >
          <svg class="case-icon" viewBox="0 0 88 68" fill="none" aria-hidden="true">
            <path d="M9 31h70v25a6 6 0 0 1-6 6H15a6 6 0 0 1-6-6Z" fill="#76957e"></path>
            <path d="M32 16v-5a4 4 0 0 1 4-4h16a4 4 0 0 1 4 4v5" stroke="#41614c" stroke-width="5"></path>
            <rect x="6" y="15" width="76" height="20" rx="5" fill="#aec4a9" stroke="#56745c" stroke-width="2"></rect>
            <rect x="39" y="28" width="10" height="14" rx="3" fill="#eee1bb" stroke="#56745c" stroke-width="2"></rect>
          </svg>
          <h2 class="block-title">{{ t('parent.toolbox.title') }}</h2>
        </button>
        <template v-if="toolboxOpen">
          <p v-if="catalog.toolbox.length === 0" class="empty-text">
            {{ t('parent.toolbox.empty') }}
          </p>
          <ul v-else class="tool-list">
            <li v-for="item in catalog.toolbox" :key="item.id">
              <button type="button" class="tool-row" @click="openToolbox(item.id)">
                <span class="tool-name">{{ itemTitle(item) }}</span>
                <span class="tool-meta">
                  <span>{{ t('parent.toolbox.demoLabel') }}</span>
                  <span class="topic-duration">{{ formatDuration(item.duration_sec) }}</span>
                </span>
              </button>
            </li>
          </ul>
        </template>
      </section>

      <nav class="footer-nav">
        <button type="button" class="nav-link" @click="openAudio()">{{ t('parent.home.navAudio') }}</button>
        <button type="button" class="nav-link" @click="openToolbox()">{{ t('parent.home.navToolbox') }}</button>
        <button type="button" class="nav-link" @click="openLibrary('')">{{ t('parent.home.navAllVideos') }}</button>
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
  display: grid;
  grid-template-columns: 1.2fr 1fr;
  align-items: center;
  gap: 10px;
  border-radius: 18px;
  background: linear-gradient(115deg, #e4eddd, #f3eddf 74%, #eceee7);
  padding: 18px 12px;
}

.hero-title {
  margin: 0 0 14px;
  font-size: 26px;
  line-height: 1.05;
  font-weight: 600;
  color: #294d39;
}

.avatar-figure {
  margin: 0;
  text-align: center;
}

.avatar {
  width: 112px;
  height: 112px;
  margin: 0 auto;
  border-radius: 50%;
  background: radial-gradient(circle at 34% 30%, #e9f3e4, #b9cdb4 58%, #8fae97 100%);
  display: grid;
  place-items: center;
  box-shadow: 0 10px 24px rgba(43, 75, 58, 0.14);
}

.avatar-face {
  width: 68px;
  height: 68px;
  border-radius: 50%;
  background: radial-gradient(circle at 40% 32%, #fdfdf8, #d7e4d2 68%, #a9c2ae 100%);
}

.avatar-caption {
  margin: 8px 0 0;
  font-size: 11px;
  letter-spacing: 0.12em;
  color: #6b7a6f;
}

.home-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  margin-top: 16px;
}

.listen-chip {
  display: inline-block;
  border: none;
  border-radius: 14px;
  padding: 11px 20px;
  font-family: inherit;
  font-size: 14px;
  font-weight: 600;
  color: #fffdf5;
  background: #2e594a;
  cursor: pointer;
}

.listen-chip:active {
  background: #283c30;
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

.block {
  margin-top: 22px;
}

.block-title {
  margin: 0 0 10px;
  font-size: 18px;
  color: #294d39;
  font-weight: 600;
}

.library-title {
  text-align: center;
}

.topic-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 6px;
}

.topic-card {
  display: flex;
  flex-direction: column;
  gap: 3px;
  align-items: flex-start;
  text-align: left;
  border: 1px solid #dfe5d9;
  border-radius: 12px;
  background: #fffdf5;
  padding: 10px 9px 8px;
  font-family: inherit;
  cursor: pointer;
}

.topic-card .topic-label {
  font-size: 12px;
  line-height: 1.4;
}

.topic-card .topic-duration {
  font-size: 10px;
}

.topic-card {
  display: flex;
  flex-direction: column;
  gap: 3px;
  align-items: flex-start;
  text-align: left;
  border: 1px solid #dfe5d9;
  border-radius: 14px;
  background: #fffdf5;
  padding: 12px 12px 10px;
  font-family: inherit;
  cursor: pointer;
}

.topic-card:active {
  border-color: #3d5d49;
}

.block-copy {
  margin: 0 0 10px;
  font-size: 13px;
  line-height: 1.6;
  color: #6b7a6f;
}

.audio-list,
.tool-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: grid;
  gap: 8px;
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

.headphones {
  width: 44px;
  height: 44px;
  margin-bottom: 4px;
  color: #3d5d49;
}

.audio-list li {
  margin: 0;
}

.audio-row {
  width: 100%;
  display: flex;
  align-items: center;
  gap: 8px;
  background: #fffdf5;
  border: 1px solid #dfe5d9;
  border-radius: 14px;
  padding: 10px 12px;
  font-family: inherit;
  text-align: left;
  cursor: pointer;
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
  align-items: center;
  gap: 14px;
  background: transparent;
  border: none;
  padding: 14px 0 0;
  font-family: inherit;
  text-align: left;
  cursor: pointer;
}

.toolbox-head .block-title {
  margin: 0;
  font-size: 22px;
}

.case-icon {
  width: 56px;
  height: 44px;
  flex: none;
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
