<script setup lang="ts">
/**
 * Toolbox (Spec 04 M3, prototype "06 Toolbox"): paused-timer banner verbatim,
 * demo video first, then the printable PDF download for each tool.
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

const openTool = ref<CatalogItem | null>(null)
const demo = ref<{ url: string; printable: string | null } | null>(null)
const openingId = ref('')
const downloadingId = ref('')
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

async function open(item: CatalogItem) {
  errorText.value = ''
  openingId.value = item.id
  openTool.value = item
  demo.value = null
  try {
    const res: PlayUrlResponse = await fetchPlayUrl(item.id)
    demo.value = { url: toMediaUrl(res.play_url), printable: res.printable_url ? toMediaUrl(res.printable_url) : null }
  } catch (err) {
    errorText.value = err instanceof MinnaApiError ? err.message : '无法打开工具，请稍后重试'
  } finally {
    openingId.value = ''
  }
}

async function downloadPdf(item: CatalogItem) {
  errorText.value = ''
  downloadingId.value = item.id
  try {
    const res = await fetchPlayUrl(item.id)
    if (!res.printable_url) {
      errorText.value = '该工具暂无打印版 PDF'
      return
    }
    // Signed URLs are cross-origin, so fetch a blob first: <a download> only
    // honours its attribute on same-origin (or blob:) URLs.
    const pdfRes = await fetch(toMediaUrl(res.printable_url))
    if (!pdfRes.ok) throw new MinnaApiError(pdfRes.status, 'DOWNLOAD_FAILED', '下载失败，请稍后重试')
    const blobUrl = URL.createObjectURL(await pdfRes.blob())
    const a = document.createElement('a')
    a.href = blobUrl
    a.download = `${item.title_zh}.pdf`
    document.body.appendChild(a)
    a.click()
    a.remove()
    URL.revokeObjectURL(blobUrl)
  } catch (err) {
    errorText.value = err instanceof MinnaApiError ? err.message : '下载失败，请稍后重试'
  } finally {
    downloadingId.value = ''
  }
}
</script>

<template>
  <div class="page">
    <div class="wrap">
      <div class="topbar">
        <button class="back" type="button" aria-label="返回" @click="router.back()">‹</button>
        <h1 class="title">实用工具箱</h1>
      </div>

      <div class="paused-banner">
        <p>面对面聊天计时已暂停。你可以慢慢看，也可以下载后打印。</p>
        <button class="banner-btn" type="button" @click="router.push({ name: 'parent-home' })">
          回去和 Dr Minna 接着聊
        </button>
      </div>

      <p v-if="loading" class="state">正在加载 Loading...</p>
      <div v-else-if="loadFailed" class="state">
        <p>加载失败，请检查网络。</p>
        <button class="btn ghost" type="button" @click="void load()">重试 Retry</button>
      </div>
      <p v-else-if="catalog && catalog.toolbox.length === 0" class="state">工具即将上架，敬请期待。</p>

      <template v-else-if="catalog">
        <p v-if="errorText" class="msg error" role="alert">{{ errorText }}</p>

        <ul class="tool-list">
          <li v-for="tool in catalog.toolbox" :key="tool.id">
            <button
              class="row-btn"
              type="button"
              :class="{ active: openTool?.id === tool.id }"
              :disabled="openingId === tool.id"
              @click="void open(tool)"
            >
              <span class="row-name">{{ tool.title_zh }}</span>
              <span class="duration">{{ openingId === tool.id ? '打开中...' : formatDuration(tool.duration_sec) }}</span>
            </button>
          </li>
        </ul>

        <section v-if="openTool" class="tool-detail">
          <h2 class="detail-title">{{ openTool.title_zh }}</h2>
          <p class="detail-label">演示视频</p>
          <div v-if="demo" class="player-card">
            <video class="player" controls autoplay playsinline :src="demo.url"></video>
          </div>
          <p v-else class="state">正在打开演示视频...</p>
          <button
            class="btn primary"
            type="button"
            :disabled="downloadingId === openTool.id"
            @click="void downloadPdf(openTool)"
          >
            {{ downloadingId === openTool.id ? '正在准备下载...' : '下载打印 · PDF' }}
            <span class="en">Download printable PDF</span>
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
.paused-banner {
  background: #ffffff;
  border: 1px solid #e6e0d2;
  border-left: 4px solid #3e7b5a;
  border-radius: 12px;
  padding: 14px;
  margin-bottom: 18px;
}
.paused-banner p {
  font-size: 14px;
  line-height: 1.7;
  color: #4c5b52;
  margin: 0 0 10px;
}
.banner-btn {
  background: #eef3ec;
  color: #3e7b5a;
  border: none;
  border-radius: 999px;
  padding: 9px 16px;
  font-size: 14px;
  cursor: pointer;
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
  margin-top: 14px;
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
.tool-list {
  list-style: none;
  margin: 0;
  padding: 0;
}
.tool-list li + li {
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
.tool-detail {
  margin-top: 18px;
  background: #ffffff;
  border: 1px solid #e6e0d2;
  border-radius: 16px;
  padding: 16px;
}
.detail-title {
  font-size: 17px;
  color: #274435;
  margin: 0 0 8px;
}
.detail-label {
  font-size: 13px;
  color: #8a978e;
  margin: 0 0 8px;
}
.player-card {
  border-radius: 10px;
  overflow: hidden;
  margin-bottom: 4px;
}
.player {
  width: 100%;
  background: #10241a;
  aspect-ratio: 16 / 9;
  display: block;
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
