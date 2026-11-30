<script setup lang="ts">
/**
 * Parent home (Spec 04 M3): prototype v1.13 "01 First Screen" order -
 * hero with static avatar + remaining minutes, then 8-category video library,
 * the "给疲惫的你" audio list, and the toolbox. 375px mobile-first, no emoji.
 */
import { onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import {
  fetchHomeCatalog,
  fetchPlayUrl,
  formatDuration,
  toMediaUrl,
  type CatalogItem,
  type HomeCatalog,
  type PlayUrlResponse,
} from './catalog'
import { MinnaApiError } from './session'

const router = useRouter()

const catalog = ref<HomeCatalog | null>(null)
const loading = ref(true)
const loadFailed = ref(false)

const playingVideo = ref<{ item: CatalogItem; url: string } | null>(null)
const videoLoading = ref(false)
const videoError = ref('')
const talkHintOpen = ref(false)

async function load({ silent = false } = {}) {
  if (!silent) loading.value = true
  loadFailed.value = false
  try {
    catalog.value = await fetchHomeCatalog()
  } catch {
    loadFailed.value = true
  } finally {
    loading.value = false
  }
}

onMounted(() => void load())

async function playVideo(item: CatalogItem) {
  videoError.value = ''
  videoLoading.value = true
  playingVideo.value = null
  try {
    const res: PlayUrlResponse = await fetchPlayUrl(item.id)
    playingVideo.value = { item, url: toMediaUrl(res.play_url) }
  } catch (err) {
    videoError.value = err instanceof MinnaApiError ? err.message : '无法播放，请稍后重试'
  } finally {
    videoLoading.value = false
  }
}

function onTalkClick() {
  // The live talk entry is delivered by the sessions track (Spec 05); until it
  // is wired the home hero explains the timing rule using the finalized copy.
  talkHintOpen.value = !talkHintOpen.value
}
</script>

<template>
  <div class="page">
    <div class="wrap">
      <p class="brand">Ask Dr Minna</p>

      <!-- Hero: static avatar + remaining minutes + talk entry -->
      <section class="hero" aria-label="和 Dr Minna 聊聊">
        <div class="avatar-block">
          <div class="avatar" role="img" aria-label="Dr Minna"></div>
          <p class="balance-line">本月面对面聊天还剩</p>
          <p class="balance">
            <span class="balance-num">{{ catalog ? Math.round(catalog.remaining_seconds / 60) : '--' }}</span>
            <span class="balance-unit">分钟</span>
          </p>
          <button class="btn primary" type="button" @click="onTalkClick">
            和 Dr Minna 聊聊 <span class="en">Talk with Dr Minna</span>
          </button>
          <p v-if="talkHintOpen" class="rule">{{ catalog?.billing_rule_copy_zh }}</p>
        </div>
      </section>

      <p v-if="loading" class="state">正在加载 Loading...</p>
      <template v-else-if="catalog">
        <!-- 育儿视频库：fixed eight categories in prototype order -->
        <section class="block" aria-label="育儿视频库">
          <div class="block-head">
            <h2 class="block-title">育儿视频库</h2>
            <button class="linklike" type="button" @click="router.push({ name: 'parent-library' })">
              查看全部
            </button>
          </div>
          <div v-for="cat in catalog.video_categories" :key="cat.category_code" class="cat-row">
            <button class="cat-btn" type="button" @click="playVideo(cat.items[0])">
              <span class="cat-name">{{ cat.category_label_zh }}</span>
              <span class="cat-meta">
                <span class="duration">{{ formatDuration(cat.items[0].duration_sec) }}</span>
                <span class="chevron" aria-hidden="true">›</span>
              </span>
            </button>
          </div>
          <p v-if="videoLoading" class="state">正在打开视频 Loading video...</p>
          <p v-if="videoError" class="msg error" role="alert">
            {{ videoError }}
            <button class="linklike inline" type="button" @click="void load({ silent: true })">重试 Retry</button>
          </p>
          <div v-if="playingVideo" class="player-card">
            <p class="player-title">{{ playingVideo.item.title_zh }}</p>
            <video class="player" controls autoplay :src="playingVideo.url"></video>
            <button class="linklike" type="button" @click="router.push({ name: 'parent-library' })">
              再看看这个主题的其他视频
            </button>
          </div>
        </section>

        <!-- 给疲惫的你：audio list with durations -->
        <section class="block" aria-label="给疲惫的你">
          <h2 class="block-title">给疲惫的你</h2>
          <p class="block-sub">听一段来自 Dr Minna 的温暖声音</p>
          <button class="btn ghost" type="button" @click="router.push({ name: 'parent-audio' })">
            听一听 <span class="en">Listen</span>
          </button>
          <ul class="audio-preview">
            <li v-for="audio in catalog.audio_calm.slice(0, 2)" :key="audio.id">
              <button class="row-btn" type="button" @click="router.push({ name: 'parent-audio' })">
                <span>{{ audio.title_zh }}</span>
                <span class="duration">{{ formatDuration(audio.duration_sec) }}</span>
              </button>
            </li>
          </ul>
        </section>

        <!-- 实用工具箱 -->
        <section class="block" aria-label="实用工具箱">
          <h2 class="block-title">实用工具箱</h2>
          <ul class="tool-list">
            <li v-for="tool in catalog.toolbox" :key="tool.id">
              <button class="row-btn" type="button" @click="router.push({ name: 'parent-toolbox' })">
                <span>{{ tool.title_zh }}</span>
                <span class="chevron" aria-hidden="true">›</span>
              </button>
            </li>
          </ul>
        </section>
      </template>

      <div v-else-if="loadFailed" class="state">
        <p>加载失败，请检查网络。</p>
        <button class="btn ghost" type="button" @click="void load()">重试 Retry</button>
      </div>
    </div>
  </div>
</template>

<style scoped>
.page {
  min-height: 100vh;
  background: var(--minna-cream, #faf6ee);
  display: flex;
  justify-content: center;
  padding: 20px 16px 56px;
}
.wrap {
  width: 100%;
  max-width: 375px;
}
.brand {
  font-size: 15px;
  font-weight: 600;
  color: #3e6b52;
  letter-spacing: 0.04em;
  margin-bottom: 16px;
}
.hero {
  margin-bottom: 22px;
}
.avatar-block {
  text-align: center;
  background: #ffffff;
  border: 1px solid #e6e0d2;
  border-radius: 18px;
  padding: 22px 16px;
}
.avatar {
  width: 112px;
  height: 112px;
  border-radius: 50%;
  margin: 0 auto 14px;
  background: radial-gradient(circle at 50% 38%, #7fa98e 0%, #3e7b5a 58%, #2e5c43 100%);
}
.balance-line {
  font-size: 14px;
  color: #5c6b61;
  margin: 0 0 4px;
}
.balance {
  margin: 0 0 14px;
  color: #274435;
}
.balance-num {
  font-size: 40px;
  font-weight: 700;
}
.balance-unit {
  font-size: 16px;
  margin-left: 4px;
}
.btn {
  width: 100%;
  border: none;
  border-radius: 999px;
  padding: 12px 16px;
  font-size: 16px;
  cursor: pointer;
}
.btn.primary {
  background: #3e7b5a;
  color: #fffdf8;
}
.btn.ghost {
  background: #eef3ec;
  color: #3e7b5a;
}
.btn:disabled {
  opacity: 0.55;
  cursor: not-allowed;
}
.en {
  display: block;
  font-size: 12px;
  opacity: 0.85;
}
.rule {
  font-size: 13px;
  line-height: 1.7;
  color: #7a6a45;
  background: #faf3e3;
  border-radius: 10px;
  padding: 10px 12px;
  margin: 12px 0 0;
}
.block {
  margin-top: 22px;
}
.block-head {
  display: flex;
  justify-content: space-between;
  align-items: baseline;
}
.block-title {
  font-size: 18px;
  color: #274435;
  margin: 0 0 10px;
}
.block-sub {
  font-size: 14px;
  color: #5c6b61;
  margin: 0 0 12px;
}
.cat-row + .cat-row {
  margin-top: 8px;
}
.cat-btn,
.row-btn {
  width: 100%;
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 10px;
  background: #ffffff;
  border: 1px solid #e6e0d2;
  border-radius: 12px;
  padding: 12px 14px;
  font-size: 15px;
  color: #274435;
  cursor: pointer;
  text-align: left;
}
.cat-btn:active,
.row-btn:active {
  background: #f1f4ee;
}
.cat-meta {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-shrink: 0;
}
.duration {
  font-size: 13px;
  color: #8a978e;
  font-variant-numeric: tabular-nums;
}
.chevron {
  color: #b9b2a2;
  font-size: 18px;
}
.audio-preview,
.tool-list {
  list-style: none;
  margin: 12px 0 0;
  padding: 0;
}
.audio-preview li + li,
.tool-list li + li {
  margin-top: 8px;
}
.player-card {
  margin-top: 14px;
  background: #ffffff;
  border: 1px solid #e6e0d2;
  border-radius: 14px;
  padding: 12px;
}
.player-title {
  font-size: 15px;
  color: #274435;
  margin: 0 0 10px;
}
.player {
  width: 100%;
  border-radius: 10px;
  background: #10241a;
  aspect-ratio: 16 / 9;
}
.linklike {
  background: none;
  border: none;
  color: #3e7b5a;
  font-size: 14px;
  text-decoration: underline;
  cursor: pointer;
  padding: 0;
}
.linklike.inline {
  margin-left: 8px;
}
.state {
  font-size: 14px;
  color: #5c6b61;
  margin-top: 14px;
  text-align: center;
}
.msg.error {
  font-size: 14px;
  padding: 10px 12px;
  border-radius: 10px;
  margin-top: 10px;
  background: #fdeeee;
  color: #a04545;
}
</style>
