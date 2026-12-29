<script setup lang="ts">
// C1（UI 对齐 07_WEBSITE d20 桌面 / m14 移动）：家长知情与确认书真页，
// 取代 A2 时代的占位卡。参考屏结构 = 字标（链去 /login，参考 Link to="signin"）
// + 分隔线 + 居中文档题 + 「致家长」引言卡 + 正文五节卡 + 「六、您的确认」卡
// （四只 checkbox，全勾才能点「同意并继续」→ /consent，携带 redirect 透传）
// + 下载打印（window.print()，打印时按钮行隐藏——参考站 toolbox.css 同款思路）。
// 正文逐字在 constants/disclaimerSections.ts（texts/d20，与 m14 零漂移）；
// 外壳文案走 i18n parent.disclaimer.*（按钮沿用 parent.consent.submit 的
// 同一句参考稿文案「同意并继续」）。
// 流程（D4 拍板）：登录 → 本页逐条知情 → /consent 开始之前 → 目标页（缺省
// 首页）；?redirect 提示由 LoginPage 挂上后经本页 agree() 原样带到 /consent
// （fix round 1：提示不得半路丢失）。
// 已同意家长直访（B3 的 /consent/latest accepted）：只读态——四只勾选框
// 预勾并禁用，顶部一条只读说明；没有确认过的家长四框全空。
// AM7 修复（挂账项）：占位页曾挂 ParentHeader，其账号胶囊在未登录时会
// 打 /auth/me；本页按参考屏不挂任何 Header，只有字标。
import { computed, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import LocaleSwitcher from '../../components/parent/LocaleSwitcher.vue'
import {
  DISCLAIMER_ACKNOWLEDGMENTS,
  getDisclaimerCheckboxes,
  getDisclaimerIntro,
  getDisclaimerSections,
} from '../../constants/disclaimerSections'
import { getLatestConsent } from '../../services/parentAuth'

const { t, locale } = useI18n()
const route = useRoute()
const router = useRouter()

const disclaimerIntro = computed(() => getDisclaimerIntro(locale.value))
const disclaimerSections = computed(() => getDisclaimerSections(locale.value))
const disclaimerCheckboxes = computed(() => getDisclaimerCheckboxes(locale.value))

// 正文前五节（各自一张卡）；s6 单独渲染（卡内是四只勾选框）。
const bodySections = computed(() => disclaimerSections.value.filter((section) => section.id !== 's6'))
const confirmSection = computed(() => disclaimerSections.value.find((section) => section.id === 's6'))

/** 四条确认勾选状态（d20：ready = 四框全勾才能继续）。 */
const checked = ref<Record<string, boolean>>(
  Object.fromEntries(DISCLAIMER_ACKNOWLEDGMENTS.map((item) => [item.id, false])),
)

/** 已同意家长直访：只读态（预勾 + 禁用，不可再改）。 */
const readonly = ref(false)

const ready = computed(() => disclaimerCheckboxes.value.every((item) => checked.value[item.id]))

onMounted(async () => {
  try {
    const latest = await getLatestConsent()
    if (latest.accepted === true) {
      readonly.value = true
      for (const item of DISCLAIMER_ACKNOWLEDGMENTS) checked.value[item.id] = true
    }
  } catch {
    // 读取失败不拦流程：按未确认的交互态走（已同意家长最多再看一次确认书）。
  }
})

/** 同意并继续 → /consent（redirect 提示透传，consent 接受后落地原目标）。 */
function agree(): void {
  if (!ready.value) return
  const redirect = typeof route.query.redirect === 'string' ? route.query.redirect : ''
  void router.push(redirect ? { path: '/consent', query: { redirect } } : { path: '/consent' })
}

/** 参考站工具页同款「下载打印」：打印/另存 PDF，打印样式见底部 @media print。 */
function printPage(): void {
  window.print()
}
</script>

<template>
  <main class="disclaimer-page">
    <header class="disc-head">
      <RouterLink class="disc-wm" to="/login">Ask Dr Minna</RouterLink>
      <LocaleSwitcher />
    </header>
    <div class="disc-rule" role="presentation" />

    <article class="disc-doc">
      <h1 class="disc-h1">{{ disclaimerIntro.title }}</h1>

      <section class="disc-card" :aria-label="t('parent.disclaimer.introAria')">
        <p class="disc-to">{{ disclaimerIntro.to }}</p>
        <p class="disc-intro">{{ disclaimerIntro.intro }}</p>
      </section>

      <section v-for="section in bodySections" :key="section.id" class="disc-card" :aria-label="section.heading">
        <h2 class="disc-h2">{{ section.heading }}</h2>
        <p v-for="(paragraph, index) in section.paragraphs" :key="index" class="disc-body">
          {{ paragraph }}
        </p>
      </section>

      <section v-if="confirmSection" class="disc-card" :aria-label="confirmSection.heading">
        <h2 class="disc-h2">{{ confirmSection.heading }}</h2>
        <p v-if="readonly" class="disc-readonly" data-testid="disclaimer-readonly">
          {{ t('parent.disclaimer.acceptedNotice') }}
        </p>
        <label
          v-for="(item, index) in disclaimerCheckboxes"
          :key="item.id"
          class="disc-check-row"
          :class="{ 'disc-check-row--readonly': readonly }"
          :data-testid="`disclaimer-check-row-${index + 1}`"
        >
          <input
            v-model="checked[item.id]"
            type="checkbox"
            class="disc-check"
            :disabled="readonly"
            :data-testid="`disclaimer-check-${index + 1}`"
          >
          <span class="disc-check-text">{{ item.text }}</span>
        </label>
      </section>

      <div class="disc-actions">
        <button type="button" class="disc-cta" :disabled="!ready" data-testid="disclaimer-cta" @click="agree">
          {{ t('parent.consent.submit') }}
        </button>
        <button type="button" class="disc-print" data-testid="disclaimer-print" @click="printPage">
          <svg aria-hidden="true" viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
            <path d="M12 4v11m-5-5 5 5 5-5M5 19.5h14" />
          </svg>
          <span>{{ t('parent.disclaimer.print') }}</span>
        </button>
      </div>
    </article>
  </main>
</template>

<style scoped>
/* ---- 移动版式（m14，390 基准：稿面 780@2x，逻辑 px = 稿 /2） ---- */
.disclaimer-page {
  min-height: 100dvh;
  background: var(--color-page);
  padding-bottom: 28px;
}

.disc-head {
  height: 65px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 0 20px;
}

.disc-wm {
  font-family: var(--font-serif);
  font-size: 19px;
  font-weight: 500;
  color: var(--color-wordmark);
  text-decoration: none;
}

.disc-rule {
  height: 2px;
  background: var(--color-border);
}

.disc-doc {
  width: calc(100% - 36px);
  margin: 25px auto 0;
  display: flex;
  flex-direction: column;
}

.disc-h1 {
  margin: 0 0 20px;
  font-family: var(--font-sans);
  font-size: 23px;
  font-weight: 500;
  line-height: 33px;
  color: var(--color-forest-deep);
  text-align: center;
}

.disc-card {
  background: var(--color-card);
  border-radius: 18px;
  box-shadow: var(--shadow-card);
  padding: 17px 18px;
  margin-bottom: 14px;
  box-sizing: border-box;
}

.disc-to {
  margin: 0;
  font-size: 15px;
  font-weight: 600;
  line-height: 25px;
  color: var(--color-heading);
}

.disc-intro {
  margin: 0;
  font-size: 15px;
  line-height: 26px;
  color: var(--color-body);
}

.disc-h2 {
  margin: 0 0 4px;
  font-size: 16.5px;
  font-weight: 600;
  line-height: 25px;
  color: var(--color-primary);
}

.disc-body {
  margin: 0;
  font-size: 14.5px;
  line-height: 25px;
  color: var(--color-body);
}

.disc-readonly {
  margin: 0 0 8px;
  font-size: 13px;
  line-height: 20px;
  color: var(--color-warn);
  background: var(--color-warn-bg);
  border-radius: 12px;
  padding: 8px 12px;
}

.disc-check-row {
  display: flex;
  align-items: flex-start;
  gap: 11px;
  padding: 5px 0;
  cursor: pointer;
}

/* C1M2 (deferred pool): the readonly replay renders disabled checkboxes — the
   row is no longer a click target, so the hand cursor goes. */
.disc-check-row--readonly {
  cursor: default;
}

.disc-check {
  flex: none;
  width: 20px;
  height: 20px;
  margin: 2px 0 0;
  accent-color: var(--color-primary);
  cursor: pointer;
}

.disc-check:disabled {
  cursor: default;
}

.disc-check-text {
  font-size: 14.5px;
  line-height: 24px;
  color: var(--color-heading);
}

.disc-actions {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 12px;
  padding-top: 5px;
}

.disc-cta {
  width: 100%;
  height: 48px;
  border: none;
  border-radius: 24px;
  background: var(--color-disclaimer-cta);
  box-shadow: var(--shadow-disclaimer-cta);
  font-family: var(--font-sans);
  font-size: 17px;
  font-weight: 500;
  color: var(--color-card);
  cursor: pointer;
}

.disc-cta:active {
  background: var(--color-primary-active);
}

.disc-cta:disabled {
  opacity: 0.45;
  box-shadow: none;
  cursor: not-allowed;
}

.disc-print {
  height: 44px;
  padding: 0 30px;
  border: 2px solid var(--color-primary);
  border-radius: var(--radius-pill);
  background: var(--color-panel);
  color: var(--color-primary);
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 10px;
  font-family: var(--font-sans);
  font-size: 15px;
  font-weight: 500;
  cursor: pointer;
}

.disc-print:hover {
  background: var(--color-card);
}

.disc-wm:focus-visible,
.disc-cta:focus-visible,
.disc-print:focus-visible {
  outline: 3px solid var(--color-primary);
  outline-offset: 3px;
}

/* ---- 桌面版式（d20，1440 基准：正文栏 1124 = 1440 - 2×158） ---- */
@media (min-width: 1280px) {
  .disc-head {
    height: 88px;
    padding: 0 44px;
  }

  .disc-wm {
    font-size: 38px;
  }

  .disc-doc {
    width: calc(100% - 316px);
    max-width: 1124px;
    margin-top: 42px;
  }

  .disc-h1 {
    margin-bottom: 30px;
    font-size: 40px;
    line-height: 56px;
  }

  .disc-card {
    border-radius: 26px;
    padding: 30px 44px;
    margin-bottom: 18px;
  }

  .disc-to {
    font-size: 22px;
    line-height: 36px;
  }

  .disc-intro {
    font-size: 21px;
    line-height: 36px;
  }

  .disc-h2 {
    margin-bottom: 8px;
    font-size: 25px;
    line-height: 36px;
  }

  .disc-body {
    font-size: 20px;
    line-height: 35px;
  }

  .disc-readonly {
    margin-bottom: 12px;
    font-size: 15px;
    line-height: 24px;
    border-radius: 14px;
    padding: 10px 16px;
  }

  .disc-check-row {
    gap: 18px;
    padding: 10px 0;
  }

  .disc-check {
    width: 28px;
    height: 28px;
    margin: 3px 0 0;
  }

  .disc-check-text {
    font-size: 20px;
    line-height: 34px;
  }

  .disc-actions {
    flex-direction: row;
    justify-content: center;
    gap: 18px;
    padding-top: 6px;
  }

  .disc-cta {
    width: 354px;
    height: 70px;
    border-radius: 35px;
    font-size: 24px;
  }

  .disc-print {
    height: 60px;
    padding: 0 34px;
    font-size: 16px;
  }
}

/* 打印 / 另存 PDF（参考站 toolbox.css 同款思路）：去掉底色与阴影，
   按钮行隐藏，确认书正文连续排版；已同意只读提示一并隐藏。 */
@media print {
  .disclaimer-page {
    background: transparent;
    padding: 0;
  }

  .disc-actions,
  .disc-readonly {
    display: none;
  }

  .disc-doc {
    width: auto;
    max-width: none;
    margin-top: 24px;
  }

  .disc-card {
    box-shadow: none;
    border: 1px solid var(--color-border);
    break-inside: avoid;
  }
}
</style>
