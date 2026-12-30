<script setup lang="ts">
// Parent home — UI 对齐 07_WEBSITE 一比一改版（Task B1，d01–d05 / m01–m02）。
// 版式（对照 diff-report §5.1 逐条修）：
//   d01/m01 hero：桌面=左标题+分钟卡、右满幅 Dr Minna 照片（radial mask 融入
//     奶油底）；移动=m01 照片卡在上、分钟卡在下（大数字居中）。
//   d02/m01 育儿视频库：固定八格参考瓦片（参考 icon-*.png 图标 + 逐字文案），
//     每格深链 /parent/library?category=<真实分类 code>。
//   d03/m02 给疲惫的你：照片带 + 真实音频目录前 2 条（标题走现有 itemTitle
//     清洗逻辑——即 title_zh/title_en 原样，不自造新清洗）+「听一听」→
//     /parent/audio（行卡保留 ?item= 深链）。
//   d04/m02 实用工具箱：固定三张 teaser 卡（photo-tool-*.jpg）分别去
//     /parent/manual-schedule（占位）、/parent/toolbox、/parent/checklist（占位）。
//   D3：快捷提问条整体移除（参考没有；文字入口在导航/聊天页）。
//   d05/m02 页脚：App.vue 统一挂 SiteFooter，页面自身不再有页脚。
//   分钟卡主按钮「和 Dr Minna 聊聊」：先弹模式选择框（TalkModeChooser，全站四个同名
//     按钮共用同一个），不再自动分流——见下方 openTalk 注释。
// 断点：与 A2 壳同源，<1280px 一律移动版式（汉堡头），≥1280px 桌面版式——
// 不再出现「汉堡头 + 桌面身」的错配（AM8）。
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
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
import TalkModeChooser from '../../components/parent/TalkModeChooser.vue'
import { talkModeTarget, type TalkMode } from '../../utils/talkMode'
// 参考资产（A1 拷入 src/assets/ref，保留参考原名）。
import d01PortraitUrl from '../../assets/ref/d01-portrait.jpg'
import m01PortraitUrl from '../../assets/ref/m01-portrait.jpg'
import d03PhotoUrl from '../../assets/ref/d03-photo.jpg'
import m02HeadphonesUrl from '../../assets/ref/m02-headphones.jpg'
import photoToolScheduleUrl from '../../assets/ref/photo-tool-schedule.jpg'
import photoToolBehaviourUrl from '../../assets/ref/photo-tool-behaviour.jpg'
import photoToolChecklistUrl from '../../assets/ref/photo-tool-checklist.jpg'
import iconHeartUrl from '../../assets/ref/icon-heart.png'
import iconBrainUrl from '../../assets/ref/icon-brain.png'
import iconPuzzleUrl from '../../assets/ref/icon-puzzle.png'
import iconBookUrl from '../../assets/ref/icon-book.png'
import iconMonitorUrl from '../../assets/ref/icon-monitor.png'
import iconParentsUrl from '../../assets/ref/icon-parents.png'
import iconCapUrl from '../../assets/ref/icon-cap.png'
import iconGroupUrl from '../../assets/ref/icon-group.png'

type LoadState = 'loading' | 'ready' | 'error'

const { locale, t } = useI18n()
const router = useRouter()
const zh = computed(() => locale.value.startsWith('zh'))

const state = ref<LoadState>('loading')
const catalog = ref<HomeCatalog | null>(null)
const errorMessage = ref('')

const remaining = computed(() => remainingMinutes(catalog.value?.remaining_seconds ?? 0))
const ruleNote = computed(() =>
  locale.value === 'zh-CN'
    ? catalog.value?.billing_rule_note_zh || t('parent.home.minuteRule')
    : t('parent.home.minuteRule'),
)

// 视口断点与 App.vue / ParentHeader 同源（<1280 移动版式），决定 hero 用
// m01 竖裁照片还是 d01 横幅照片、疲惫带用耳机图还是 d03 横幅照片。
const MOBILE_QUERY = '(max-width: 1279px)'
const isMobileViewport = ref(false)
let mediaQuery: MediaQueryList | null = null

function onMediaChange(event: MediaQueryListEvent): void {
  isMobileViewport.value = event.matches
}

const heroPhoto = computed(() => (isMobileViewport.value ? m01PortraitUrl : d01PortraitUrl))
const tiredPhoto = computed(() => (isMobileViewport.value ? m02HeadphonesUrl : d03PhotoUrl))

// d02/m01：固定八格（顺序=参考稿），code 是后端真实 VIDEO_CATEGORY_ORDER
// 的键（minna-core/domains/catalog/service.py），文案=i18n 参考逐字值。
const CATEGORY_TILES = [
  { code: 'emotion_behavior', icon: iconHeartUrl, labelKey: 'parent.home.catEmotion' },
  { code: 'adhd_attention', icon: iconBrainUrl, labelKey: 'parent.home.catAdhd' },
  { code: 'autism_spectrum', icon: iconPuzzleUrl, labelKey: 'parent.home.catAutism' },
  { code: 'learning_difficulty', icon: iconBookUrl, labelKey: 'parent.home.catLearning' },
  { code: 'screens_games', icon: iconMonitorUrl, labelKey: 'parent.home.catScreens' },
  { code: 'family_relation', icon: iconParentsUrl, labelKey: 'parent.home.catFamily' },
  { code: 'school_issues', icon: iconCapUrl, labelKey: 'parent.home.catSchool' },
  { code: 'adolescence', icon: iconGroupUrl, labelKey: 'parent.home.catAdolescence' },
] as const

// d04/m02：固定三张 teaser（参考稿顺序），manual-schedule/checklist 在
// C3/C4 建成前是居中「建设中」占位页。
const TOOL_TEASERS = [
  { photo: photoToolScheduleUrl, labelKey: 'parent.home.toolSchedule', path: '/parent/manual-schedule' },
  { photo: photoToolBehaviourUrl, labelKey: 'parent.home.toolBehaviour', path: '/parent/toolbox' },
  { photo: photoToolChecklistUrl, labelKey: 'parent.home.toolChecklist', path: '/parent/checklist' },
] as const

// d03/m02：给疲惫的你只取真实目录前 2 条（标题沿用现有 itemTitle 的取词
// 逻辑；测试数据裸名如「W8 放松音频 143215」按数据现状保留，不新造清洗）。
const tiredRows = computed<CatalogItem[]>(() => (catalog.value?.audio_calm ?? []).slice(0, 2))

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

// 「和 Dr Minna 聊聊」先弹模式选择框（产品负责人定案 2026-12-25）：数字人视频通话 /
// 语音对话由家长自己选，选完再跳转（onTalkSelect）。
// 下线：原来的「有分钟去 /parent/call-prep、0 分钟直接去 /parent/voice」自动分流——
// 分钟用完时选择框照常弹出，数字人置灰并写明原因，语音恒可点（判定在 utils/talkMode）。
// 分钟数取目录接口的 remaining_seconds；目录还没加载出来时为 null = 未知，不置灰。
const talkOpen = ref(false)
const talkSeconds = computed(() => catalog.value?.remaining_seconds ?? null)

function openTalk(): void {
  talkOpen.value = true
}

function onTalkSelect(mode: TalkMode): void {
  void router.push(talkModeTarget(mode))
}

function openPlan(): void {
  void router.push('/parent/plan')
}

// LibraryPage 读 ?category=（catalog 域的既定过滤参数），据此深链。
function openLibrary(categoryCode: string): void {
  void router.push({ path: '/parent/library', query: { category: categoryCode } })
}

function openAudio(itemId?: string): void {
  void router.push(itemId ? { path: '/parent/audio', query: { item: itemId } } : '/parent/audio')
}

function openPath(path: string): void {
  void router.push(path)
}

function friendlyError(error: unknown): string {
  const apiError = error as ParentApiError
  if (apiError?.status === 0) return t('u.netOffline')
  return t('u.loadFailed')
}

onMounted(() => {
  mediaQuery = window.matchMedia(MOBILE_QUERY)
  isMobileViewport.value = mediaQuery.matches
  mediaQuery.addEventListener('change', onMediaChange)
  void load()
})

onBeforeUnmount(() => {
  mediaQuery?.removeEventListener('change', onMediaChange)
  mediaQuery = null
})
</script>

<template>
  <ParentHeader />
  <main class="home-page">
    <!-- State: loading -->
    <div v-if="state === 'loading'" class="state-block" aria-busy="true">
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
      <!-- ===== d01 / m01 hero：左文案+分钟卡，右满幅照片（移动端照片在上） ===== -->
      <section class="home-hero">
        <figure class="hero-figure">
          <img class="avatar-photo" :src="heroPhoto" alt="" role="img" :aria-label="t('parent.home.avatarAlt')">
        </figure>
        <div class="hero-copy">
          <h1 class="hero-title">Ask Dr Minna</h1>
          <div class="quota-card" data-testid="home-quota-card">
            <p class="quota-label">{{ t('parent.home.minutesHeading') }}</p>
            <p class="quota-number">
              {{ remaining }}<span class="quota-unit">{{ t('parent.home.minutesUnit') }}</span>
            </p>
            <p class="quota-desc">{{ ruleNote }}</p>
            <button type="button" class="talk-button" @click="openTalk">
              <svg class="talk-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
                <path d="M12 4.5c4.7 0 8 3 8 6.8 0 3.9-3.3 6.8-8 6.8-.8 0-1.6-.1-2.3-.3L6 19.5l.7-2.9c-1.6-1.2-2.7-3-2.7-5.3 0-3.8 3.3-6.8 8-6.8Z" />
              </svg>
              <span>{{ t('parent.home.talkButton') }}</span>
            </button>
            <button type="button" class="plan-link" @click="openPlan">
              {{ t('parent.home.myPlan') }}<span class="plan-arrow" aria-hidden="true">→</span>
            </button>
          </div>
        </div>
      </section>

      <!-- ===== d02 / m01 育儿视频库：固定八格参考瓦片 ===== -->
      <section class="library-section">
        <div class="blob blob--tl" aria-hidden="true"></div>
        <div class="blob blob--tr" aria-hidden="true"></div>
        <div class="blob blob--br" aria-hidden="true"></div>
        <h2 class="library-title">{{ t('parent.home.videoLibTitle') }}</h2>
        <nav class="topic-grid" :aria-label="t('parent.home.videoLibTitle')" data-testid="home-category-grid">
          <button
            v-for="tile in CATEGORY_TILES"
            :key="tile.code"
            type="button"
            class="topic-card"
            data-testid="home-category-card"
            @click="openLibrary(tile.code)"
          >
            <img class="topic-icon topic-icon--img" :src="tile.icon" alt="" aria-hidden="true">
            <span class="topic-label">{{ t(tile.labelKey) }}</span>
          </button>
        </nav>
      </section>

      <!-- ===== d03 / m02 给疲惫的你：照片带 + 前 2 条真实音频 + 听一听 ===== -->
      <section class="tired-section">
        <div class="tired-band">
          <div class="tired-head">
            <div class="tired-head-copy">
              <h2 class="tired-title">{{ t('parent.audio.title') }}</h2>
              <p class="tired-sub">{{ t('parent.audio.copy') }}</p>
            </div>
            <figure class="tired-photo" aria-hidden="true">
              <img :src="tiredPhoto" alt="">
            </figure>
          </div>
          <p v-if="tiredRows.length === 0" class="empty-text">
            {{ t('parent.home.audioEmpty') }}
          </p>
          <template v-else>
            <ul class="tired-rows">
              <li v-for="item in tiredRows" :key="item.id">
                <button type="button" class="tired-row" @click="openAudio(item.id)">
                  <span class="tired-play" aria-hidden="true">
                    <svg viewBox="0 0 24 24" fill="currentColor"><path d="M8.5 5.5 18 12l-9.5 6.5Z" /></svg>
                  </span>
                  <span class="tired-row-title">{{ itemTitle(item) }}</span>
                  <span class="tired-row-duration">{{ formatDuration(item.duration_sec) }}</span>
                </button>
              </li>
            </ul>
            <button type="button" class="listen-cta" data-testid="home-listen" @click="openAudio()">
              {{ t('parent.audio.listen') }}
            </button>
          </template>
        </div>
      </section>

      <!-- ===== d04 / m02 实用工具箱：固定三张 teaser 卡 ===== -->
      <section class="toolbox-section">
        <h2 class="toolbox-title">{{ t('parent.toolbox.title') }}</h2>
        <div class="tool-grid">
          <button
            v-for="teaser in TOOL_TEASERS"
            :key="teaser.path"
            type="button"
            class="tool-teaser"
            @click="openPath(teaser.path)"
          >
            <img class="tool-photo" :src="teaser.photo" alt="" aria-hidden="true">
            <span class="tool-name">{{ t(teaser.labelKey) }}</span>
          </button>
        </div>
      </section>
    </template>

    <!-- 「和 Dr Minna 聊聊」模式选择框：全站四个同名按钮共用的同一个组件（遮罩居中）。 -->
    <TalkModeChooser
      :open="talkOpen"
      :remaining-seconds="talkSeconds"
      @close="talkOpen = false"
      @select="onTalkSelect"
    />
  </main>
</template>

<style scoped>
/* 基础=移动版式（m01/m02，390 设计稿 ÷2 的尺寸）；≥1280 切桌面（d01–d04
   1440 设计稿原尺寸）。颜色/字体一律 token（约束 2）。 */
.home-page {
  min-height: 100dvh;
  background: var(--color-page);
  color: var(--color-body);
  font-family: var(--font-sans);
  box-sizing: border-box;
}

.empty-text {
  margin: 12px 0 0;
  font-size: 13px;
  color: var(--color-secondary);
}

.state-block {
  padding: 32px 16px;
  text-align: center;
}

.skeleton {
  border-radius: 12px;
  background: var(--color-panel);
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

.ghost-button {
  border: 1px solid var(--color-border);
  border-radius: var(--radius-pill);
  background: transparent;
  color: var(--color-secondary);
  font-family: inherit;
  font-size: 13px;
  padding: 7px 14px;
  cursor: pointer;
}

/* ---- m01 hero：照片卡在上，分钟卡在下 ---- */
.home-hero {
  display: flex;
  flex-direction: column;
  gap: 7px;
  padding: 8px 10px 0;
}

.hero-figure {
  margin: 0;
}

.avatar-photo {
  display: block;
  width: 100%;
  aspect-ratio: 742 / 378;
  object-fit: cover;
  border-radius: 8px;
}

.hero-title {
  /* m01 没有大标题（字标在头部）；移动端把 h1 收进可访问性层。 */
  position: absolute;
  width: 1px;
  height: 1px;
  margin: 0;
  overflow: hidden;
  clip-path: inset(50%);
  white-space: nowrap;
}

.quota-card {
  background: var(--color-card);
  border-radius: 8px;
  box-shadow: 0 1px 5px rgba(80, 70, 50, 0.07);
  padding: 15px 12px 20px;
  text-align: center;
}

.quota-label {
  margin: 0;
  font-size: 16px;
  line-height: 22px;
  color: var(--color-heading);
}

.quota-number {
  margin: 11px 0 8px;
  font-size: 33px;
  line-height: 40px;
  font-weight: 700;
  color: var(--color-primary-active);
}

.quota-unit {
  font-size: inherit;
  font-weight: inherit;
  margin-left: 2px;
}

.quota-desc {
  margin: 0 auto;
  max-width: 340px;
  font-size: 11.5px;
  line-height: 17px;
  color: var(--color-muted-soft);
}

.talk-button {
  margin: 14px auto 0;
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 10px;
  width: calc(100% - 33px);
  height: 44px;
  border: none;
  border-radius: 22px;
  background: var(--color-sage-mobile);
  color: var(--color-card);
  font-family: inherit;
  font-size: 15px;
  font-weight: 500;
  cursor: pointer;
  white-space: nowrap;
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
  margin: 14px auto 0;
  display: inline-block;
  border: none;
  background: transparent;
  font-family: inherit;
  font-size: 13px;
  font-weight: 500;
  color: var(--color-primary-active);
  text-decoration: underline;
  text-underline-offset: 3px;
  cursor: pointer;
}

.plan-arrow {
  margin-left: 3px;
}

/* ---- m01 育儿视频库：四列小方卡（图标上、字下） ---- */
.library-section {
  position: relative;
  overflow: hidden;
  padding: 18px 10px 24px;
}

.blob {
  display: none;
}

.library-title {
  position: relative;
  margin: 0 0 13px 3px;
  font-size: 20px;
  line-height: 25px;
  font-weight: 600;
  color: var(--color-heading);
}

.topic-grid {
  position: relative;
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 6px;
}

.topic-card {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 9px;
  min-width: 0;
  border: none;
  border-radius: 7px;
  background: var(--color-card);
  box-shadow: 0 1px 5px rgba(80, 70, 50, 0.07);
  padding: 16px 4px 12px;
  font-family: inherit;
  cursor: pointer;
}

.topic-icon--img {
  width: 29px;
  height: auto;
  max-height: 29px;
  object-fit: contain;
}

.topic-label {
  font-size: 11.5px;
  line-height: 14.5px;
  color: var(--color-heading);
  text-align: center;
  white-space: pre-line;
  word-break: keep-all;
}

/* ---- m02 给疲惫的你：米色照片带在上，行卡与胶囊在其下 ---- */
.tired-section {
  background: linear-gradient(180deg, var(--color-page) 0, var(--color-page-mobile) 24px, var(--color-page-mobile));
  padding-top: 12px;
}

.tired-band {
  position: relative;
}

.tired-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 8px;
  margin: 0 7px;
  padding: 12px 0 12px 14px;
  border-radius: 15px;
  background: var(--color-band-mobile);
  overflow: hidden;
}

.tired-head-copy {
  min-width: 0;
}

.tired-title {
  margin: 0;
  font-size: 17px;
  line-height: 23px;
  font-weight: 600;
  color: var(--color-heading);
}

.tired-sub {
  margin: 4px 0 0;
  font-size: 12.5px;
  line-height: 17px;
  color: var(--color-body);
}

.tired-photo {
  flex: none;
  width: 163px;
  height: 95px;
  margin: -12px 0;
  align-self: center;
  overflow: hidden;
}

.tired-photo img {
  display: block;
  width: 100%;
  height: 100%;
  object-fit: cover;
  /* m02：照片左缘融入米色带。 */
  -webkit-mask-image: linear-gradient(90deg, transparent 0%, black 28%);
  mask-image: linear-gradient(90deg, transparent 0%, black 28%);
}

.tired-rows {
  list-style: none;
  margin: 12px 19px 0;
  padding: 0;
  display: grid;
  gap: 9px;
}

.tired-row {
  width: 100%;
  display: flex;
  align-items: center;
  gap: 12px;
  min-width: 0;
  border: none;
  border-radius: 11px;
  background: var(--color-page-alt);
  box-shadow: 0 1px 5px rgba(80, 70, 50, 0.07);
  padding: 7px 12px 7px 10px;
  font-family: inherit;
  cursor: pointer;
}

.tired-play {
  flex: none;
  width: 28px;
  height: 28px;
  border-radius: 50%;
  background: var(--color-sage-deep);
  color: var(--color-footer-text);
  display: grid;
  place-items: center;
}

.tired-play svg {
  width: 14px;
  height: 14px;
}

.tired-row-title {
  flex: 1;
  min-width: 0;
  font-size: 13px;
  font-weight: 500;
  color: var(--color-heading);
  text-align: left;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.tired-row-duration {
  flex: none;
  font-size: 12px;
  color: var(--color-muted-soft);
}

.listen-cta {
  display: block;
  margin: 18px auto 0;
  height: 33px;
  padding: 0 34px;
  border: none;
  border-radius: 17px;
  background: var(--color-sage-deep);
  color: var(--color-footer-text);
  font-family: inherit;
  font-size: 13px;
  cursor: pointer;
  white-space: nowrap;
}

.listen-cta:active {
  background: var(--color-primary-active);
}

/* ---- m02 实用工具箱：三张横条 teaser ---- */
.toolbox-section {
  padding: 18px 19px 26px;
}

.toolbox-title {
  margin: 0;
  font-size: 19px;
  line-height: 25px;
  font-weight: 600;
  color: var(--color-heading);
}

.tool-grid {
  display: grid;
  gap: 9px;
  margin-top: 12px;
}

.tool-teaser {
  display: flex;
  align-items: center;
  gap: 13px;
  min-width: 0;
  border: none;
  border-radius: 10px;
  background: var(--color-page-alt);
  box-shadow: 0 1px 5px rgba(80, 70, 50, 0.07);
  padding: 4px;
  font-family: inherit;
  cursor: pointer;
  text-align: left;
}

.tool-photo {
  flex: none;
  width: 160px;
  height: 63px;
  object-fit: cover;
  border-radius: 7px;
  display: block;
}

.tool-name {
  flex: 1;
  min-width: 0;
  font-size: 17px;
  line-height: 23px;
  font-weight: 600;
  color: var(--color-heading);
}

/* ===================== 桌面 ≥1280（d01–d04，1440 原尺寸） ===================== */
@media (min-width: 1280px) {
  .home-page {
    background: var(--color-page-hero);
  }

  /* d01 hero：高 703（参考照片框 107→810，头部 107 由 Header 提供）。
     照片右满幅 58.3%（840/1440），radial mask 有机弧缘。 */
  .home-hero {
    display: block;
    position: relative;
    max-width: 1440px;
    margin: 0 auto;
    height: 703px;
    padding: 0;
  }

  .hero-figure {
    position: absolute;
    right: 0;
    top: 0;
    width: 58.3%;
    height: 100%;
    overflow: hidden;
    -webkit-mask-image: radial-gradient(ellipse 90% 156% at 100% 40%, black 72%, rgba(0, 0, 0, 0.7) 84%, transparent 100%);
    mask-image: radial-gradient(ellipse 90% 156% at 100% 40%, black 72%, rgba(0, 0, 0, 0.7) 84%, transparent 100%);
  }

  .avatar-photo {
    width: 100%;
    height: 100%;
    aspect-ratio: auto;
    border-radius: 0;
  }

  .hero-copy {
    position: relative;
    z-index: 2;
    width: 500px;
    padding: 79px 0 0 56px;
    box-sizing: border-box;
  }

  .hero-title {
    position: static;
    width: auto;
    height: auto;
    clip-path: none;
    overflow: visible;
    margin: 0;
    font-family: var(--font-serif);
    font-size: 66px;
    line-height: 80px;
    font-weight: 600;
    color: var(--color-wordmark);
  }

  .quota-card {
    width: 438px;
    margin-top: 9px;
    border-radius: 38px;
    padding: 22px 30px 40px 43px;
    box-sizing: border-box;
    text-align: left;
    box-shadow: 0 12px 34px rgba(125, 105, 65, 0.13), 0 1px 3px rgba(125, 105, 65, 0.06);
  }

  .quota-label {
    font-size: 20px;
    line-height: 28px;
    font-weight: 500;
  }

  .quota-number {
    margin: 19px 0 0;
    font-family: var(--font-serif);
    font-size: 74px;
    line-height: 80px;
    font-weight: 500;
  }

  .quota-unit {
    font-family: var(--font-sans);
    font-size: 22px;
    font-weight: 500;
    margin-left: 10px;
  }

  .quota-desc {
    margin: 22px 0 0;
    max-width: 382px;
    font-size: 17px;
    line-height: 1.85;
    color: var(--color-secondary);
  }

  .talk-button {
    margin: 27px 0 0;
    width: 354px;
    height: 65px;
    border-radius: 33px;
    background: var(--color-primary);
    gap: 20px;
    font-size: 22px;
    font-weight: 500;
    letter-spacing: 1px;
    box-shadow: 0 6px 16px rgba(60, 90, 65, 0.18);
  }

  .talk-icon {
    width: 30px;
    height: 30px;
  }

  .plan-link {
    margin: 22px 0 0;
    font-size: 19px;
    color: var(--color-wordmark);
    text-underline-offset: 3px;
  }

  /* d02：整屏米绿底 + 三枚柔圆斑，居中大标题，4×2 大瓦片。 */
  .library-section {
    background: var(--color-page-library);
    padding: 53px 47px 72px;
  }

  .blob {
    display: block;
    position: absolute;
    border-radius: 50%;
  }

  .blob--tl {
    left: -235px;
    top: -265px;
    width: 470px;
    height: 470px;
    background: radial-gradient(circle at 70% 70%, var(--color-blob) 40%, rgba(236, 235, 221, 0) 100%);
  }

  .blob--tr {
    right: -290px;
    top: -10px;
    width: 460px;
    height: 460px;
    background: radial-gradient(circle at 20% 30%, rgba(236, 235, 221, 0) 30%, var(--color-blob) 100%);
  }

  .blob--br {
    right: -375px;
    bottom: -440px;
    width: 690px;
    height: 690px;
    background: radial-gradient(circle at 25% 25%, rgba(236, 235, 221, 0) 30%, var(--color-blob) 100%);
  }

  .library-title {
    text-align: center;
    margin: 0 0 43px;
    font-size: 84px;
    line-height: 100px;
    font-weight: 700;
    letter-spacing: 4px;
    color: var(--color-primary);
  }

  .topic-grid {
    gap: 24px;
  }

  .topic-card {
    border-radius: 36px;
    background: linear-gradient(180deg, var(--color-panel), var(--color-card));
    box-shadow: 0 10px 28px rgba(120, 110, 70, 0.10), 0 1px 2px rgba(120, 110, 70, 0.05);
    padding: 28px 20px 30px;
    gap: 30px;
  }

  .topic-icon--img {
    width: 104px;
    max-height: 92px;
  }

  .topic-label {
    font-size: 37px;
    line-height: 46px;
    font-weight: 500;
    color: var(--color-tile-label);
  }

  /* d03：整宽带（radius 20）承载标题/行卡/CTA，照片右满幅渐隐。 */
  .tired-section {
    background: var(--color-page-alt);
    padding: 52px 0 0;
  }

  .tired-band {
    position: relative;
    max-width: 1440px;
    margin: 0 auto;
    border-radius: 20px;
    background: var(--color-band);
    overflow: hidden;
    padding: 73px 99px 79px;
    box-sizing: border-box;
  }

  .tired-head {
    display: block;
    margin: 0;
    padding: 0;
    border-radius: 0;
    background: transparent;
    overflow: visible;
  }

  .tired-title {
    position: relative;
    z-index: 2;
    font-size: 50px;
    line-height: 64px;
    font-weight: 700;
    color: var(--color-leaf-deep);
  }

  .tired-sub {
    position: relative;
    z-index: 2;
    margin-top: 16px;
    font-size: 32px;
    line-height: 44px;
  }

  .tired-photo {
    position: absolute;
    right: 0;
    top: 0;
    width: 73.6%;
    height: 100%;
    margin: 0;
    /* d03：左缘线性渐隐（transparent→black 38%）。 */
    -webkit-mask-image: linear-gradient(90deg, transparent 0%, rgba(0, 0, 0, 0.35) 12%, rgba(0, 0, 0, 0.8) 26%, black 38%);
    mask-image: linear-gradient(90deg, transparent 0%, rgba(0, 0, 0, 0.35) 12%, rgba(0, 0, 0, 0.8) 26%, black 38%);
  }

  .tired-rows {
    position: relative;
    z-index: 2;
    margin: 39px 0 0;
    gap: 26px;
    max-width: 621px;
  }

  .tired-row {
    height: 125px;
    border-radius: 34px;
    background: var(--color-panel);
    box-shadow: 0 8px 22px rgba(120, 100, 70, 0.09), 0 1px 2px rgba(120, 100, 70, 0.05);
    padding: 0 24px 0 31px;
    gap: 34px;
  }

  .tired-play {
    width: 83px;
    height: 83px;
  }

  .tired-play svg {
    width: 48px;
    height: 48px;
  }

  .tired-row-title {
    font-size: 26px;
  }

  .tired-row-duration {
    font-size: 24px;
  }

  .listen-cta {
    position: relative;
    z-index: 2;
    margin: 38px 0 0;
    width: 232px;
    height: 73px;
    border-radius: 37px;
    background: var(--color-sage-soft);
    color: var(--color-card);
    font-size: 22px;
    font-weight: 500;
    box-shadow: 0 6px 16px rgba(60, 90, 65, 0.14);
  }

  /* d04：三张大 teaser 卡（图上、题下）。 */
  .toolbox-section {
    background: var(--color-page-alt);
    padding: 76px 60px 72px;
  }

  .toolbox-title {
    font-size: 52px;
    line-height: 64px;
    font-weight: 700;
    color: var(--color-forest-deep);
    margin-bottom: 42px;
  }

  .tool-grid {
    grid-template-columns: repeat(3, minmax(0, 1fr));
    gap: 25px;
    margin-top: 0;
  }

  .tool-teaser {
    display: block;
    border-radius: 30px;
    background: var(--color-card);
    box-shadow: 0 14px 34px rgba(110, 100, 70, 0.10), 0 1px 3px rgba(110, 100, 70, 0.06);
    padding: 0;
    overflow: hidden;
  }

  .tool-photo {
    width: 100%;
    height: auto;
    aspect-ratio: 424 / 414;
    border-radius: 0;
  }

  .tool-name {
    display: block;
    padding: 28px 20px 18px 40px;
    font-size: 38px;
    line-height: 48px;
    font-weight: 700;
    letter-spacing: 0.5px;
    color: var(--color-forest-deep);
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
