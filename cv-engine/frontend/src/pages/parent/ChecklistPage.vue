<script setup lang="ts">
// C3：孩子发展检查清单（UI 对齐 07_WEBSITE，参考屏 d15 桌面 / m11 移动）。
// 题库 / tab / desktopOnly 过滤 / 统计都在 src/constants/checklistQuestions.ts
// （纯逻辑，单测覆盖）；本页只做版式与本地交互：换 tab、每题三选、看结果统计卡。
// 文案全部走 i18n（zh-CN = 参考稿逐字）；颜色全部走 tokens.css 的 C3 token 组。
// 断点与壳同源（<1280px 一律移动版式）：桌面 4 题（2×2 卡），移动过滤
// desktopOnly 后 3 题（参考 m11 没有「社交」卡）。
// 参考稿说明条写明「你的回答不会保存」——答案只放本地 ref，不写任何服务。
// 基线渲染不依赖交互：进页即渲染 标题/说明条/年龄行/tab/题卡/看结果。
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { useRouter } from 'vue-router'
import ParentHeader from '../../components/parent/ParentHeader.vue'
import {
  OPTIONS,
  TABS,
  TAB_TITLE_KEYS,
  summarizeChecklist,
  visibleQuestions,
  type ChecklistAnswers,
  type ChecklistOptionId,
  type ChecklistTabId,
} from '../../constants/checklistQuestions'

// 移动版式阈值与 App.vue / ParentHeader / B1 home 同源（<1280px）。
const MOBILE_QUERY = '(max-width: 1279px)'
const isMobileViewport = ref(false)
let mediaQuery: MediaQueryList | null = null

function onMediaChange(event: MediaQueryListEvent): void {
  isMobileViewport.value = event.matches
}

onMounted(() => {
  mediaQuery = window.matchMedia(MOBILE_QUERY)
  isMobileViewport.value = mediaQuery.matches
  mediaQuery.addEventListener('change', onMediaChange)
})

onBeforeUnmount(() => {
  mediaQuery?.removeEventListener('change', onMediaChange)
  mediaQuery = null
})

const { t } = useI18n()
const router = useRouter()

const activeTab = ref<ChecklistTabId>('development')
// 参考 replica（d15/m11 的 answers state）：跨 tab 共享的单一映射，换 tab 不清答案。
const answers = ref<ChecklistAnswers>({})
const showResult = ref(false)

// 当前版式要渲染的题：移动滤掉 desktopOnly（真不渲染，不是 CSS 藏）。
const questions = computed(() => visibleQuestions(activeTab.value, isMobileViewport.value))
const summary = computed(() => summarizeChecklist(answers.value))

function switchTab(tab: ChecklistTabId): void {
  activeTab.value = tab
}

function selectOption(questionId: string, optionId: ChecklistOptionId): void {
  answers.value[questionId] = optionId
}

function seeResults(): void {
  showResult.value = true
}

function goHome(): void {
  void router.push('/parent')
}

// m11 左上返回箭头指向实用工具箱（参考站 checklist 从工具箱卡进入）。
function goToolbox(): void {
  void router.push('/parent/toolbox')
}
</script>

<template>
  <ParentHeader />
  <main class="cl-page">
    <!-- m11：左上返回（→ 实用工具箱）；桌面参考稿（d15）没有返回箭头。 -->
    <button
      v-if="isMobileViewport"
      type="button"
      class="cl-back"
      data-testid="cl-back"
      :aria-label="t('u.back')"
      @click="goToolbox"
    >
      <svg viewBox="0 0 12 20" aria-hidden="true" class="cl-back-icon">
        <path d="M10 2 2 10l8 8" />
      </svg>
    </button>

    <h1 class="cl-title" data-testid="cl-title">{{ t('parent.checklist.title') }}</h1>
    <p class="cl-note" data-testid="cl-note">{{ t('parent.checklist.note') }}</p>

    <!-- 参考稿的年龄行是单一取值展示（2 至 3 岁），replica 未接交互，按静态呈现。 -->
    <div class="cl-age-row">
      <span class="cl-age-label">{{ t('parent.checklist.ageLabel') }}</span>
      <span class="cl-age-select" data-testid="cl-age">
        {{ t('parent.checklist.ageValue') }}
        <svg viewBox="0 0 24 24" aria-hidden="true" class="cl-chev">
          <path d="m6 9 6 6 6-6" />
        </svg>
      </span>
    </div>

    <div class="cl-tabs" role="tablist" :aria-label="t('parent.checklist.title')">
      <button
        v-for="tab in TABS"
        :key="tab"
        type="button"
        role="tab"
        class="cl-tab"
        :class="{ 'is-active': activeTab === tab }"
        :aria-selected="activeTab === tab"
        :data-testid="`cl-tab-${tab}`"
        @click="switchTab(tab)"
      >
        {{ t(TAB_TITLE_KEYS[tab]) }}
      </button>
    </div>

    <div class="cl-cards">
      <section
        v-for="question in questions"
        :key="question.id"
        class="cl-card"
        :data-testid="`cl-card-${question.id}`"
      >
        <span class="cl-chip">{{ t(question.categoryKey) }}</span>
        <p class="cl-q">{{ t(question.textKey) }}</p>
        <div class="cl-opts" role="radiogroup" :aria-label="t(question.textKey)">
          <button
            v-for="option in OPTIONS"
            :key="option.id"
            type="button"
            role="radio"
            class="cl-opt"
            :class="{ 'is-selected': answers[question.id] === option.id }"
            :aria-checked="answers[question.id] === option.id"
            :data-testid="`cl-opt-${question.id}-${option.id}`"
            @click="selectOption(question.id, option.id)"
          >
            {{ t(option.labelKey) }}
          </button>
        </div>
      </section>
    </div>

    <!-- 看结果 → 统计卡（会了 N / 待关注 M）+ 返回首页（任务接口定义）。 -->
    <section v-if="showResult" class="cl-result" data-testid="cl-result" aria-live="polite">
      <p class="cl-stat" data-testid="cl-stat-done">
        {{ t('parent.checklist.statDone', { n: summary.done }) }}
      </p>
      <p class="cl-stat" data-testid="cl-stat-watch">
        {{ t('parent.checklist.statWatch', { n: summary.watch }) }}
      </p>
      <button type="button" class="cl-home" data-testid="cl-back-home" @click="goHome">
        {{ t('parent.checklist.backHome') }}
      </button>
    </section>

    <button type="button" class="cl-cta" data-testid="cl-see-results" @click="seeResults">
      {{ t('parent.checklist.seeResults') }}
    </button>
  </main>
</template>

<style scoped>
/* 移动优先（m11，390 基准）；≥1280px 走桌面版式（d15）。颜色只引用 token。 */
.cl-page {
  min-height: 100dvh;
  background: var(--color-page);
  padding: 0 16px 56px;
  font-family: var(--font-sans);
}

.cl-back {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 44px;
  height: 44px;
  margin: 6px 0 0 -8px;
  padding: 0;
  border: 0;
  background: transparent;
  color: var(--color-primary);
  cursor: pointer;
}

.cl-back-icon {
  width: 12px;
  height: 20px;
  fill: none;
  stroke: currentColor;
  stroke-width: 1.6;
  stroke-linecap: round;
  stroke-linejoin: round;
}

.cl-title {
  margin: 0 0 12px;
  font-family: var(--font-sans);
  font-size: 24px;
  font-weight: 600;
  line-height: 1.3;
  color: var(--color-checklist-title-mobile);
  text-align: center;
}

.cl-note {
  margin: 0;
  padding: 14px 16px;
  border-radius: var(--radius-card);
  background: var(--color-note-bg-mobile);
  color: var(--color-heading);
  font-size: 14px;
  line-height: 1.6;
}

.cl-age-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin: 20px 0 16px;
}

.cl-age-label {
  color: var(--color-primary);
  font-size: 16px;
  font-weight: 500;
}

.cl-age-select {
  display: inline-flex;
  align-items: center;
  gap: 12px;
  padding: 9px 16px;
  border: 1.5px solid var(--color-border);
  border-radius: var(--radius-pill);
  background: var(--color-panel);
  color: var(--color-heading);
  font-size: 15px;
}

.cl-chev {
  width: 16px;
  height: 16px;
  fill: none;
  stroke: var(--color-primary);
  stroke-width: 2;
  stroke-linecap: round;
  stroke-linejoin: round;
}

.cl-tabs {
  display: flex;
  gap: 2px;
  padding: 4px;
  border-radius: var(--radius-pill);
  background: var(--color-tabtrack-mobile);
  overflow: hidden;
}

.cl-tab {
  flex: 1 1 0;
  min-width: 0;
  padding: 10px 6px;
  border: 0;
  border-radius: var(--radius-pill);
  background: transparent;
  color: var(--color-heading);
  font-family: inherit;
  font-size: 12px;
  line-height: 1.3;
  /* 移动版式 390 下等分三枚（≈115px）装不下「ADHD（专注力和活动量）」单行
     （≈140px）——nowrap 会让选中 tab 的奶油字溢出到奶油轨道上（奶油对奶油，
     边缘字隐形，fix round 1）。允许在胶囊内换行，长标签变两行、全部落在
     选中绿底上；桌面宽度充足，媒体块内恢复 nowrap 单行。 */
  white-space: normal;
  cursor: pointer;
}

.cl-tab.is-active {
  background: var(--color-sage-tab-mobile);
  color: var(--color-footer-text);
  font-weight: 500;
}

.cl-cards {
  display: grid;
  gap: 16px;
  margin-top: 16px;
}

.cl-card {
  padding: 14px 14px 16px;
  border-radius: var(--radius-card);
  background: var(--color-card-mobile);
  box-shadow: var(--shadow-card);
}

.cl-chip {
  display: inline-flex;
  padding: 4px 12px;
  border-radius: var(--radius-pill);
  background: var(--color-chip-bg-mobile);
  color: var(--color-heading);
  font-size: 12px;
  font-weight: 500;
}

.cl-q {
  margin: 10px 0 12px;
  color: var(--color-heading);
  font-size: 16px;
  line-height: 1.45;
}

.cl-opts {
  display: flex;
  gap: 10px;
}

.cl-opt {
  flex: 1 1 0;
  min-width: 0;
  height: 44px;
  padding: 0 6px;
  border: 1.5px solid var(--color-border);
  border-radius: var(--radius-pill);
  background: var(--color-card-mobile);
  color: var(--color-heading);
  font-family: inherit;
  font-size: 14px;
  white-space: nowrap;
  cursor: pointer;
}

.cl-opt.is-selected {
  border-color: var(--color-sage-tab-mobile);
  background: var(--color-sage-tab-mobile);
  color: var(--color-footer-text);
}

.cl-cta {
  display: block;
  width: 100%;
  height: 50px;
  margin-top: 24px;
  border: 0;
  border-radius: var(--radius-pill);
  background: var(--color-sage-cta-mobile);
  color: var(--color-footer-text);
  font-family: inherit;
  font-size: 17px;
  font-weight: 600;
  cursor: pointer;
}

.cl-result {
  margin-top: 16px;
  padding: 18px 16px;
  border-radius: var(--radius-card);
  background: var(--color-card-mobile);
  box-shadow: var(--shadow-card);
  text-align: center;
}

.cl-stat {
  margin: 4px 0;
  color: var(--color-heading);
  font-size: 16px;
  font-weight: 500;
}

.cl-home {
  display: block;
  width: 100%;
  height: 44px;
  margin-top: 12px;
  border: 1.5px solid var(--color-primary);
  border-radius: var(--radius-pill);
  background: transparent;
  color: var(--color-primary);
  font-family: inherit;
  font-size: 15px;
  cursor: pointer;
}

/* ---- 桌面（d15，≥1280px）：衬线大标题、说明条胶囊化、2×2 题卡 ---- */
@media (min-width: 1280px) {
  .cl-page {
    max-width: 1366px;
    margin: 0 auto;
    padding: 8px 40px 72px;
  }

  .cl-title {
    margin: 12px 0 16px;
    font-family: var(--font-serif);
    font-size: 44px;
    font-weight: 700;
    color: var(--color-checklist-title);
  }

  .cl-note {
    padding: 16px 32px;
    border-radius: var(--radius-pill);
    background: var(--color-note-bg);
    font-size: 15px;
    text-align: center;
  }

  .cl-age-row {
    justify-content: flex-start;
    gap: 28px;
    margin: 28px 0 20px;
  }

  .cl-age-label {
    color: var(--color-heading);
    font-size: 17px;
    font-weight: 400;
  }

  .cl-age-select {
    padding: 10px 20px;
    font-size: 16px;
  }

  .cl-tabs {
    gap: 8px;
    padding: 6px;
    background: var(--color-tabtrack);
  }

  .cl-tab {
    padding: 14px 16px;
    font-size: 16px;
    white-space: nowrap; /* 桌面每枚 ≈420px，长标签单行装得下（参考 d15 单行）。 */
  }

  .cl-tab.is-active {
    background: var(--color-sage-tab);
  }

  .cl-cards {
    grid-template-columns: 1fr 1fr;
    gap: 24px;
    margin-top: 24px;
  }

  .cl-card {
    padding: 22px 26px 26px;
    background: var(--color-card);
  }

  .cl-chip {
    background: var(--color-chip-bg);
    font-size: 13px;
  }

  .cl-q {
    font-size: 18px;
    margin: 14px 0 16px;
  }

  .cl-opt {
    height: 48px;
    background: var(--color-pill-bg);
    font-size: 15px;
  }

  .cl-opt.is-selected {
    background: var(--color-sage-tab);
    border-color: var(--color-sage-tab);
  }

  .cl-cta {
    width: auto;
    margin: 36px auto 0;
    padding: 0 120px;
    height: 56px;
    background: var(--color-sage-cta);
    font-size: 18px;
  }

  .cl-result {
    max-width: 560px;
    margin: 20px auto 0;
    background: var(--color-card);
  }
}
</style>
