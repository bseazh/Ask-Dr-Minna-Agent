<script setup lang="ts">
// Toolbox page (Spec 04): the tool list, a demo video first, then the printable
// PDF download. While a parent watches or downloads, the talk timer stays
// untouched - browsing is free.
import { computed, onMounted, ref } from 'vue'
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
const activeId = ref('')
const demoUrl = ref('')
const printableUrl = ref('')
const loadingTool = ref('')
const errorMessage = ref('')

const tools = computed<CatalogItem[]>(() => catalog.value?.toolbox ?? [])
const activeTool = computed<CatalogItem | null>(() => tools.value.find(tool => tool.id === activeId.value) ?? null)

// Spec 12: entering from a live session (?from=session&session_id=...) turns
// the back button into "返回继续聊天" so the parent returns to the same
// conversation instead of the home page.
const fromSession = computed(() => route.query.from === 'session')
const sessionBackId = computed(() =>
  typeof route.query.session_id === 'string' ? route.query.session_id : '',
)

function itemTitle(item: CatalogItem): string {
  return zh.value ? item.title_zh || item.title_en : item.title_en || item.title_zh
}

async function load(): Promise<void> {
  state.value = 'loading'
  try {
    catalog.value = await fetchHomeCatalog()
    const requested = typeof route.query.item === 'string' ? route.query.item : ''
    const firstTool = tools.value[0]?.id ?? ''
    const target = tools.value.some(tool => tool.id === requested) ? requested : firstTool
    state.value = 'ready'
    if (target) await openTool(target)
  } catch {
    state.value = 'error'
  }
}

async function openTool(itemId: string): Promise<void> {
  if (loadingTool.value || activeId.value === itemId) return
  activeId.value = itemId
  demoUrl.value = ''
  printableUrl.value = ''
  errorMessage.value = ''
  loadingTool.value = itemId
  try {
    const link = await fetchPlayUrl(itemId)
    demoUrl.value = toMediaUrl(link.play_url)
    printableUrl.value = toMediaUrl(link.printable_url)
    if (!demoUrl.value) errorMessage.value = t('parent.toolbox.demoNotReady')
  } catch {
    errorMessage.value = t('parent.toolbox.linkFailed')
  } finally {
    loadingTool.value = ''
  }
}

async function reloadActive(): Promise<void> {
  const current = activeId.value
  if (!current) return
  activeId.value = ''
  await openTool(current)
}

function goBack(): void {
  if (fromSession.value && sessionBackId.value) {
    void router.push(`/session/${sessionBackId.value}`)
    return
  }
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
      <button type="button" class="back-link" @click="goBack">
        {{ fromSession && sessionBackId ? t('parent.toolbox.backToChat') : t('u.back') }}
      </button>
      <p class="page-mark">Ask Dr Minna</p>
      <h1 class="page-title">{{ t('parent.toolbox.title') }}</h1>
      <p class="page-copy">{{ t('parent.toolbox.copy') }}</p>
    </header>

    <div v-if="state === 'loading'" class="state-block" aria-busy="true">
      <div class="skeleton line-skeleton"></div>
      <div class="skeleton line-skeleton short"></div>
      <p class="state-text">{{ t('parent.toolbox.preparing') }}</p>
    </div>

    <div v-else-if="state === 'error'" class="state-block">
      <p class="state-text">{{ t('u.loadFailed') }}</p>
      <button type="button" class="ghost-button" @click="load">{{ t('u.retry') }}</button>
    </div>

    <template v-else>
      <p v-if="tools.length === 0" class="empty-text">
        {{ t('parent.toolbox.empty') }}
      </p>

      <template v-else>
        <ul class="tool-list">
          <li v-for="tool in tools" :key="tool.id">
            <button
              type="button"
              class="tool-row"
              :class="{ active: tool.id === activeId }"
              @click="openTool(tool.id)"
            >
              <span class="tool-name">{{ itemTitle(tool) }}</span>
              <span class="tool-meta">
                <span>{{ t('parent.toolbox.demoLabel') }}</span>
                <span class="duration">{{ formatDuration(tool.duration_sec) }}</span>
              </span>
            </button>
          </li>
        </ul>

        <section v-if="activeTool" class="tool-detail">
          <h2 class="detail-title">{{ itemTitle(activeTool) }}</h2>
          <p class="detail-step">{{ t('parent.toolbox.step1') }}</p>

          <p v-if="loadingTool" class="player-note">{{ t('parent.toolbox.gettingLinks') }}</p>
          <p v-else-if="errorMessage" class="player-note error">
            {{ errorMessage }}
            <button type="button" class="inline-retry" @click="reloadActive">{{ t('u.retry') }}</button>
          </p>

          <video v-if="demoUrl" :key="demoUrl" class="player" :src="demoUrl" controls playsinline preload="metadata"></video>

          <p class="detail-step">{{ t('parent.toolbox.step2') }}</p>
          <a
            v-if="printableUrl"
            class="download-button"
            :href="printableUrl"
            download
          >{{ t('parent.toolbox.downloadPdf') }}</a>
          <p v-else class="player-note">{{ t('parent.toolbox.noPrintable') }}</p>
        </section>
      </template>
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
  border: 1px solid #dfe5d9;
  border-radius: 18px;
  background: #fffdf5;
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

.tool-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: grid;
  gap: 8px;
}

.tool-row {
  width: 100%;
  border: 1px solid #dfe5d9;
  border-radius: 14px;
  background: #f4f5ef;
  padding: 11px 13px;
  font-family: inherit;
  text-align: left;
  cursor: pointer;
}

.tool-row.active {
  border-color: #3d5d49;
  background: #fffdf5;
}

.tool-name {
  display: block;
  font-size: 15px;
  color: #294d39;
  font-weight: 600;
}

.tool-meta {
  display: flex;
  justify-content: space-between;
  gap: 8px;
  margin-top: 4px;
  font-size: 12px;
  color: #6b7a6f;
}

.duration {
  font-family: 'Azeret Mono', ui-monospace, monospace;
  font-size: 12px;
}

.tool-detail {
  margin-top: 18px;
  border-radius: 18px;
  background: linear-gradient(115deg, #e4eddd, #f3eddf 74%, #eceee7);
  padding: 16px;
}

.detail-title {
  margin: 0 0 10px;
  font-size: 18px;
  color: #294d39;
  font-weight: 600;
}

.detail-step {
  margin: 12px 0 6px;
  font-size: 13px;
  color: #445c4e;
  font-weight: 600;
}

.player {
  width: 100%;
  margin-top: 6px;
  border-radius: 14px;
  background: #1f2d24;
  aspect-ratio: 16 / 9;
}

.download-button {
  display: block;
  text-align: center;
  border-radius: 999px;
  background: #3d5d49;
  color: #fffdf5;
  font-family: inherit;
  font-size: 14px;
  padding: 12px 16px;
  text-decoration: none;
}

.download-button:active {
  background: #2f4d3a;
}

.player-note {
  margin: 6px 0;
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
