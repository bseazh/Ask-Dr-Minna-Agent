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
import ParentHeader from '../../components/parent/ParentHeader.vue'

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

// Wave 11: the seed ships every video twice (same category, two rows), so the
// raw list painted eight duplicate-looking pairs. Aggregate by
// video_category_order into exactly one entry card per category - icon +
// label + "N micro-lessons" - mirroring the library rail logic.
interface CategoryCard {
  code: string
  label: string
  count: number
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
      count: items.filter(item => item.category_code === code).length,
    })
  }
  return cards
})

// Four linear trust micro-badges under the hero CTA.
const TRUST_BADGES: { icon: string; labelKey: string }[] = [
  { icon: 'shield', labelKey: 'parent.home.trustPro' },
  { icon: 'bulb', labelKey: 'parent.home.trustPractical' },
  { icon: 'heart', labelKey: 'parent.home.trustWarm' },
  { icon: 'globe', labelKey: 'parent.home.trustBilingual' },
]

// Linear icon paths per video category code. Keys mirror the backend
// VIDEO_CATEGORY_ORDER exactly (minna/domains/catalog/service.py) so every
// category gets its own semantic icon instead of the fallback circle.
const CATEGORY_ICONS: Record<string, string[]> = {
  // 情绪与行为 — heart
  emotion_behavior: ['M12 20.5 4.8 13a4.7 4.7 0 0 1 7.2-6l.5.5.5-.5a4.7 4.7 0 0 1 7.2 6Z'],
  // ADHD 注意力问题 — target rings
  adhd_attention: ['M12 4a8 8 0 1 1 0 16 8 8 0 0 1 0-16Z', 'M12 8.6a3.4 3.4 0 1 1 0 6.8 3.4 3.4 0 0 1 0-6.8Z'],
  // 自闭谱系 — spectrum arcs
  autism_spectrum: ['M4 18.5a8 8 0 0 1 16 0', 'M7.6 18.5a4.4 4.4 0 0 1 8.8 0', 'M11 18.5a1 1 0 0 1 2 0'],
  // 学习困难 — open book
  learning_difficulty: ['M12 6.8C10.1 5.3 7.6 4.7 4.5 4.7v13c3.1 0 5.6.6 7.5 2.1 1.9-1.5 4.4-2.1 7.5-2.1v-13c-3.1 0-5.6.6-7.5 2.1Z', 'M12 6.8v13'],
  // 电子产品与游戏 — screen with game D-pad
  screens_games: ['M4 5h16v11H4V5Z', 'M9 20h6M12 16v4', 'M8.5 10.5h3M10 9v3'],
  // 亲子关系 — parent & child
  family_relation: ['M8.6 7.4a2.5 2.5 0 1 1-5 0 2.5 2.5 0 0 1 5 0Z', 'M2.6 18.8c.5-3 2.7-4.7 6-4.7s5.5 1.7 6 4.7', 'M17.7 11.3a1.9 1.9 0 1 1-3.8 0 1.9 1.9 0 0 1 3.8 0Z', 'M14.6 18.8c.3-1.9 1.6-3 3.5-3 1.3 0 2.3.5 2.9 1.3'],
  // 学校问题 — graduation cap
  school_issues: ['M12 5 2.5 9.3 12 13.6l9.5-4.3L12 5Z', 'M6.5 11.4v3.8c0 1.3 2.5 2.5 5.5 2.5s5.5-1.2 5.5-2.5v-3.8', 'M21.5 9.3v4.5'],
  // 青春期 — growth arrow
  adolescence: ['M4 19l5.3-5.6 3.4 3.4L19 10.6', 'M14.8 10h4.4v4.5'],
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

function openVoice(): void {
  void router.push('/parent/voice')
}

function openTextChat(): void {
  void router.push('/parent/chat')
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
            <!-- Secondary entries so voice and text chat stay reachable even
                 when the primary button targets the avatar call. -->
            <div class="alt-chat-row">
              <button type="button" class="alt-chat" @click="openVoice">
                {{ t('parent.home.freeVoice') }}
              </button>
              <button type="button" class="alt-chat alt-chat--text" @click="openTextChat">
                {{ t('parent.home.textChat') }}
              </button>
            </div>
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

      <!-- Block 1: video library, one entry card per category (Wave 11 dedup) -->
      <section class="block">
        <h2 class="block-title library-title">{{ t('parent.home.videoLibTitle') }}</h2>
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
            <svg class="topic-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
              <path v-for="(d, i) in categoryIconPaths(category.code)" :key="i" :d="d" />
            </svg>
            <span class="topic-label">{{ category.label }}</span>
            <span class="topic-duration">{{ t('parent.home.categoryCount', { n: category.count }) }}</span>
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
                <img v-if="toolImage(index)" class="tool-photo" :src="toolImage(index)" alt="" aria-hidden="true">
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
        <!-- Spec 12: billing and emergency must be reachable from the home
             page so no parent page is an orphan. -->
        <button type="button" class="nav-link" @click="openBilling">{{ t('parent.home.navBilling') }}</button>
        <button type="button" class="nav-link nav-link--sos" @click="openEmergency">{{ t('parent.home.navEmergency') }}</button>
      </nav>
    </template>
  </main>
</template>

<style scoped>
.parent-page {
  max-width: 480px;
  margin: 0 auto;
  min-height: 100dvh;
  padding: 20px 16px calc(32px + env(safe-area-inset-bottom, 0px));
  background: var(--color-page);
  color: var(--color-body);
  font-family: 'Noto Serif SC', 'Songti SC', serif;
  box-sizing: border-box;
}

.page-mark {
  margin: 0 0 12px;
  font-family: 'Azeret Mono', ui-monospace, monospace;
  font-size: 11px;
  letter-spacing: 0.18em;
  text-transform: uppercase;
  color: var(--color-secondary);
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
  color: var(--color-heading);
}

.hero-sub {
  margin: 0 0 10px;
  font-size: 12.5px;
  line-height: 1.6;
  color: var(--color-secondary);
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
  color: var(--color-secondary);
}

.talk-entry {
  background: var(--color-card);
  border: 1px solid var(--color-border);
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
  color: var(--color-body);
}

.minute-note small {
  display: block;
  margin-top: 4px;
  font-size: 11.5px;
  line-height: 1.6;
  color: var(--color-secondary);
}

.talk-button {
  width: 100%;
  border: none;
  border-radius: 999px;
  padding: 13px 6px;
  font-size: 13.5px;
  font-family: inherit;
  color: var(--color-card);
  background: var(--color-primary);
  cursor: pointer;
  /* 375px single line: the label never wraps (143px hero column fits the
     zh label with headroom for wider serif fonts). */
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.talk-button:active {
  background: var(--color-primary-active);
}

.alt-chat-row {
  display: grid;
  /* minmax(0,1fr): keep nowrap en labels from stretching the track past 375px. */
  grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);
  gap: 8px;
  margin-top: 8px;
}

.alt-chat {
  border: 1px solid var(--color-border);
  border-radius: 999px;
  background: transparent;
  color: var(--color-secondary);
  font-family: inherit;
  font-size: 13px;
  padding: 10px 8px;
  cursor: pointer;
  /* Wave 15 (Spec 19): wrap instead of ellipsis — on 390px phones the
     six-character zh label used to clip to "免费话…". */
  white-space: normal;
  line-height: 1.45;
  min-width: 0;
  overflow: hidden;
}

.alt-chat:active {
  background: rgba(61, 93, 73, 0.1);
}

.alt-chat--text {
  border-color: var(--color-border);
  color: var(--color-body);
}

.trust-row {
  list-style: none;
  margin: 12px 0 0;
  padding: 0;
  display: grid;
  /* minmax(0,1fr): nowrap en badge labels must not stretch past 375px. */
  grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);
  gap: 6px 10px;
}

.trust-badge {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 11.5px;
  color: var(--color-body);
  /* Wave 15 (Spec 19): wrap on narrow phones instead of clipping the en
     labels ("Professional" used to shrink to "Professio…"). */
  white-space: normal;
  line-height: 1.4;
  min-width: 0;
}

.trust-badge span {
  min-width: 0;
}

.trust-icon {
  width: 15px;
  height: 15px;
  flex: none;
  color: var(--color-primary);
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
  border-radius: 999px;
  padding: 11px 20px;
  font-family: inherit;
  font-size: 13.5px;
  font-weight: 600;
  color: var(--color-card);
  background: var(--color-primary);
  cursor: pointer;
}

.listen-chip:active {
  background: var(--color-primary-active);
}

.block {
  margin-top: 24px;
}

.block-title {
  margin: 0 0 10px;
  font-size: 18px;
  color: var(--color-heading);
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
  border: 1px solid var(--color-border);
  border-radius: 16px;
  background: var(--color-card);
  padding: 14px 12px 11px;
  font-family: inherit;
  cursor: pointer;
}

.topic-card:active {
  border-color: var(--color-primary);
}

.topic-icon {
  width: 26px;
  height: 26px;
  color: var(--color-primary);
}

.topic-card .topic-label {
  font-size: 13px;
  line-height: 1.4;
  color: var(--color-body);
  font-weight: 600;
}

.topic-card .topic-duration {
  font-size: 10.5px;
}

.block-copy {
  margin: 0 0 10px;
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

/* Quick ask (Spec 16 M-A2): warm input card under the eight categories. */
.quick-ask {
  margin-top: 18px;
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

.topic-duration {
  font-family: 'Azeret Mono', ui-monospace, monospace;
  font-size: 11px;
  color: var(--color-secondary);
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

/* Same pill height and radius as .listen-chip so the two actions of the
   "for the tired you" block read as one family (Wave 11 polish). */
.audio-play {
  display: inline-flex;
  align-items: center;
  gap: 10px;
  border: none;
  border-radius: 999px;
  background: var(--color-primary);
  color: var(--color-card);
  font-family: inherit;
  font-size: 13.5px;
  font-weight: 600;
  padding: 11px 20px 11px 16px;
  cursor: pointer;
}

.audio-play:active {
  background: var(--color-primary-active);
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
  border: 1px solid var(--color-border);
  border-radius: 16px;
  background: var(--color-panel);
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
  color: var(--color-body);
  font-weight: 600;
}

.tool-meta {
  display: flex;
  justify-content: space-between;
  gap: 8px;
  margin-top: 6px;
  font-size: 12px;
  color: var(--color-secondary);
}

.footer-nav {
  display: flex;
  flex-wrap: wrap;
  gap: 10px 16px;
  margin-top: 24px;
  justify-content: center;
}

.nav-link {
  border: none;
  background: transparent;
  font-family: inherit;
  font-size: 13px;
  color: var(--color-body);
  text-decoration: underline;
  text-underline-offset: 3px;
  cursor: pointer;
}

.nav-link--sos {
  color: var(--color-urgent);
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
