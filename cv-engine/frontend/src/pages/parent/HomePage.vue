<script setup lang="ts">
// Parent home (WP4.2): rebuilt to follow the customer mockup
// (docs/reports/milestone-1/reference/customer-web/mobile-home.png) — a
// full-bleed portrait hero, one centered minutes card with a single talk CTA
// ("My plan" below it), the eight video categories as colored brand-icon
// cards in a four-column grid, the calm-audio card with its track list always
// visible, the toolbox expanded inline, and a deep-green brand footer.
// Voice and text-chat entries live in the bottom nav (WP4.0), so the hero
// keeps exactly one primary action. Browsing is always free; the balance
// shown above the talk button comes from GET /catalog/home and is never
// deducted here.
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
import ParentHeader from '../../components/parent/ParentHeader.vue'
import portraitUrl from '../../assets/brand/dr-minna-portrait.jpg'

type LoadState = 'loading' | 'ready' | 'error'

const { locale, t } = useI18n()
const router = useRouter()
const zh = computed(() => locale.value.startsWith('zh'))

const state = ref<LoadState>('loading')
const catalog = ref<HomeCatalog | null>(null)
const errorMessage = ref('')

const remaining = computed(() => remainingMinutes(catalog.value?.remaining_seconds ?? 0))
const ruleNote = computed(() =>
  zh.value ? catalog.value?.billing_rule_note_zh || t('parent.home.minuteRule') : t('parent.home.minuteRule'),
)

// Wave 11: the seed ships every video twice (same category, two rows), so the
// raw list painted eight duplicate-looking pairs. Aggregate by
// video_category_order into exactly one entry card per category - icon +
// label - mirroring the library rail logic.
interface CategoryCard {
  code: string
  label: string
}

const videoCategories = computed<CategoryCard[]>(() => {
  const items = catalog.value?.video_library ?? []
  const order = catalog.value?.video_category_order ?? []
  const seen = new Set<string>()
  const cards: CategoryCard[] = []
  for (const code of [...order, ...items.map(item => item.category_code)]) {
    if (!code || seen.has(code)) continue
    const sample = items.find(candidate => candidate.category_code === code)
    if (!sample) continue
    seen.add(code)
    cards.push({
      code,
      label: sample.category_label_zh || code,
    })
  }
  return cards
})

// Colored brand icons per video category code (WP4.2, copied from the
// customer replica assets into public/images/). Keys mirror the backend
// VIDEO_CATEGORY_ORDER exactly (minna/domains/catalog/service.py).
const CATEGORY_IMAGES: Record<string, string> = {
  emotion_behavior: '/images/icon-heart.png',
  adhd_attention: '/images/icon-brain.png',
  autism_spectrum: '/images/icon-puzzle.png',
  learning_difficulty: '/images/icon-book.png',
  screens_games: '/images/icon-monitor.png',
  family_relation: '/images/icon-parents.png',
  school_issues: '/images/icon-cap.png',
  adolescence: '/images/icon-people.png',
}

// Linear icon paths kept as the fallback for categories the brand set does
// not cover (a new backend category must never render as an empty box).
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

function categoryImage(code: string): string | null {
  return CATEGORY_IMAGES[code] ?? null
}

function categoryIconPaths(code: string): string[] {
  return CATEGORY_ICONS[code] ?? FALLBACK_ICON
}

function itemTitle(item: CatalogItem): string {
  return zh.value ? item.title_zh || item.title_en : item.title_en || item.title_zh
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

// Prototype decision: with face-to-face minutes left the talk button opens
// the L3 avatar call prep; at zero it degrades to the free L2 voice page.
function openTalk(): void {
  void router.push(remaining.value > 0 ? '/parent/call-prep' : '/parent/voice')
}

// Spec 16 M-A2: the quick-ask box under the eight categories carries the
// question straight into the text chat as a started conversation.
const quickAsk = ref('')

function askNow(): void {
  const question = quickAsk.value.trim()
  if (!question) return
  quickAsk.value = ''
  void router.push({ path: '/parent/chat', query: { q: question } })
}

function openBilling(): void {
  void router.push('/parent/billing')
}

function openEmergency(): void {
  void router.push('/parent/emergency')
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
  <ParentHeader />
  <main class="parent-page">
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
        <h1 class="sr-only">Ask Dr Minna</h1>
        <figure class="avatar-figure">
          <img
            class="avatar-photo"
            :src="portraitUrl"
            alt=""
            role="img"
            :aria-label="t('parent.home.avatarAlt')"
          >
        </figure>
        <div class="talk-entry">
          <p class="minute-label">{{ t('parent.home.minutesHeading') }}</p>
          <p class="minute-number">
            {{ remaining }}<span class="minute-unit">{{ t('parent.home.minutesUnit') }}</span>
          </p>
          <p v-if="ruleNote" class="minute-rule">{{ ruleNote }}</p>
          <button type="button" class="talk-button" @click="openTalk">
            <svg class="talk-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
              <path d="M12 4.5c4.7 0 8 3 8 6.8 0 3.9-3.3 6.8-8 6.8-.8 0-1.6-.1-2.3-.3L6 19.5l.7-2.9c-1.6-1.2-2.7-3-2.7-5.3 0-3.8 3.3-6.8 8-6.8Z" />
            </svg>
            <span>{{ t('parent.home.talkButton') }}</span>
          </button>
          <button type="button" class="plan-link" @click="openPlan">
            {{ t('parent.home.myPlan') }}
            <span class="plan-arrow" aria-hidden="true">→</span>
          </button>
        </div>
      </section>

      <!-- Block 1: video library, one entry card per category (Wave 11 dedup) -->
      <section class="block">
        <h2 class="block-title">{{ t('parent.home.videoLibTitle') }}</h2>
        <p v-if="videoCategories.length === 0" class="empty-text">
          {{ t('parent.home.videoEmpty') }}
        </p>
        <nav v-else class="topic-grid" :aria-label="t('parent.home.videoLibTitle')" data-testid="home-category-grid">
          <button
            v-for="category in videoCategories"
            :key="category.code"
            type="button"
            class="topic-card"
            data-testid="home-category-card"
            @click="openLibrary(category.code)"
          >
            <img
              v-if="categoryImage(category.code)"
              class="topic-icon topic-icon--img"
              :src="categoryImage(category.code)!"
              alt=""
              aria-hidden="true"
            >
            <svg
              v-else
              class="topic-icon"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              stroke-width="1.5"
              stroke-linecap="round"
              stroke-linejoin="round"
              aria-hidden="true"
            >
              <path v-for="(d, i) in categoryIconPaths(category.code)" :key="i" :d="d" />
            </svg>
            <span class="topic-label">{{ category.label }}</span>
          </button>
        </nav>
      </section>

      <!-- Spec 16 M-A2: quick ask straight into the Dr Minna chat. -->
      <section class="quick-ask">
        <form class="quick-ask-form" @submit.prevent="askNow">
          <input
            v-model="quickAsk"
            class="quick-ask-input"
            type="text"
            data-testid="quick-ask-input"
            :placeholder="t('parent.home.quickAskPlaceholder')"
            :aria-label="t('parent.home.quickAskPlaceholder')"
          >
          <button type="submit" class="quick-ask-button" data-testid="quick-ask-send">
            {{ t('parent.home.quickAskButton') }}
          </button>
        </form>
        <p class="quick-ask-hint">{{ t('parent.home.quickAskHint') }}</p>
      </section>

      <!-- Block 2: calm audio; head row with the photo, track list always open -->
      <section class="block audio-block">
        <div class="audio-head">
          <div class="audio-head-copy">
            <h2 class="block-title">{{ t('parent.audio.title') }}</h2>
            <p class="block-copy">{{ t('parent.audio.copy') }}</p>
          </div>
          <img class="audio-photo" src="/images/calm-headphones.jpg" alt="" aria-hidden="true">
        </div>
        <p v-if="catalog.audio_calm.length === 0" class="empty-text">
          {{ t('parent.home.audioEmpty') }}
        </p>
        <template v-else>
          <ul class="audio-list">
            <li v-for="item in catalog.audio_calm" :key="item.id">
              <button type="button" class="audio-row" @click="openAudio(item.id)">
                <span class="audio-title">{{ itemTitle(item) }}</span>
                <span class="topic-duration">{{ formatDuration(item.duration_sec) }}</span>
              </button>
            </li>
          </ul>
          <button type="button" class="audio-play" @click="openAudio()">
            <svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
              <path d="M8.5 5.5 18 12l-9.5 6.5Z" />
            </svg>
            <span>{{ t('parent.audio.listen') }}</span>
          </button>
        </template>
      </section>

      <!-- Block 3: toolbox, always expanded (customer mockup) -->
      <section class="block toolbox-block">
        <h2 class="block-title">{{ t('parent.toolbox.title') }}</h2>
        <p v-if="catalog.toolbox.length === 0" class="empty-text">
          {{ t('parent.toolbox.empty') }}
        </p>
        <ul v-else class="tool-list">
          <li v-for="(item, index) in catalog.toolbox" :key="item.id">
            <button type="button" class="tool-row" @click="openToolbox(item.id)">
              <img v-if="toolImage(index)" class="tool-photo" :src="toolImage(index)" alt="" aria-hidden="true">
              <span class="tool-name">{{ itemTitle(item) }}</span>
            </button>
          </li>
        </ul>
      </section>

      <footer class="home-footer">
        <p class="footer-brand">Ask Dr Minna</p>
        <nav class="footer-nav" aria-label="Ask Dr Minna">
          <button type="button" class="nav-link" @click="openAudio()">{{ t('parent.home.navAudio') }}</button>
          <button type="button" class="nav-link" @click="openToolbox()">{{ t('parent.home.navToolbox') }}</button>
          <button type="button" class="nav-link" @click="openLibrary('')">{{ t('parent.home.navAllVideos') }}</button>
          <!-- Spec 12: billing and emergency must be reachable from the home
               page so no parent page is an orphan. -->
          <button type="button" class="nav-link" @click="openBilling">{{ t('parent.home.navBilling') }}</button>
          <button type="button" class="nav-link nav-link--sos" @click="openEmergency">{{ t('parent.home.navEmergency') }}</button>
        </nav>
        <p class="footer-emergency">{{ t('parent.home.footerEmergency') }}</p>
      </footer>
    </template>
  </main>
</template>

<style scoped>
.parent-page {
  max-width: 480px;
  margin: 0 auto;
  min-height: 100dvh;
  padding: 12px 16px calc(32px + env(safe-area-inset-bottom, 0px));
  background: var(--color-page);
  color: var(--color-body);
  font-family: 'Noto Serif SC', 'Songti SC', serif;
  box-sizing: border-box;
}

.sr-only {
  position: absolute;
  width: 1px;
  height: 1px;
  margin: -1px;
  padding: 0;
  overflow: hidden;
  clip: rect(0 0 0 0);
  white-space: nowrap;
  border: 0;
}

/* Hero: full-bleed portrait above the centered minutes card. */
.hero {
  display: grid;
  gap: 14px;
}

.avatar-figure {
  margin: 0;
}

.avatar-photo {
  width: 100%;
  aspect-ratio: 2 / 1;
  object-fit: cover;
  border-radius: 20px;
  box-shadow: 0 10px 24px rgba(43, 75, 58, 0.16);
  display: block;
}

.talk-entry {
  background: var(--color-card);
  border: 1px solid var(--color-border);
  border-radius: 20px;
  padding: 20px 16px 16px;
  text-align: center;
}

.minute-label {
  margin: 0;
  font-size: 13.5px;
  color: var(--color-secondary);
}

.minute-number {
  margin: 6px 0 10px;
  font-size: 44px;
  line-height: 1.1;
  font-weight: 600;
  color: var(--color-heading);
}

.minute-unit {
  margin-left: 8px;
  font-size: 17px;
  font-weight: 600;
  color: var(--color-body);
}

.minute-rule {
  margin: 0 auto 14px;
  max-width: 300px;
  font-size: 11.5px;
  line-height: 1.7;
  color: var(--color-secondary);
}

.talk-button {
  width: 100%;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 8px;
  border: none;
  border-radius: 999px;
  padding: 13px 6px;
  font-size: 14px;
  font-family: inherit;
  color: var(--color-card);
  background: var(--color-primary);
  cursor: pointer;
  /* 375px single line: the label never wraps (full-width card fits the zh
     label with headroom for wider serif fonts). */
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.talk-button:active {
  background: var(--color-primary-active);
}

.talk-icon {
  width: 17px;
  height: 17px;
  flex: none;
}

.plan-link {
  margin-top: 14px;
  border: none;
  background: transparent;
  font-family: inherit;
  font-size: 13.5px;
  font-weight: 600;
  color: var(--color-body);
  text-decoration: underline;
  text-underline-offset: 4px;
  cursor: pointer;
}

.plan-arrow {
  margin-left: 4px;
}

.block {
  margin-top: 26px;
}

.block-title {
  margin: 0 0 12px;
  font-size: 18px;
  color: var(--color-heading);
  font-weight: 600;
}

/* Eight categories in a four-column grid, like the customer mockup. */
.topic-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 8px;
}

.topic-card {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: flex-start;
  gap: 8px;
  text-align: center;
  border: 1px solid var(--color-border);
  border-radius: 16px;
  background: var(--color-card);
  padding: 14px 6px 12px;
  font-family: inherit;
  cursor: pointer;
}

.topic-card:active {
  border-color: var(--color-primary);
}

.topic-icon {
  width: 30px;
  height: 30px;
  color: var(--color-primary);
}

.topic-icon--img {
  object-fit: contain;
}

.topic-card .topic-label {
  font-size: 11.5px;
  line-height: 1.45;
  color: var(--color-body);
  font-weight: 600;
  min-width: 0;
}

.block-copy {
  margin: 0;
  font-size: 13px;
  line-height: 1.6;
  color: var(--color-secondary);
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
  color: var(--color-secondary);
}

/* Quick ask (Spec 16 M-A2): warm input card under the eight categories. */
.quick-ask {
  margin-top: 20px;
}

.quick-ask-form {
  display: flex;
  gap: 8px;
}

.quick-ask-input {
  flex: 1;
  min-width: 0;
  border: 1px solid var(--color-border);
  border-radius: 999px;
  background: var(--color-card);
  padding: 12px 16px;
  font-family: inherit;
  font-size: 13.5px;
  color: var(--color-body);
  outline: none;
}

.quick-ask-input:focus {
  border-color: var(--color-primary);
}

.quick-ask-button {
  flex: none;
  border: none;
  border-radius: 999px;
  background: var(--color-primary);
  color: var(--color-card);
  font-family: inherit;
  font-size: 13.5px;
  font-weight: 600;
  padding: 12px 20px;
  cursor: pointer;
  white-space: nowrap;
}

.quick-ask-button:active {
  background: var(--color-primary-active);
}

.quick-ask-hint {
  margin: 8px 0 0;
  font-size: 11.5px;
  color: var(--color-secondary);
}

.audio-block {
  border-radius: 20px;
  background: linear-gradient(115deg, #e4eddd, #f3eddf 74%, #e9dfc9);
  padding: 16px;
}

.audio-head {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  align-items: center;
  gap: 12px;
  margin-bottom: 12px;
}

.audio-head .block-title {
  margin-bottom: 4px;
}

.audio-photo {
  width: 118px;
  height: 84px;
  object-fit: cover;
  border-radius: 14px;
  display: block;
}

.audio-list li {
  margin: 0;
}

.audio-list {
  margin-bottom: 14px;
}

.audio-row {
  width: 100%;
  display: flex;
  align-items: center;
  gap: 8px;
  background: var(--color-card);
  border: 1px solid var(--color-border);
  border-radius: 14px;
  padding: 10px 12px;
  font-family: inherit;
  text-align: left;
  cursor: pointer;
}

.audio-title {
  flex: 1;
  font-size: 14px;
  color: var(--color-body);
  text-align: left;
  min-width: 0;
}

/* Same centered pill family as the mockup's "listen" action. */
.audio-play {
  margin: 0 auto;
  display: flex;
  align-items: center;
  gap: 10px;
  border: none;
  border-radius: 999px;
  background: var(--color-primary);
  color: var(--color-card);
  font-family: inherit;
  font-size: 13.5px;
  font-weight: 600;
  padding: 11px 24px 11px 18px;
  cursor: pointer;
}

.audio-play:active {
  background: var(--color-primary-active);
}

.audio-play svg {
  width: 24px;
  height: 24px;
  display: block;
  background: rgba(255, 253, 245, 0.18);
  border-radius: 50%;
  padding: 3px;
  box-sizing: border-box;
}

.audio-play span {
  white-space: nowrap;
}

.ghost-button {
  border: 1px solid var(--color-border);
  border-radius: 999px;
  background: transparent;
  color: var(--color-secondary);
  font-family: inherit;
  font-size: 13px;
  padding: 7px 14px;
  cursor: pointer;
}

.ghost-button:active {
  background: rgba(61, 93, 73, 0.1);
}

.toolbox-block {
  border: 1px solid var(--color-border);
  border-radius: 20px;
  background: var(--color-card);
  padding: 16px;
}

.tool-list li {
  margin: 0;
}

.tool-row {
  width: 100%;
  display: flex;
  align-items: center;
  gap: 14px;
  text-align: left;
  border: 1px solid var(--color-border);
  border-radius: 16px;
  background: var(--color-panel);
  padding: 10px;
  font-family: inherit;
  cursor: pointer;
}

.tool-photo {
  width: 45%;
  max-width: 150px;
  aspect-ratio: 8 / 5;
  object-fit: cover;
  border-radius: 12px;
  flex: none;
  display: block;
}

.tool-name {
  flex: 1;
  min-width: 0;
  font-size: 15px;
  line-height: 1.5;
  color: var(--color-body);
  font-weight: 600;
}

/* Deep-green brand footer, like the customer mockup. */
.home-footer {
  margin: 28px -16px calc(-32px - env(safe-area-inset-bottom, 0px));
  padding: 24px 20px calc(28px + env(safe-area-inset-bottom, 0px));
  background: var(--color-primary);
  color: rgba(255, 253, 245, 0.92);
  text-align: center;
}

.footer-brand {
  margin: 0 0 12px;
  font-size: 20px;
  font-weight: 600;
  letter-spacing: 0.02em;
}

.footer-nav {
  display: flex;
  flex-wrap: wrap;
  gap: 10px 16px;
  justify-content: center;
}

.nav-link {
  border: none;
  background: transparent;
  font-family: inherit;
  font-size: 13px;
  color: rgba(255, 253, 245, 0.92);
  text-decoration: underline;
  text-underline-offset: 3px;
  cursor: pointer;
}

.nav-link--sos {
  font-weight: 600;
}

.footer-emergency {
  margin: 14px auto 0;
  max-width: 340px;
  font-size: 11px;
  line-height: 1.7;
  color: rgba(255, 253, 245, 0.75);
}

.state-block {
  padding: 32px 0;
  text-align: center;
}

.skeleton {
  border-radius: 12px;
  background: var(--color-panel);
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
  color: var(--color-secondary);
}

.empty-text {
  margin: 0;
  font-size: 13px;
  color: var(--color-secondary);
}

/* Desktop: wider canvas, portrait beside the minutes card, four wide
   category columns. */
@media (min-width: 900px) {
  .parent-page {
    max-width: 1080px;
    padding: 24px 32px 48px;
  }

  .hero {
    grid-template-columns: minmax(0, 6fr) minmax(0, 5fr);
    align-items: stretch;
    gap: 24px;
  }

  .avatar-photo {
    height: 100%;
    aspect-ratio: auto;
    min-height: 320px;
  }

  .talk-entry {
    display: grid;
    align-content: center;
    justify-items: center;
    padding: 28px 26px;
  }

  .minute-number {
    font-size: 56px;
  }

  .talk-button {
    width: 100%;
    max-width: 360px;
  }

  .topic-grid {
    gap: 14px;
  }

  .topic-card {
    padding: 18px 12px 14px;
    gap: 10px;
  }

  .topic-icon {
    width: 36px;
    height: 36px;
  }

  .topic-card .topic-label {
    font-size: 13px;
  }

  .audio-block {
    display: grid;
    grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);
    align-items: start;
    gap: 8px 24px;
    padding: 22px 26px;
  }

  .audio-head {
    grid-column: 1;
    grid-template-columns: 1fr;
    margin-bottom: 0;
  }

  .audio-photo {
    grid-column: 2;
    grid-row: 1;
    width: 100%;
    height: 132px;
  }

  .audio-list {
    grid-column: 1;
    margin-bottom: 0;
  }

  .audio-play {
    grid-column: 1;
    justify-self: start;
  }

  .tool-row {
    gap: 20px;
  }

  .tool-photo {
    max-width: 180px;
  }

  .home-footer {
    margin: 32px -32px -48px;
    padding-bottom: 40px;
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
