<script setup lang="ts">
// B7（UI 对齐 07_WEBSITE）：工具箱 hub（参考 07_WEBSITE/src/toolbox.tsx 的
// ToolboxHub 组件，桌面 d21 / 移动 m15）——顶部「草稿 · 待 Dr Minna 审核」警示
// 胶囊（C5 采样 token）、大照片 toolbox-open.jpg（桌面 5 个点击热区 → 使用说明、
// 移动隐藏热区）、5 张固定工具卡（图+题+一句话，逐字文案在 constants/toolboxTools.ts）
// → /parent/manual-<id>（C4 已建成）。现有演示视频 + 可打印 PDF 功能原样保留
// （fetchHomeCatalog / fetchPlayUrl 数据源不动），收进页尾「演示视频与打印卡」
// 折叠区（<details>，默认展开：工具列表/演示/下载原是页面主体，默认可见不回退）。
// 浏览工具箱不打断通话计时——本页不碰任何计时逻辑（保持 Spec 04 行为）。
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
import { TOOLBOX_HOTSPOTS, getToolboxTools } from '../../constants/toolboxTools'
import toolboxOpenImg from '../../assets/ref/toolbox-open.jpg'

type LoadState = 'loading' | 'ready' | 'error'

const { locale, t } = useI18n()
const router = useRouter()
const route = useRoute()
const zh = computed(() => locale.value.startsWith('zh'))
const toolboxTools = computed(() => getToolboxTools(locale.value))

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
// the back button into "返回继续聊天". B13 (2026-12-24): the target used to be
// /session/:id — a route that was never registered (dead link, silent no-op
// in the router). Text chat lives at /parent/chat (D3), so both the session
// path and the toolbox hub now return there.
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
  // B13：/session/:id 从未注册（死链）——「返回继续聊天」改指保留的文字聊天页。
  void router.push('/parent/chat')
}

onMounted(() => {
  void load()
})
</script>

<template>
  <ParentHeader />
  <main class="toolbox-page">
    <div class="toolbox-body">
      <div class="toolbox-back-row">
        <button type="button" class="toolbox-back" @click="goBack">
          <svg aria-hidden="true" viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
            <path d="M19 12H5m6-6-6 6 6 6" />
          </svg>
          <span>{{ fromSession && sessionBackId ? t('parent.toolbox.backToChat') : t('u.back') }}</span>
        </button>
      </div>

      <div class="toolbox-badge-row">
        <span class="toolbox-badge">{{ t('parent.toolbox.draftBadge') }}</span>
      </div>

      <h1 class="toolbox-title">{{ t('parent.toolbox.title') }}</h1>

      <!-- d21/m15 大照片：桌面 5 个点击热区（参考站 HOTSPOTS 百分比几何），移动隐藏热区。 -->
      <div class="toolbox-photo">
        <img class="toolbox-photo-img" :src="toolboxOpenImg" alt="" />
        <RouterLink
          v-for="tool in toolboxTools"
          :key="tool.id"
          class="toolbox-hot"
          :to="tool.manualRoute"
          :aria-label="`${tool.title} · ${t('parent.manuals.docTitle')}`"
          :style="{
            left: `${TOOLBOX_HOTSPOTS[tool.id][0]}%`,
            top: `${TOOLBOX_HOTSPOTS[tool.id][1]}%`,
            width: `${TOOLBOX_HOTSPOTS[tool.id][2]}%`,
            height: `${TOOLBOX_HOTSPOTS[tool.id][3]}%`,
          }"
        />
      </div>

      <p class="toolbox-hint">{{ t('parent.toolbox.hubHint') }}</p>

      <nav class="toolbox-cards" :aria-label="t('parent.toolbox.title')">
        <RouterLink v-for="tool in toolboxTools" :key="tool.id" class="toolbox-card" :to="tool.manualRoute">
          <img class="toolbox-card-img" :src="tool.photo" alt="" />
          <span class="toolbox-card-text">
            <span class="toolbox-card-name">{{ tool.title }}</span>
            <span class="toolbox-card-blurb">{{ tool.blurb }}</span>
          </span>
        </RouterLink>
      </nav>

      <!-- 现有演示视频 + 可打印 PDF 功能（数据源调用原样保留），收进页尾折叠区。
           loading/error 态在折叠区外直接可见：目录拉取失败时家长仍能看到失败原因与重试。 -->
      <section v-if="state === 'loading'" class="toolbox-demo" aria-busy="true">
        <div class="state-block">
          <div class="skeleton line-skeleton"></div>
          <div class="skeleton line-skeleton short"></div>
          <p class="state-text">{{ t('parent.toolbox.preparing') }}</p>
        </div>
      </section>

      <section v-else-if="state === 'error'" class="toolbox-demo">
        <div class="state-block">
          <p class="state-text">{{ t('u.loadFailed') }}</p>
          <button type="button" class="ghost-button" @click="load">{{ t('u.retry') }}</button>
        </div>
      </section>

      <details v-else class="toolbox-demo" open>
        <summary class="demo-summary">
          <span class="demo-summary-text">
            <span class="demo-summary-title">{{ t('parent.toolbox.hubSection') }}</span>
            <span class="demo-summary-sub">{{ t('parent.toolbox.copy') }}</span>
          </span>
          <svg aria-hidden="true" class="demo-chevron" viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
            <path d="m6 9 6 6 6-6" />
          </svg>
        </summary>

        <div class="demo-body">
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
        </div>
      </details>
    </div>
  </main>
</template>

<style scoped>
/* 移动优先（参考 m15，逻辑 px = m15 稿 /2），≥1280 切桌面（d21，AM8 断点口径）。 */
.toolbox-page {
  min-height: 100dvh;
  background: var(--color-page);
}

.toolbox-body {
  padding: 22px 18px 28px;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 14px;
}

.toolbox-back-row {
  width: 100%;
  display: flex;
  justify-content: flex-end;
}

.toolbox-back {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  border: none;
  background: transparent;
  font-family: inherit;
  font-size: 14px;
  font-weight: 500;
  color: var(--color-primary);
  cursor: pointer;
  padding: 0;
}

/* 草稿胶囊：参考 toolbox.tsx Badge（值 = C5 预留的 d21 采样 token）。 */
.toolbox-badge-row {
  display: flex;
  justify-content: center;
}

.toolbox-badge {
  background: var(--color-admin-badge-draft);
  border: 1px solid var(--color-admin-badge-draft-border);
  border-radius: var(--radius-pill);
  padding: 3px 12px;
  font-size: 12px;
  line-height: 18px;
  font-weight: 500;
  color: var(--color-admin-badge-draft-text);
}

.toolbox-title {
  margin: 0;
  width: 100%;
  text-align: center;
  font-family: var(--font-sans);
  font-size: 26px;
  line-height: 36px;
  font-weight: 600;
  color: var(--color-forest-deep);
}

/* 大照片（toolbox-open.jpg 4:3）：卡底 + 柔阴影，热区仅桌面显示。 */
.toolbox-photo {
  position: relative;
  width: 100%;
  aspect-ratio: 4 / 3;
  border-radius: 22px;
  overflow: hidden;
  background: var(--color-card);
  box-shadow: var(--shadow-card);
}

.toolbox-photo-img {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  object-fit: cover;
}

.toolbox-hot {
  position: absolute;
  display: none;
  border-radius: 18px;
}

.toolbox-hint {
  margin: 0;
  width: 100%;
  text-align: center;
  font-size: 14px;
  line-height: 22px;
  color: var(--color-body);
}

/* 5 张固定工具卡：移动单列横排（m15），桌面 5 列纵排（d21）。 */
.toolbox-cards {
  width: 100%;
  display: grid;
  grid-template-columns: 1fr;
  gap: 12px;
  margin-top: 4px;
}

.toolbox-card {
  background: var(--color-card);
  box-shadow: var(--shadow-card);
  border-radius: 20px;
  padding: 12px;
  display: flex;
  flex-direction: row;
  align-items: center;
  gap: 14px;
  text-decoration: none;
  transition: transform 0.15s;
}

.toolbox-card:hover {
  transform: translateY(-2px);
}

.toolbox-card-img {
  width: 76px;
  height: 76px;
  border-radius: 14px;
  flex: none;
  object-fit: cover;
}

.toolbox-card-text {
  display: flex;
  flex-direction: column;
  gap: 4px;
  min-width: 0;
}

.toolbox-card-name {
  font-size: 16px;
  line-height: 24px;
  font-weight: 600;
  color: var(--color-heading);
}

.toolbox-card-blurb {
  font-size: 13px;
  line-height: 20px;
  color: var(--color-body);
}

/* 页尾「演示视频与打印卡」折叠区（既有功能的融壳）。 */
.toolbox-demo {
  width: 100%;
  background: var(--color-card);
  border-radius: 20px;
  box-shadow: var(--shadow-card);
  padding: 14px 14px;
}

.demo-summary {
  list-style: none;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  cursor: pointer;
}

.demo-summary::-webkit-details-marker {
  display: none;
}

.demo-summary-text {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.demo-summary-title {
  font-size: 17px;
  line-height: 26px;
  font-weight: 600;
  color: var(--color-primary);
}

.demo-summary-sub {
  font-size: 13px;
  line-height: 20px;
  color: var(--color-body);
}

.demo-chevron {
  flex: none;
  color: var(--color-primary);
  transition: transform 0.15s;
}

.toolbox-demo[open] .demo-chevron {
  transform: rotate(180deg);
}

.demo-body {
  padding-top: 12px;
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
  border: 1px solid var(--color-border);
  border-radius: 14px;
  background: var(--color-panel);
  padding: 11px 13px;
  font-family: inherit;
  text-align: left;
  cursor: pointer;
}

.tool-row.active {
  border-color: var(--color-primary);
  background: var(--color-card);
}

.tool-name {
  display: block;
  font-size: 15px;
  color: var(--color-heading);
  font-weight: 600;
}

.tool-meta {
  display: flex;
  justify-content: space-between;
  gap: 8px;
  margin-top: 4px;
  font-size: 12px;
  color: var(--color-body);
}

.duration {
  font-family: var(--font-mono);
  font-size: 12px;
}

.tool-detail {
  margin-top: 18px;
  border-radius: 14px;
  background: var(--color-mint-panel);
  padding: 16px;
}

.detail-title {
  margin: 0 0 10px;
  font-size: 18px;
  color: var(--color-heading);
  font-weight: 600;
}

.detail-step {
  margin: 12px 0 6px;
  font-size: 13px;
  color: var(--color-primary);
  font-weight: 600;
}

.player {
  width: 100%;
  margin-top: 6px;
  border-radius: 14px;
  background: var(--color-stage);
  aspect-ratio: 16 / 9;
}

.download-button {
  display: block;
  text-align: center;
  border-radius: var(--radius-pill);
  background: var(--color-primary);
  color: var(--color-card);
  font-family: inherit;
  font-size: 14px;
  padding: 12px 16px;
  text-decoration: none;
}

.download-button:hover {
  background: var(--color-primary-active);
}

.player-note {
  margin: 6px 0;
  font-size: 12px;
  color: var(--color-body);
}

.player-note.error {
  color: var(--color-urgent);
}

.inline-retry {
  border: none;
  background: transparent;
  font-family: inherit;
  font-size: 12px;
  color: var(--color-primary);
  text-decoration: underline;
  text-underline-offset: 3px;
  cursor: pointer;
}

.ghost-button {
  border: 1px solid var(--color-primary);
  border-radius: var(--radius-pill);
  background: transparent;
  color: var(--color-primary);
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
  background: var(--color-mint-panel);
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
  color: var(--color-body);
}

.empty-text {
  margin: 0;
  font-size: 13px;
  color: var(--color-body);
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

/* 键盘焦点提示（参考站 toolbox.css 同款）。 */
.toolbox-back:focus-visible,
.toolbox-hot:focus-visible,
.toolbox-card:focus-visible,
.demo-summary:focus-visible {
  outline: 3px solid var(--color-primary);
  outline-offset: 3px;
}

/* 桌面（参考 d21）：大照片 760px + 5 个热区，工具卡 1240px 五列纵排。 */
@media (min-width: 1280px) {
  .toolbox-body {
    padding: 40px 0 56px;
    gap: 18px;
  }

  .toolbox-back {
    font-size: 16px;
  }

  .toolbox-back svg {
    width: 20px;
    height: 20px;
  }

  .toolbox-badge {
    font-size: 14px;
    line-height: 20px;
  }

  .toolbox-title {
    font-size: 40px;
    line-height: 52px;
  }

  .toolbox-photo {
    width: 760px;
    border-radius: 30px;
  }

  .toolbox-hot {
    display: block;
  }

  .toolbox-hot:hover {
    background: rgba(255, 255, 255, 0.16);
    box-shadow:
      0 0 0 3px var(--color-panel),
      0 0 0 6px var(--color-primary);
  }

  .toolbox-hint {
    font-size: 18px;
    line-height: 28px;
  }

  .toolbox-cards {
    width: min(1240px, 100%);
    grid-template-columns: repeat(5, 1fr);
    gap: 20px;
    margin-top: 10px;
  }

  .toolbox-card {
    flex-direction: column;
    border-radius: 24px;
    padding: 18px;
    gap: 12px;
  }

  .toolbox-card-img {
    width: 180px;
    height: 180px;
    border-radius: 18px;
  }

  .toolbox-card-text {
    align-items: center;
    text-align: center;
  }

  .toolbox-card-name {
    font-size: 19px;
    line-height: 28px;
  }

  .toolbox-card-blurb {
    font-size: 15px;
    line-height: 23px;
  }

  .toolbox-demo {
    width: min(1240px, 100%);
    border-radius: 26px;
    padding: 18px 26px;
  }
}
</style>
