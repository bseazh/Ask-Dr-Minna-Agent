<script setup lang="ts">
// Calm audio page, restyled B6 to the client-approved 「给疲惫的你」 layout
// (07_WEBSITE d13 desktop / m09 mobile): a full-bleed headphones photo carries
// the serif title + subtitle, each recording is a translucent white row with a
// green circular play button and a decorative waveform, and the page closes
// with the monthly-minutes quota bar + 「和 Dr Minna 聊聊」 CTA.
//
// Neither reference screen (d13/m09) has the site header — the top-left back
// arrow IS the navigation (history back, falling back to /parent) — so the
// ParentHeader is intentionally not rendered here (B4/B5 immersive precedent).
//
// Functionality is preserved (Constraint 7): the <audio> single-play flow
// (fetch play URL → expand → autoplay on ?item= deep link → ended guide card
// with 听另一段录音/聊聊/回首页), the real catalog data, loading/error/empty
// states and the ledger read for the quota line all behave exactly as before.
// 「和 Dr Minna 聊聊」（quota 条按钮 + 听完引导卡按钮）自 2026-12-25 起先弹模式选择框
// （TalkModeChooser，产品负责人定案，全站四个同名按钮共用同一个），选完再跳转；
// 剩余分钟取账本的 remainingSeconds（拿不到为 null = 未知，不置灰）。
import { computed, nextTick, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import TalkModeChooser from '../../components/parent/TalkModeChooser.vue'
import { talkModeTarget, type TalkMode } from '../../utils/talkMode'
// 参考资产（A1 拷入 src/assets/ref，保留参考原名）：桌面全屏照片 + 移动顶图。
import heroDesktopUrl from '../../assets/ref/d13-bg.jpg'
import heroMobileUrl from '../../assets/ref/m09-photo.jpg'
import { fetchMyLedger } from '../../services/plans'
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
const remainingSeconds = ref<number | null>(null)

const items = computed<CatalogItem[]>(() => catalog.value?.audio_calm ?? [])

const quotaMinutes = computed(() => {
  if (remainingSeconds.value === null) return null
  return Math.max(0, Math.round(remainingSeconds.value / 60))
})

function itemTitle(item: CatalogItem): string {
  return zh.value ? item.title_zh || item.title_en : item.title_en || item.title_zh
}

async function load(): Promise<void> {
  state.value = 'loading'
  try {
    // 账本（quota 条）失败不打断列表加载：参考稿的分钟行拿不到就整条隐藏。
    const ledger = await fetchMyLedger().catch(() => null)
    remainingSeconds.value = ledger?.remaining_seconds ?? null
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

// 「和 Dr Minna 聊聊」两处入口（听完引导卡 guideTalk / quota 条 openTalk）都只打开
// 模式选择框；下线原来的直接跳去通话准备页（call-prep）。
const talkOpen = ref(false)

function guideTalk(): void {
  talkOpen.value = true
}

function openTalk(): void {
  talkOpen.value = true
}

function onTalkSelect(mode: TalkMode): void {
  void router.push(talkModeTarget(mode))
}

function guideHome(): void {
  void router.push('/parent')
}

// 参考稿左上返回箭头（d13/m09 都没有站点导航）：优先回真实上一页，没有
// 来路（直连/新标签）则回首页。
function goBack(): void {
  const back = (window.history.state as { back?: string } | null)?.back
  if (back) router.back()
  else void router.push('/parent')
}

onMounted(() => {
  void load()
})
</script>

<template>
  <main class="audio-page">
    <button type="button" class="back-arrow" :aria-label="t('u.back')" @click="goBack">
      <!-- m09：细chevron；d13：长箭头（kit icon arrow-left）。 -->
      <svg class="is-mobile" viewBox="0 0 12 20" aria-hidden="true">
        <path d="M10 2 2 10l8 8" />
      </svg>
      <svg class="is-desktop" viewBox="0 0 24 24" aria-hidden="true">
        <path d="M19 12H5m6-6-6 6 6 6" />
      </svg>
    </button>

    <!-- m09：顶部照片带（高 350，底部渐隐进页面底色）；d13：整屏照片背景
         （100vh，左侧奶白渐变遮罩，列表超过一屏时照片不跟着拉长）。 -->
    <div class="hero is-mobile" aria-hidden="true">
      <img :src="heroMobileUrl" alt="">
    </div>
    <div class="hero is-desktop" aria-hidden="true">
      <img :src="heroDesktopUrl" alt="">
    </div>

    <div class="audio-inner">
      <header class="page-head">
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
              <button
                type="button"
                class="listen-button"
                :aria-label="`${t('parent.audio.listen')} ${itemTitle(item)}`"
                :aria-pressed="openId === item.id"
                @click="listen(item)"
              >
                <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M7 4.5v15l13-7.5z" /></svg>
              </button>
              <span class="audio-title">{{ itemTitle(item) }}</span>
              <span class="duration">{{ formatDuration(item.duration_sec) }}</span>
              <svg class="wave is-desktop" viewBox="0 0 120 40" aria-hidden="true">
                <rect
                  v-for="(h, i) in [6,12,22,14,30,18,10,26,16,22,12,28,14,20,10,24,16,12,22,14,18,10,16,8,14]"
                  :key="i"
                  :x="i * 4.8 + 1"
                  :y="20 - h / 2"
                  width="2.2"
                  :height="h"
                  rx="1.1"
                />
              </svg>
              <svg class="wave is-mobile" viewBox="0 0 108 56" aria-hidden="true">
                <rect
                  v-for="(h, i) in [14,26,40,52,44,30,20,34,48,56,42,26,16,30,44,34,22,14]"
                  :key="i"
                  :x="i * 6"
                  :y="28 - h / 2"
                  width="3"
                  :height="h"
                  rx="1.5"
                />
              </svg>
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

        <!-- 底部 quota 条 + CTA（m09：同一张奶油卡内；d13：整宽卡，钮在右）。 -->
        <div class="quota-bar">
          <p v-if="quotaMinutes !== null" class="quota-line">
            <span class="quota-pre is-desktop">{{ t('parent.plan.quotaPre') }}</span>
            <strong class="quota-num is-desktop">{{ quotaMinutes }}</strong>
            <span class="quota-post is-desktop">{{ t('parent.plan.quotaPost') }}</span>
            <span class="is-mobile">{{ t('parent.plan.minutesLeft', { n: quotaMinutes }) }}</span>
          </p>
          <button type="button" class="chat-cta" @click="openTalk">
            {{ t('parent.audio.guideTalk') }}
          </button>
        </div>

        <!-- 「和 Dr Minna 聊聊」模式选择框：全站四个同名按钮共用的同一个组件（遮罩居中）。 -->
        <TalkModeChooser
          :open="talkOpen"
          :remaining-seconds="remainingSeconds"
          @close="talkOpen = false"
          @select="onTalkSelect"
        />
      </template>
    </div>
  </main>
</template>

<style scoped>
/* 手机版式（m09，780×1560@2x 逐层几何）在前；≥1280 切 d13 桌面版式（1440×810）。 */
.audio-page {
  position: relative;
  min-height: 100vh;
  box-sizing: border-box;
  padding: 0 0 40px;
  background: var(--color-audio-page-mobile);
  color: var(--color-heading);
  font-family: var(--font-sans);
}

/* m09 顶图 390×350（780×700@2x），底部 140px 渐隐进页面底色。 */
.hero.is-mobile {
  position: relative;
  height: 350px;
  overflow: hidden;
}

.hero.is-mobile img {
  width: 100%;
  height: 100%;
  object-fit: cover;
  display: block;
}

.hero.is-mobile::after {
  content: '';
  position: absolute;
  inset: auto 0 0 0;
  height: 140px;
  background: linear-gradient(rgba(248, 244, 238, 0), var(--color-audio-page-mobile) 96%);
}

/* 参考稿左上返回箭头（手机：Link 35×35 在 15,25；箭头 12×20）。 */
.back-arrow {
  position: absolute;
  z-index: 3;
  top: 25px;
  left: 15px;
  width: 44px;
  height: 44px;
  box-sizing: border-box;
  border: none;
  padding: 12px;
  background: transparent;
  cursor: pointer;
}

.back-arrow svg {
  display: block;
  width: 12px;
  height: 20px;
  fill: none;
  stroke: var(--color-primary-active);
  stroke-width: 1.6;
  stroke-linecap: round;
  stroke-linejoin: round;
}

.back-arrow svg.is-desktop {
  display: none;
}

.audio-inner {
  position: relative;
  z-index: 1;
  max-width: 390px;
  margin: 0 auto;
  padding: 0 17px;
}

.page-head {
  margin: -99px 0 14px;
}

.page-title {
  margin: 0;
  font-family: var(--font-sans);
  font-size: 31px;
  font-weight: 700;
  line-height: 40px;
  color: var(--color-audio-title-mobile);
}

.page-copy {
  margin: 11px 0 0;
  font-size: 17.8px;
  line-height: 24px;
  color: var(--color-audio-sub-mobile);
}

/* ---- 录音行（m09：356×78 白卡 r23，播放圆钮 50，波形 54×28） ---- */
.audio-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: grid;
  gap: 13px;
}

.audio-card {
  box-sizing: border-box;
  border-radius: 23px;
  background: var(--color-audio-row-mobile);
  box-shadow: var(--shadow-audio-row-mobile);
  padding: 14px 15px 14px 15px;
}

.audio-row {
  position: relative;
  display: flex;
  align-items: center;
  gap: 15px;
  min-height: 50px;
}

.listen-button {
  flex: none;
  width: 50px;
  height: 50px;
  border: none;
  border-radius: 50%;
  background: var(--color-audio-play-mobile);
  box-shadow: var(--shadow-audio-cta-mobile);
  cursor: pointer;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 0;
}

.listen-button svg {
  width: 19px;
  height: 19px;
  margin-left: 3px;
  fill: var(--color-call-on-green);
}

.listen-button:active {
  background: var(--color-primary-active);
}

.audio-title {
  flex: 1;
  min-width: 0;
  font-size: 15px;
  font-weight: 600;
  line-height: 21px;
  color: var(--color-audio-row-title);
  overflow-wrap: anywhere;
}

.duration {
  flex: none;
  font-size: 13px;
  line-height: 18px;
  color: var(--color-audio-time-mobile);
}

.wave {
  flex: none;
  width: 54px;
  height: 28px;
}

.wave.is-desktop {
  display: none;
}

.wave rect {
  fill: var(--color-audio-wave-mobile);
}

/* ---- 展开的播放器 / 提示 ---- */
.player {
  width: 100%;
  margin-top: 10px;
}

.player-note {
  margin: 8px 0 0;
  font-size: 13px;
  color: var(--color-secondary);
}

.player-note.error {
  color: var(--color-urgent);
}

.inline-retry {
  border: none;
  background: transparent;
  font-family: inherit;
  font-size: 13px;
  color: var(--color-primary);
  text-decoration: underline;
  text-underline-offset: 3px;
  cursor: pointer;
}

/* ---- 听完引导卡（P1 遗留功能，参考语言换皮） ---- */
.guide-card {
  margin-top: 16px;
  border-radius: 23px;
  background: var(--color-audio-row-mobile);
  box-shadow: var(--shadow-audio-row-mobile);
  padding: 16px 15px;
}

.guide-copy {
  margin: 0;
  font-size: 15px;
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
  font-size: 14px;
  padding: 10px 14px;
  cursor: pointer;
}

.guide-button--primary {
  background: var(--color-audio-play-mobile);
  border-color: var(--color-audio-play-mobile);
  color: var(--color-call-on-green);
}

.guide-button--primary:active {
  background: var(--color-primary-active);
}

.guide-button--ghost {
  border-color: var(--color-border);
  color: var(--color-secondary);
}

/* ---- quota 条 + CTA（m09：同卡 cap 20 + 按钮 50） ---- */
.quota-bar {
  margin-top: 27px;
  border-radius: 25px;
  background: var(--color-audio-quota-bg-mobile);
  padding: 20px 15px 15px;
  display: grid;
  gap: 14px;
}

.quota-line {
  margin: 0;
  text-align: center;
  font-size: 16.8px;
  line-height: 22px;
  color: var(--color-audio-quota-text-mobile);
}

.quota-pre,
.quota-num,
.quota-post,
.is-desktop {
  display: none;
}

.chat-cta {
  width: 100%;
  height: 50px;
  border: none;
  border-radius: 25px;
  background: var(--color-audio-play-mobile);
  box-shadow: var(--shadow-audio-cta-mobile);
  color: var(--color-call-on-green);
  font-family: inherit;
  font-size: 17px;
  font-weight: 500;
  cursor: pointer;
}

.chat-cta:active {
  background: var(--color-primary-active);
}

/* ---- loading / error 兜底态 ---- */
.state-block {
  padding: 24px 0;
  text-align: center;
}

.state-text {
  margin: 14px 0;
  font-size: 14px;
  line-height: 1.6;
  color: var(--color-secondary);
}

.empty-text {
  margin: 0;
  font-size: 14px;
  line-height: 1.7;
  color: var(--color-secondary);
}

.ghost-button {
  border: 1px solid var(--color-primary);
  border-radius: var(--radius-pill);
  background: transparent;
  color: var(--color-primary);
  font-family: inherit;
  font-size: 14px;
  padding: 8px 18px;
  cursor: pointer;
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

@keyframes pulse {
  0%,
  100% {
    opacity: 1;
  }
  50% {
    opacity: 0.55;
  }
}

/* ============================== 桌面 d13（≥1280） ============================== */
@media (min-width: 1280px) {
  /* d13 整屏照片（100vh）：耳机照片 cover + 左到右奶白渐变遮罩；首屏以下
     内容在页面底色上继续（列表超过一屏时照片不跟着拉长变形）。 */
  .audio-page {
    background: var(--color-audio-page);
    padding: 0 0 60px;
  }

  .hero.is-desktop {
    position: absolute;
    z-index: 0;
    inset: 0 0 auto 0;
    height: 100vh;
    overflow: hidden;
  }

  .hero.is-desktop img {
    width: 100%;
    height: 100%;
    object-fit: cover;
    display: block;
  }

  .hero.is-desktop::after {
    content: '';
    position: absolute;
    inset: 0;
    background: linear-gradient(
      90deg,
      rgba(249, 245, 235, 0.93) 0%,
      rgba(249, 245, 235, 0.88) 38%,
      rgba(249, 245, 235, 0.55) 56%,
      rgba(249, 245, 235, 0) 78%
    );
  }

  .hero.is-mobile {
    display: none;
  }

  .back-arrow {
    top: 50px;
    left: 54px;
    width: 60px;
    height: 60px;
    padding: 15px;
  }

  .back-arrow svg.is-mobile {
    display: none;
  }

  .back-arrow svg.is-desktop {
    display: block;
    width: 30px;
    height: 30px;
    stroke-width: 1.2;
  }

  .audio-inner {
    max-width: 1440px;
    margin: 0 auto;
    padding: 0 54px 0 66px;
  }

  .page-head {
    margin: 0 0 0;
    padding-top: 139px;
  }

  .page-title {
    font-family: var(--font-serif);
    font-size: 82px;
    font-weight: 600;
    line-height: 96px;
    color: var(--color-audio-title);
  }

  .page-copy {
    margin: 18px 0 0;
    font-family: var(--font-serif);
    font-size: 38px;
    line-height: 48px;
    color: var(--color-audio-sub);
  }

  /* d13 行列：729 宽左列；行 96 高 r48，播放钮 62，波形 120×40。 */
  .audio-list {
    max-width: 729px;
    margin-top: 48px;
    gap: 18px;
  }

  .audio-card {
    border-radius: 48px;
    background: var(--color-audio-row);
    box-shadow: var(--shadow-audio-row);
    padding: 0 17px 0 24px;
  }

  .audio-card:has(.player),
  .audio-card:has(.player-note) {
    padding: 17px 17px 17px 24px;
  }

  .audio-row {
    gap: 22px;
    min-height: 96px;
  }

  .listen-button {
    width: 62px;
    height: 62px;
    background: var(--color-audio-play);
    box-shadow: var(--shadow-audio-cta);
  }

  .listen-button svg {
    width: 28px;
    height: 28px;
  }

  .audio-title {
    font-size: 26px;
    line-height: 36px;
    font-weight: 400;
    color: var(--color-heading);
  }

  .duration {
    font-size: 22px;
    line-height: 30px;
    color: var(--color-audio-time);
  }

  .wave {
    width: 120px;
    height: 40px;
  }

  .wave.is-desktop {
    display: block;
  }

  .wave.is-mobile {
    display: none;
  }

  .wave rect {
    fill: var(--color-audio-wave);
  }

  /* d13 quota 条：1332×157 r40 整宽卡，分钟三段在左、CTA 349×86 在右。
     B6M2：内容盒被 .audio-inner 的 66/54 padding 压到 1320，卡片左右各负
     margin 6px 洇出内边距，桌面渲染恰好回到稿面的 1332（1280–1439 视口下
     仍是 vw−108px，不会触发横向溢出）。 */
  .quota-bar {
    max-width: 1332px;
    margin: 46px -6px 0;
    border-radius: 40px;
    background: var(--color-audio-quota-bg);
    box-shadow: var(--shadow-audio-quota);
    padding: 35px 47px 35px 53px;
    grid-template-columns: minmax(0, 1fr) auto;
    align-items: center;
    gap: 24px;
  }

  .quota-line {
    display: flex;
    align-items: baseline;
    gap: 9px;
    font-family: var(--font-serif);
    font-size: 33px;
    line-height: 44px;
    color: var(--color-audio-quota-text);
    text-align: left;
  }

  .quota-num {
    font-family: var(--font-sans);
    font-size: 50px;
    line-height: 60px;
    font-weight: 600;
    color: var(--color-audio-quota-num);
  }

  .quota-post {
    font-size: 35px;
    line-height: 44px;
  }

  .quota-pre,
  .quota-num,
  .quota-post,
  .is-desktop {
    display: inline;
  }

  .quota-line .is-mobile {
    display: none;
  }

  .chat-cta {
    width: 349px;
    height: 86px;
    border-radius: 43px;
    background: var(--color-audio-cta);
    box-shadow: var(--shadow-audio-cta);
    font-size: 28px;
    font-weight: 400;
  }

  .state-block,
  .empty-text,
  .guide-card {
    max-width: 729px;
  }

  .state-text,
  .empty-text {
    font-size: 17px;
  }
}

@media (prefers-reduced-motion: reduce) {
  .skeleton {
    animation: none;
  }
}
</style>
