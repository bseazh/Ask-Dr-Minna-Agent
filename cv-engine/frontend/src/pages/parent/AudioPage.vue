<script setup lang="ts">
// Calm audio page (Spec 04): the recording list under "给疲惫的你", each title
// with its duration. Tapping 听一听 expands the player for that recording.
import { computed, nextTick, onMounted, ref } from 'vue'
import ParentHeader from '../../components/parent/ParentHeader.vue'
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

const { locale, t } = useI18n()
const router = useRouter()
const route = useRoute()
const zh = computed(() => locale.value.startsWith('zh'))

const state = ref<LoadState>('loading')
const catalog = ref<HomeCatalog | null>(null)
const openId = ref('')
const audioUrl = ref('')
const loadingId = ref('')
const errorMessage = ref('')
const guideOpen = ref(false)

const items = computed<CatalogItem[]>(() => catalog.value?.audio_calm ?? [])

function itemTitle(item: CatalogItem): string {
  return zh.value ? item.title_zh || item.title_en : item.title_en || item.title_zh
}

async function load(): Promise<void> {
  state.value = 'loading'
  try {
    catalog.value = await fetchHomeCatalog()
    state.value = 'ready'
    // Home's 听一听 deep-link (?item=<id>) must land expanded and playing.
    const requested = typeof route.query.item === 'string' ? route.query.item : ''
    const target = items.value.find(item => item.id === requested)
    if (target) {
      await listen(target, true)
    }
  } catch {
    state.value = 'error'
  }
}

function close(): void {
  openId.value = ''
  audioUrl.value = ''
  errorMessage.value = ''
  loadingId.value = ''
}

async function listen(item: CatalogItem, autoplay = false): Promise<void> {
  if (loadingId.value) return
  if (openId.value === item.id && !autoplay) {
    close()
    return
  }
  guideOpen.value = false
  openId.value = item.id
  audioUrl.value = ''
  errorMessage.value = ''
  loadingId.value = item.id
  try {
    const link = await fetchPlayUrl(item.id)
    audioUrl.value = toMediaUrl(link.play_url)
    if (!audioUrl.value) {
      errorMessage.value = t('parent.audio.notReady')
    } else if (autoplay) {
      await nextTick()
      const audio = document.querySelector<HTMLAudioElement>('audio.player')
      await audio?.play().catch(() => {})
    }
  } catch {
    errorMessage.value = t('parent.library.linkFailed')
  } finally {
    loadingId.value = ''
  }
}

// Prototype P1: after a recording ends the parent picks another one, talks,
// or goes home.
function onAudioEnded(): void {
  guideOpen.value = true
}

function guideAnother(): void {
  guideOpen.value = false
  close()
}

function guideTalk(): void {
  void router.push('/parent/call-prep')
}

function guideHome(): void {
  void router.push('/parent')
}

function goBack(): void {
  void router.push('/parent')
}

onMounted(() => {
  void load()
})
</script>

<template>
  <ParentHeader />
  <main class="parent-page">
    <header class="page-head">
      <button type="button" class="back-link" @click="goBack">{{ t('u.back') }}</button>
      <p class="page-mark">Ask Dr Minna</p>
      <h1 class="page-title">{{ t('parent.audio.title') }}</h1>
      <p class="page-copy">{{ t('parent.audio.copy') }}</p>
    </header>

    <div v-if="state === 'loading'" class="state-block" aria-busy="true">
      <div class="skeleton line-skeleton"></div>
      <div class="skeleton line-skeleton short"></div>
      <p class="state-text">{{ t('parent.audio.preparing') }}</p>
    </div>

    <div v-else-if="state === 'error'" class="state-block">
      <p class="state-text">{{ t('u.loadFailed') }}</p>
      <button type="button" class="ghost-button" @click="load">{{ t('u.retry') }}</button>
    </div>

    <template v-else>
      <p v-if="items.length === 0" class="empty-text">
        {{ t('parent.audio.empty') }}
      </p>

      <ul v-else class="audio-list">
        <li v-for="item in items" :key="item.id" class="audio-card">
          <div class="audio-row">
            <span class="audio-title">{{ itemTitle(item) }}</span>
            <span class="duration">{{ formatDuration(item.duration_sec) }}</span>
            <button type="button" class="listen-button" @click="listen(item)">
              {{ openId === item.id ? t('u.close') : t('parent.audio.listen') }}
            </button>
          </div>
          <p v-if="openId === item.id && loadingId === item.id" class="player-note">
            {{ t('parent.library.gettingLink') }}
          </p>
          <p v-if="openId === item.id && errorMessage" class="player-note error">
            {{ errorMessage }}
            <button type="button" class="inline-retry" @click="listen(item)">{{ t('u.retry') }}</button>
          </p>
          <audio
            v-if="openId === item.id && audioUrl"
            :key="audioUrl"
            class="player"
            :src="audioUrl"
            controls
            @ended="onAudioEnded"
          ></audio>
        </li>
      </ul>

      <!-- Prototype P1 invitation after a recording ends. -->
      <div v-if="guideOpen" class="guide-card" role="dialog" aria-labelledby="audio-guide-title">
        <p id="audio-guide-title" class="guide-copy">{{ t('parent.audio.guideCopy') }}</p>
        <div class="guide-actions">
          <button type="button" class="guide-button guide-button--primary" @click="guideAnother">
            {{ t('parent.audio.guideAnother') }}
          </button>
          <button type="button" class="guide-button" @click="guideTalk">
            {{ t('parent.audio.guideTalk') }}
          </button>
          <button type="button" class="guide-button guide-button--ghost" @click="guideHome">
            {{ t('parent.audio.guideHome') }}
          </button>
        </div>
      </div>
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
  border-radius: 18px;
  background: linear-gradient(115deg, #e4eddd, #f3eddf 74%, #e9dfc9);
  padding: 16px;
  margin-bottom: 18px;
}

.back-link {
  display: block;
  border: none;
  background: transparent;
  font-family: inherit;
  font-size: 13px;
  color: #445c4e;
  padding: 0 0 8px;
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
  margin: 4px 0 6px;
  font-size: 20px;
  color: #294d39;
  font-weight: 600;
}

.page-copy {
  margin: 0;
  font-size: 13px;
  line-height: 1.6;
  color: #6b7a6f;
}

.audio-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: grid;
  gap: 10px;
}

.audio-card {
  border: 1px solid #dfe5d9;
  border-radius: 16px;
  background: #fffdf5;
  padding: 12px 14px;
}

.audio-row {
  display: flex;
  align-items: baseline;
  gap: 10px;
}

.audio-title {
  flex: 1;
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

.listen-button {
  border: 1px solid #3d5d49;
  border-radius: 999px;
  background: transparent;
  color: #3d5d49;
  font-family: inherit;
  font-size: 13px;
  padding: 6px 14px;
  cursor: pointer;
  flex-shrink: 0;
}

.listen-button:active {
  background: rgba(61, 93, 73, 0.1);
}

.player {
  width: 100%;
  margin-top: 10px;
}

.guide-card {
  margin-top: 16px;
  border: 1px solid #dfe5d9;
  border-radius: 16px;
  background: #fffdf5;
  padding: 16px 14px;
  box-shadow: 0 10px 24px rgba(43, 75, 58, 0.12);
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
  border: 1px solid #3d5d49;
  border-radius: 999px;
  background: transparent;
  color: #3d5d49;
  font-family: inherit;
  font-size: 13.5px;
  padding: 10px 14px;
  cursor: pointer;
  white-space: nowrap;
}

.guide-button--primary {
  background: #2d6a4f;
  border-color: #2d6a4f;
  color: #fffdf5;
}

.guide-button--primary:active {
  background: #1b4332;
}

.guide-button--ghost {
  border-color: #dfe5d9;
  color: #445c4e;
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
