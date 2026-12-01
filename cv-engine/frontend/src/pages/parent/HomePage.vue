<script setup lang="ts">
// Parent home (Spec 04, Wave 6 commercial polish): real portrait hero with
// trust badges, the eight video categories as icon cards (2 cols mobile /
// 4 cols desktop), the calm-audio card with a real photo, and the toolbox
// with real tool images. Browsing is always free; the balance shown above the
// talk button comes from GET /catalog/home and is never deducted here.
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

// Four linear trust micro-badges under the hero CTA.
const TRUST_BADGES: { icon: string; labelKey: string }[] = [
  { icon: 'shield', labelKey: 'parent.home.trustPro' },
  { icon: 'bulb', labelKey: 'parent.home.trustPractical' },
  { icon: 'heart', labelKey: 'parent.home.trustWarm' },
  { icon: 'globe', labelKey: 'parent.home.trustBilingual' },
]

// Linear icon paths per video category code; the last path set is the
// fallback for codes the seed catalog may add later.
const CATEGORY_ICONS: Record<string, string[]> = {
  emotion_behavior: ['M12 20.5 4.8 13a4.7 4.7 0 0 1 7.2-6l.5.5.5-.5a4.7 4.7 0 0 1 7.2 6Z'],
  sleep: ['M20 14.5A8.5 8.5 0 0 1 9.5 4a8.5 8.5 0 1 0 10.5 10.5Z'],
  learning: ['M4 5.5A2.5 2.5 0 0 1 6.5 3H20v15.5H6.5A2.5 2.5 0 0 0 4 21V5.5Z', 'M8 8h8M8 12h5'],
  screen_time: ['M4 5h16v11H4V5Z', 'M9 20h6M12 16v4'],
  communication: ['M4 6.5A2.5 2.5 0 0 1 6.5 4h11A2.5 2.5 0 0 1 20 6.5v6a2.5 2.5 0 0 1-2.5 2.5H9.4L4 19.5V6.5Z'],
  safety: ['M12 3l7 2.5v5.7c0 4.3-2.9 7.4-7 9.3-4.1-1.9-7-5-7-9.3V5.5L12 3Z'],
  self_care: ['M12 3l2.2 5.6L20 10l-4.4 3.6L16.8 20 12 16.8 7.2 20l1.2-6.4L4 10l5.8-1.4L12 3Z'],
  parent_self: ['M15.4 8.4a3.4 3.4 0 1 1-6.8 0 3.4 3.4 0 0 1 6.8 0Z', 'M5 19.6c.8-3.5 3.4-5.5 7-5.5s6.2 2 7 5.5'],
}
const FALLBACK_ICON = ['M12 4a8 8 0 1 1 0 16 8 8 0 0 1 0-16Z']

const TRUST_ICON_PATHS: Record<string, string[]> = {
  shield: ['M12 3l7 2.5v5.7c0 4.3-2.9 7.4-7 9.3-4.1-1.9-7-5-7-9.3V5.5L12 3Z'],
  bulb: ['M9.5 18h5M10 21h4M12 3a6 6 0 0 1 3.5 10.9c-.8.6-1 1.3-1 2.1h-5c0-.8-.2-1.5-1-2.1A6 6 0 0 1 12 3Z'],
  heart: ['M12 20.5 4.8 13a4.7 4.7 0 0 1 7.2-6l.5.5.5-.5a4.7 4.7 0 0 1 7.2 6Z'],
  globe: ['M12 4a8 8 0 1 1 0 16 8 8 0 0 1 0-16Z', 'M4 12h16M12 4c2.2 2.2 3.2 4.9 3.2 8S14.2 17.8 12 20c-2.2-2.2-3.2-4.9-3.2-8S9.8 6.2 12 4Z'],
}

// Real photos for the toolbox cards, matched by row order (the seed ships
// exactly three tools in this order).
const TOOL_IMAGES = [
  '/images/tool-visual-schedule.jpg',
  '/images/tool-behavior-chart.jpg',
  '/images/tool-praise-cards.jpg',
]

function toolImage(index: number): string {
  return TOOL_IMAGES[index % TOOL_IMAGES.length]
}

function categoryIconPaths(code: string): string[] {
  return CATEGORY_ICONS[code] ?? FALLBACK_ICON
}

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
        <figure class="avatar-figure">
          <img
            class="avatar-photo"
            src="/images/dr-minna-chau.jpeg"
            alt=""
            role="img"
            :aria-label="t('parent.home.avatarAlt')"
          >
          <figcaption class="avatar-caption">Dr Minna Chau</figcaption>
        </figure>
        <div class="hero-copy">
          <h1 class="hero-title">Ask Dr Minna</h1>
          <p class="hero-sub">{{ t('parent.home.heroSubtitle') }}</p>
          <div class="talk-entry">
            <p class="minute-note">
              <strong>{{ t('parent.home.minuteNote', { n: remaining }) }}</strong>
              <small v-if="ruleNote">{{ ruleNote }}</small>
            </p>
            <button type="button" class="talk-button" @click="openTalk">
              {{ t('parent.home.talkButton') }}
            </button>
          </div>
          <ul class="trust-row" :aria-label="t('parent.home.trustAria')">
            <li v-for="badge in TRUST_BADGES" :key="badge.labelKey" class="trust-badge">
              <svg class="trust-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
                <path v-for="(d, i) in TRUST_ICON_PATHS[badge.icon]" :key="i" :d="d" />
              </svg>
              <span>{{ t(badge.labelKey) }}</span>
            </li>
          </ul>
          <button type="button" class="listen-chip plan-chip" @click="openPlan">
            {{ t('parent.home.myPlan') }}
          </button>
        </div>
      </section>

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
            <svg class="topic-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
              <path v-for="(d, i) in categoryIconPaths(item.category_code)" :key="i" :d="d" />
            </svg>
            <span class="topic-label">{{ categoryLabel(item) }}</span>
            <span class="topic-duration">{{ formatDuration(item.duration_sec) }}</span>
          </button>
        </nav>
      </section>

      <!-- Block 2: calm audio; real photo, big green play button, lengths beside titles -->
      <section class="block audio-block">
        <img class="audio-photo" src="/images/calm-headphones.jpg" alt="" aria-hidden="true">
        <h2 class="block-title">{{ t('parent.audio.title') }}</h2>
        <p class="block-copy">{{ t('parent.audio.copy') }}</p>
        <p v-if="catalog.audio_calm.length === 0" class="empty-text">
          {{ t('parent.home.audioEmpty') }}
        </p>
        <template v-else>
          <button type="button" class="audio-play" @click="openAudio(catalog.audio_calm[0]?.id)">
            <svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
              <path d="M8.5 5.5 18 12l-9.5 6.5Z" />
            </svg>
            <span>{{ t('parent.audio.listen') }}</span>
          </button>
          <button
            v-if="!audioOpen"
            type="button"
            class="listen-chip"
            @click="audioOpen = true"
          >
            {{ t('parent.home.audioListToggle') }}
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
            <li v-for="(item, index) in catalog.toolbox" :key="item.id">
              <button type="button" class="tool-row" @click="openToolbox(item.id)">
                <img class="tool-photo" :src="toolImage(index)" alt="" aria-hidden="true">
                <span class="tool-body">
                  <span class="tool-name">{{ itemTitle(item) }}</span>
                  <span class="tool-meta">
                    <span>{{ t('parent.toolbox.demoLabel') }}</span>
                    <span class="topic-duration">{{ formatDuration(item.duration_sec) }}</span>
                  </span>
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
  max-width: 480px;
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
  grid-template-columns: 132px minmax(0, 1fr);
  align-items: start;
  gap: 14px;
  border-radius: 20px;
  background: linear-gradient(115deg, #e4eddd, #f3eddf 74%, #eceee7);
  padding: 16px 14px;
}

.hero-title {
  margin: 0 0 6px;
  font-size: 25px;
  line-height: 1.05;
  font-weight: 600;
  color: #294d39;
}

.hero-sub {
  margin: 0 0 10px;
  font-size: 12.5px;
  line-height: 1.6;
  color: #6b7a6f;
}

.avatar-figure {
  margin: 0;
  text-align: center;
}

.avatar-photo {
  width: 124px;
  height: 148px;
  object-fit: cover;
  border-radius: 18px;
  box-shadow: 0 10px 24px rgba(43, 75, 58, 0.18);
  display: block;
}

.avatar-caption {
  margin: 6px 0 0;
  font-size: 10.5px;
  letter-spacing: 0.1em;
  color: #6b7a6f;
}

.talk-entry {
  background: #fffdf5;
  border: 1px solid #dfe5d9;
  border-radius: 16px;
  padding: 12px 12px 12px;
}

.minute-note {
  margin: 0 0 10px;
  text-align: left;
}

.minute-note strong {
  display: block;
  font-size: 14px;
  color: #294d39;
}

.minute-note small {
  display: block;
  margin-top: 4px;
  font-size: 11.5px;
  line-height: 1.6;
  color: #6b7a6f;
}

.talk-button {
  width: 100%;
  border: none;
  border-radius: 999px;
  padding: 12px 16px;
  font-size: 15px;
  font-family: inherit;
  color: #fffdf5;
  background: #2d6a4f;
  cursor: pointer;
}

.talk-button:active {
  background: #1b4332;
}

.trust-row {
  list-style: none;
  margin: 12px 0 0;
  padding: 0;
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 6px 10px;
}

.trust-badge {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 11.5px;
  color: #445c4e;
  white-space: nowrap;
}

.trust-icon {
  width: 15px;
  height: 15px;
  flex: none;
  color: #2d6a4f;
}

.plan-chip {
  margin-top: 12px;
  width: 100%;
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
  padding: 10px 18px;
  font-family: inherit;
  font-size: 13.5px;
  font-weight: 600;
  color: #fffdf5;
  background: #2d6a4f;
  cursor: pointer;
}

.listen-chip:active {
  background: #1b4332;
}

.block {
  margin-top: 24px;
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
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px;
}

.topic-card {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 7px;
  text-align: left;
  border: 1px solid #dfe5d9;
  border-radius: 16px;
  background: #fffdf5;
  padding: 14px 12px 11px;
  font-family: inherit;
  cursor: pointer;
}

.topic-card:active {
  border-color: #2d6a4f;
}

.topic-icon {
  width: 26px;
  height: 26px;
  color: #2d6a4f;
}

.topic-card .topic-label {
  font-size: 13px;
  line-height: 1.4;
  color: #294d39;
  font-weight: 600;
}

.topic-card .topic-duration {
  font-size: 10.5px;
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
  font-size: 11px;
  color: #6b7a6f;
}

.audio-block {
  border-radius: 20px;
  background: linear-gradient(115deg, #e4eddd, #f3eddf 74%, #e9dfc9);
  padding: 16px;
}

.audio-block .block-title {
  margin-bottom: 4px;
}

.audio-photo {
  width: 100%;
  height: 132px;
  object-fit: cover;
  border-radius: 16px;
  display: block;
  margin-bottom: 12px;
}

.audio-play {
  display: inline-flex;
  align-items: center;
  gap: 10px;
  border: none;
  border-radius: 999px;
  background: #2d6a4f;
  color: #fffdf5;
  font-family: inherit;
  font-size: 14px;
  font-weight: 600;
  padding: 11px 22px 11px 14px;
  cursor: pointer;
}

.audio-play:active {
  background: #1b4332;
}

.audio-play svg {
  width: 26px;
  height: 26px;
  display: block;
  background: rgba(255, 253, 245, 0.18);
  border-radius: 50%;
  padding: 3px;
  box-sizing: border-box;
}

.audio-play span {
  white-space: nowrap;
}

.audio-block .listen-chip {
  margin-top: 12px;
}

.audio-list li {
  margin: 0;
}

.audio-list {
  margin-top: 12px;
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
  border-radius: 20px;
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
  margin-top: 10px;
}

.tool-row {
  width: 100%;
  display: flex;
  align-items: stretch;
  gap: 12px;
  text-align: left;
  border: 1px solid #e2e4da;
  border-radius: 16px;
  background: #f4f5ef;
  padding: 10px;
  font-family: inherit;
  cursor: pointer;
}

.tool-photo {
  width: 92px;
  height: 68px;
  object-fit: cover;
  border-radius: 12px;
  flex: none;
  display: block;
}

.tool-body {
  flex: 1;
  min-width: 0;
  display: block;
}

.tool-name {
  display: block;
  font-size: 14.5px;
  color: #294d39;
  font-weight: 600;
}

.tool-meta {
  display: flex;
  justify-content: space-between;
  gap: 8px;
  margin-top: 6px;
  font-size: 12px;
  color: #6b7a6f;
}

.footer-nav {
  display: flex;
  gap: 12px;
  margin-top: 24px;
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

/* Desktop: widen the canvas and give the library four wide columns. */
@media (min-width: 900px) {
  .parent-page {
    max-width: 1080px;
    padding: 32px 32px 48px;
  }

  .hero {
    grid-template-columns: 220px minmax(0, 1fr);
    gap: 26px;
    padding: 24px 26px;
    align-items: center;
  }

  .avatar-photo {
    width: 200px;
    height: 230px;
  }

  .hero-title {
    font-size: 34px;
  }

  .hero-sub {
    font-size: 14px;
    max-width: 520px;
  }

  .trust-row {
    grid-template-columns: repeat(4, auto);
    justify-content: start;
    gap: 8px 22px;
  }

  .plan-chip {
    width: auto;
  }

  .topic-grid {
    grid-template-columns: repeat(4, minmax(0, 1fr));
    gap: 14px;
  }

  .topic-card {
    padding: 18px 16px 14px;
    gap: 9px;
  }

  .topic-icon {
    width: 32px;
    height: 32px;
  }

  .audio-block {
    display: grid;
    grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);
    align-items: center;
    gap: 8px 24px;
    padding: 22px 26px;
  }

  .audio-photo {
    grid-row: 1 / span 3;
    height: 100%;
    min-height: 200px;
    margin-bottom: 0;
  }

  .audio-list {
    margin-top: 4px;
  }

  .tool-row {
    align-items: center;
  }

  .tool-photo {
    width: 132px;
    height: 88px;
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
