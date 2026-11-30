<script setup lang="ts">
/**
 * "给疲惫的你" calm audio list (Spec 04 M3): tap 听一听 to expand, durations
 * next to every title, auto-advance to the next track on ended, and a talk
 * entry mirroring the prototype footer.
 */
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import {
  fetchHomeCatalog,
  fetchPlayUrl,
  formatDuration,
  toMediaUrl,
  type CatalogItem,
  type HomeCatalog,
} from './catalog'
import { MinnaApiError } from './session'

const router = useRouter()

const catalog = ref<HomeCatalog | null>(null)
const loading = ref(true)
const loadFailed = ref(false)
const listOpen = ref(false)

const current = ref<CatalogItem | null>(null)
const currentUrl = ref('')
const openingId = ref('')
const errorText = ref('')

const audioEl = ref<HTMLAudioElement | null>(null)

const audioList = computed<CatalogItem[]>(() => catalog.value?.audio_calm ?? [])

async function load({ silent = false } = {}) {
  if (!silent) loading.value = true
  loadFailed.value = false
  try {
    catalog.value = await fetchHomeCatalog()
    listOpen.value = true
  } catch {
    loadFailed.value = true
  } finally {
    loading.value = false
  }
}

onMounted(() => void load())

async function play(item: CatalogItem) {
  errorText.value = ''
  openingId.value = item.id
  try {
    const res = await fetchPlayUrl(item.id)
    current.value = item
    currentUrl.value = toMediaUrl(res.play_url)
    // let the <audio> pick up the new src before playback
    requestAnimationFrame(() => void audioEl.value?.play().catch(() => undefined))
  } catch (err) {
    errorText.value = err instanceof MinnaApiError ? err.message : '无法播放，请稍后重试'
  } finally {
    openingId.value = ''
  }
}

function playNext() {
  if (!current.value || audioList.value.length === 0) return
  const idx = audioList.value.findIndex(a => a.id === current.value?.id)
  const next = audioList.value[(idx + 1) % audioList.value.length]
  if (next && next.id !== current.value.id) void play(next)
}
</script>

<template>
  <div class="page">
    <div class="wrap">
      <div class="topbar">
        <button class="back" type="button" aria-label="返回" @click="router.back()">‹</button>
        <h1 class="title">给疲惫的你</h1>
      </div>

      <p v-if="loading" class="state">正在加载 Loading...</p>
      <div v-else-if="loadFailed" class="state">
        <p>加载失败，请检查网络。</p>
        <button class="btn ghost" type="button" @click="void load()">重试 Retry</button>
      </div>
      <p v-else-if="audioList.length === 0" class="state">录音即将上架，敬请期待。</p>

      <template v-else>
        <p class="lead">听一段来自 Dr Minna 的温暖声音</p>

        <button v-if="!listOpen" class="btn primary" type="button" @click="listOpen = true">
          听一听 <span class="en">Listen</span>
        </button>

        <template v-else>
          <div v-if="current" class="player-card">
            <p class="player-title">{{ current.title_zh }}</p>
            <p class="player-duration">时长 {{ formatDuration(current.duration_sec) }}</p>
            <audio ref="audioEl" class="player" controls :src="currentUrl" @ended="playNext"></audio>
          </div>

          <p v-if="errorText" class="msg error" role="alert">{{ errorText }}</p>

          <ul class="audio-list">
            <li v-for="item in audioList" :key="item.id">
              <button
                class="row-btn"
                type="button"
                :class="{ active: current?.id === item.id }"
                :disabled="openingId === item.id"
                @click="void play(item)"
              >
                <span class="row-name">{{ item.title_zh }}</span>
                <span class="duration">{{ openingId === item.id ? '打开中...' : formatDuration(item.duration_sec) }}</span>
              </button>
            </li>
          </ul>
        </template>

        <button class="btn talk" type="button" @click="router.push({ name: 'parent-home' })">
          和 Dr Minna 聊聊 <span class="en">Talk with Dr Minna</span>
        </button>
      </template>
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
.topbar {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-bottom: 14px;
}
.back {
  width: 36px;
  height: 36px;
  border-radius: 50%;
  border: 1px solid #d8d2c4;
  background: #ffffff;
  color: #274435;
  font-size: 20px;
  line-height: 1;
  cursor: pointer;
}
.title {
  font-size: 20px;
  color: #274435;
  margin: 0;
}
.lead {
  font-size: 14px;
  color: #5c6b61;
  margin: 0 0 14px;
}
.state {
  font-size: 14px;
  color: #5c6b61;
  margin-top: 14px;
  text-align: center;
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
.btn.talk {
  margin-top: 22px;
  background: #3e7b5a;
  color: #fffdf8;
}
.btn.ghost {
  background: #eef3ec;
  color: #3e7b5a;
}
.en {
  display: block;
  font-size: 12px;
  opacity: 0.85;
}
.player-card {
  background: #ffffff;
  border: 1px solid #e6e0d2;
  border-radius: 14px;
  padding: 14px;
  margin-bottom: 14px;
}
.player-title {
  font-size: 15px;
  color: #274435;
  margin: 0 0 4px;
}
.player-duration {
  font-size: 13px;
  color: #8a978e;
  margin: 0 0 10px;
}
.player {
  width: 100%;
}
.audio-list {
  list-style: none;
  margin: 0;
  padding: 0;
}
.audio-list li + li {
  margin-top: 8px;
}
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
.row-btn.active {
  border-color: #3e7b5a;
  background: #f1f4ee;
}
.duration {
  font-size: 13px;
  color: #8a978e;
  flex-shrink: 0;
  font-variant-numeric: tabular-nums;
}
.msg.error {
  font-size: 14px;
  padding: 10px 12px;
  border-radius: 10px;
  margin: 10px 0;
  background: #fdeeee;
  color: #a04545;
}
</style>
