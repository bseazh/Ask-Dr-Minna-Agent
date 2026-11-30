<script setup lang="ts">
/**
 * Video library (Spec 04 M3): the 8 fixed categories in prototype order with
 * per-video duration badges; tapping a title immediately starts playback.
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
} from './catalog'
import { MinnaApiError } from './session'

const router = useRouter()

const catalog = ref<HomeCatalog | null>(null)
const loading = ref(true)
const loadFailed = ref(false)

const playing = ref<{ item: CatalogItem; url: string } | null>(null)
const openingId = ref('')
const errorText = ref('')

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

async function play(item: CatalogItem) {
  errorText.value = ''
  openingId.value = item.id
  playing.value = null
  try {
    const res = await fetchPlayUrl(item.id)
    playing.value = { item, url: toMediaUrl(res.play_url) }
  } catch (err) {
    errorText.value = err instanceof MinnaApiError ? err.message : '无法播放，请稍后重试'
  } finally {
    openingId.value = ''
  }
}
</script>

<template>
  <div class="page">
    <div class="wrap">
      <div class="topbar">
        <button class="back" type="button" aria-label="返回" @click="router.back()">‹</button>
        <h1 class="title">育儿视频库</h1>
      </div>

      <p v-if="loading" class="state">正在加载 Loading...</p>
      <div v-else-if="loadFailed" class="state">
        <p>加载失败，请检查网络。</p>
        <button class="btn ghost" type="button" @click="void load()">重试 Retry</button>
      </div>
      <p v-else-if="catalog && catalog.video_library.length === 0" class="state">视频即将上架，敬请期待。</p>

      <template v-else-if="catalog">
        <p v-if="errorText" class="msg error" role="alert">{{ errorText }}</p>

        <div v-if="playing" class="player-card">
          <p class="player-title">{{ playing.item.title_zh }}</p>
          <video class="player" controls autoplay :src="playing.url"></video>
        </div>

        <section v-for="cat in catalog.video_categories" :key="cat.category_code" class="cat">
          <h2 class="cat-title">{{ cat.category_label_zh }}</h2>
          <button
            v-for="item in cat.items"
            :key="item.id"
            class="row-btn"
            type="button"
            :disabled="openingId === item.id"
            @click="void play(item)"
          >
            <span class="row-name">{{ item.title_zh }}</span>
            <span class="duration">{{ openingId === item.id ? '打开中...' : formatDuration(item.duration_sec) }}</span>
          </button>
        </section>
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
  margin-bottom: 18px;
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
.state {
  font-size: 14px;
  color: #5c6b61;
  margin-top: 14px;
  text-align: center;
}
.btn.ghost {
  background: #eef3ec;
  color: #3e7b5a;
  border: none;
  border-radius: 999px;
  padding: 10px 18px;
  font-size: 14px;
  cursor: pointer;
}
.msg.error {
  font-size: 14px;
  padding: 10px 12px;
  border-radius: 10px;
  margin: 10px 0;
  background: #fdeeee;
  color: #a04545;
}
.player-card {
  background: #ffffff;
  border: 1px solid #e6e0d2;
  border-radius: 14px;
  padding: 12px;
  margin-bottom: 16px;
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
.cat {
  margin-bottom: 18px;
}
.cat-title {
  font-size: 16px;
  color: #274435;
  margin: 0 0 8px;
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
  margin-top: 8px;
}
.row-btn:disabled {
  opacity: 0.6;
}
.duration {
  font-size: 13px;
  color: #8a978e;
  flex-shrink: 0;
  font-variant-numeric: tabular-nums;
}
</style>
