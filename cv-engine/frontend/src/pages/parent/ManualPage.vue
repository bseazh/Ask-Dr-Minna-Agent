<script setup lang="ts">
// C4（UI 对齐 07_WEBSITE）：五份工具使用说明共用模板（参考 07_WEBSITE/src/
// toolbox.tsx 的 Manual 组件，桌面 d22–d26=900px 单栏文档，移动 m16–m20=堆叠）。
// 正文逐字内容在 constants/manuals.ts（MANUALS，草稿 · 待 Dr Minna 审核）；
// 界面文案走 i18n parent.manuals.*。入口：工具箱 hub（B7）的 /parent/manual-<id>。
// 底部「下载打印」= window.print()（参考站同款交互，打印时隐藏胶囊/按钮），
// 「回去和 Dr Minna 接着聊」→ 文字聊天页。
import { computed } from 'vue'
import { useRoute } from 'vue-router'
import { useI18n } from 'vue-i18n'
import ParentHeader from '../../components/parent/ParentHeader.vue'
import { getManual, MANUAL_IDS, type ManualId } from '../../constants/manuals'

const route = useRoute()
const { locale, t } = useI18n()

const manualId = computed(() => (typeof route.params.id === 'string' ? route.params.id : ''))
const manual = computed(() =>
  (MANUAL_IDS as string[]).includes(manualId.value)
    ? getManual(manualId.value as ManualId, locale.value)
    : null,
)

function printPage(): void {
  window.print()
}
</script>

<template>
  <ParentHeader />
  <main class="manual-page">
    <article v-if="manual" class="manual-doc">
      <div class="manual-back-row">
        <RouterLink class="manual-back" to="/parent/toolbox">
          <svg aria-hidden="true" viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
            <path d="M19 12H5m6-6-6 6 6 6" />
          </svg>
          <span>{{ t('u.back') }}</span>
        </RouterLink>
      </div>

      <div class="manual-badge-row">
        <span v-if="manual.draftBadge" class="manual-badge">{{ t('parent.manuals.badge') }}</span>
      </div>

      <header class="manual-head">
        <img class="manual-img" :src="manual.image" alt="" />
        <div class="manual-head-text">
          <h1 class="manual-name">{{ manual.title }}</h1>
          <p class="manual-short">{{ manual.short }}</p>
        </div>
      </header>

      <section class="manual-sec">
        <h2 class="manual-sec-title">{{ t('parent.manuals.what') }}</h2>
        <p v-for="line in manual.sections.what" :key="line" class="manual-copy">{{ line }}</p>
      </section>

      <section class="manual-sec">
        <h2 class="manual-sec-title">{{ t('parent.manuals.when') }}</h2>
        <p v-for="line in manual.sections.when" :key="line" class="manual-copy">{{ line }}</p>
      </section>

      <section class="manual-sec">
        <h2 class="manual-sec-title">{{ t('parent.manuals.how') }}</h2>
        <ol class="manual-steps">
          <li v-for="(step, index) in manual.sections.steps" :key="step" class="manual-step">
            <span class="manual-step-num" aria-hidden="true">{{ index + 1 }}</span>
            <span class="manual-copy">{{ step }}</span>
          </li>
        </ol>
      </section>

      <section class="manual-sec">
        <h2 class="manual-sec-title">{{ t('parent.manuals.say') }}</h2>
        <div v-for="line in manual.sections.say" :key="line" class="manual-say">
          <p class="manual-copy">{{ line }}</p>
        </div>
      </section>

      <section class="manual-sec">
        <h2 class="manual-sec-title">{{ t('parent.manuals.care') }}</h2>
        <p v-for="line in manual.sections.caution" :key="line" class="manual-copy">{{ line }}</p>
      </section>

      <div class="manual-actions">
        <button type="button" class="manual-btn-print" @click="printPage">
          <svg aria-hidden="true" viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
            <path d="M12 4v11m-5-5 5 5 5-5M5 19.5h14" />
          </svg>
          <span>{{ t('parent.manuals.print') }}</span>
        </button>
        <RouterLink class="manual-btn-chat" to="/parent/chat">{{ t('parent.manuals.chat') }}</RouterLink>
      </div>

      <section class="manual-source">
        <h2 class="manual-source-title">{{ t('parent.manuals.source') }}</h2>
        <p class="manual-source-copy">{{ manual.sections.source }}</p>
      </section>
    </article>

    <!-- 未知 id（如误敲 /parent/manual-xxx）：给一张兜底卡，不允许裸空白。 -->
    <section v-else class="manual-missing">
      <h1 class="manual-name">{{ t('parent.manuals.notFoundTitle') }}</h1>
      <p class="manual-copy">{{ t('parent.manuals.notFoundBody') }}</p>
      <RouterLink class="manual-btn-chat" to="/parent/toolbox">{{ t('u.back') }}</RouterLink>
    </section>
  </main>
</template>

<style scoped>
/* 移动优先（参考 m16–m20，逻辑 px = m16 稿 /2），≥1280 切桌面（d22–d26）。 */
.manual-page {
  min-height: 100dvh;
  background: var(--color-page);
  padding: 20px 0 28px;
}

.manual-doc {
  width: calc(100% - 36px);
  max-width: 900px;
  margin: 0 auto;
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.manual-back-row {
  display: flex;
  justify-content: flex-end;
}

.manual-back {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 14px;
  font-weight: 500;
  color: var(--color-primary);
  text-decoration: none;
}

.manual-badge-row {
  display: flex;
  justify-content: center;
}

.manual-badge {
  background: var(--color-warn-bg);
  border: 1px solid var(--color-warn-border);
  border-radius: var(--radius-pill);
  padding: 3px 12px;
  font-size: 12px;
  line-height: 18px;
  font-weight: 500;
  color: var(--color-warn);
}

.manual-head {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 14px;
  text-align: center;
}

.manual-img {
  width: 150px;
  height: 150px;
  border-radius: 22px;
  flex: none;
  object-fit: cover;
  background: var(--color-card);
  box-shadow: var(--shadow-card);
}

.manual-head-text {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.manual-name {
  margin: 0;
  font-family: var(--font-sans);
  font-size: 26px;
  line-height: 36px;
  font-weight: 600;
  color: var(--color-wordmark);
}

.manual-short {
  margin: 0;
  font-size: 15px;
  line-height: 24px;
  color: var(--color-body);
}

.manual-sec {
  background: var(--color-card);
  border-radius: 20px;
  box-shadow: var(--shadow-card);
  padding: 18px;
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.manual-sec-title {
  margin: 0;
  font-size: 17px;
  line-height: 26px;
  font-weight: 600;
  color: var(--color-primary);
}

.manual-copy {
  margin: 0;
  font-size: 15px;
  line-height: 26px;
  color: var(--color-heading);
}

.manual-steps {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.manual-step {
  display: flex;
  gap: 10px;
  align-items: flex-start;
}

.manual-step-num {
  flex: none;
  width: 28px;
  height: 28px;
  border-radius: 50%;
  background: var(--color-primary);
  color: var(--color-card);
  font-size: 13px;
  font-weight: 600;
  display: flex;
  align-items: center;
  justify-content: center;
}

.manual-step .manual-copy {
  padding-top: 1px;
}

.manual-say {
  background: var(--color-mint-panel);
  border-radius: 14px;
  padding: 10px 14px;
}

.manual-actions {
  display: flex;
  flex-direction: column;
  gap: 10px;
  justify-content: center;
  margin-top: 4px;
}

.manual-btn-print,
.manual-btn-chat {
  height: 50px;
  padding: 0 34px;
  border-radius: var(--radius-pill);
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 10px;
  font-family: inherit;
  font-size: 16px;
  font-weight: 500;
  text-decoration: none;
  cursor: pointer;
}

.manual-btn-print {
  border: 2px solid var(--color-primary);
  background: var(--color-panel);
  color: var(--color-primary);
}

.manual-btn-chat {
  border: none;
  background: var(--color-primary);
  color: var(--color-card);
  box-shadow: var(--shadow-card);
}

.manual-btn-print:hover {
  background: var(--color-card);
}

.manual-btn-chat:hover {
  background: var(--color-primary-active);
}

.manual-back:focus-visible,
.manual-btn-print:focus-visible,
.manual-btn-chat:focus-visible {
  outline: 3px solid var(--color-primary);
  outline-offset: 3px;
}

.manual-source {
  padding: 6px 4px 0;
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.manual-source-title {
  margin: 0;
  font-size: 13px;
  line-height: 20px;
  font-weight: 600;
  color: var(--color-body);
}

.manual-source-copy {
  margin: 0;
  font-size: 13px;
  line-height: 21px;
  color: var(--color-body);
}

.manual-missing {
  width: calc(100% - 36px);
  max-width: 560px;
  margin: 48px auto;
  background: var(--color-card);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-card);
  box-shadow: var(--shadow-card);
  padding: 40px 28px;
  text-align: center;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 12px;
}

.manual-missing .manual-btn-chat {
  margin-top: 8px;
  min-width: 160px;
}

/* 桌面（参考 d22–d26）：900px 单栏文档，插图与文字同行。 */
@media (min-width: 1280px) {
  .manual-page {
    padding: 36px 0 56px;
  }

  .manual-doc {
    width: 900px;
    gap: 16px;
  }

  .manual-back {
    font-size: 16px;
  }

  .manual-badge {
    font-size: 14px;
    line-height: 20px;
  }

  .manual-head {
    flex-direction: row;
    align-items: center;
    gap: 28px;
    text-align: left;
  }

  .manual-img {
    width: 200px;
    height: 200px;
    border-radius: 26px;
  }

  .manual-name {
    font-size: 40px;
    line-height: 52px;
  }

  .manual-short {
    font-size: 19px;
    line-height: 30px;
  }

  .manual-sec {
    border-radius: 26px;
    padding: 26px 34px;
    gap: 10px;
  }

  .manual-sec-title {
    font-size: 21px;
    line-height: 30px;
  }

  .manual-copy {
    font-size: 18px;
    line-height: 31px;
  }

  .manual-steps {
    gap: 12px;
  }

  .manual-step {
    gap: 14px;
  }

  .manual-step-num {
    width: 32px;
    height: 32px;
    font-size: 16px;
  }

  .manual-step .manual-copy {
    padding-top: 0;
  }

  .manual-say {
    border-radius: 16px;
    padding: 12px 18px;
  }

  .manual-actions {
    flex-direction: row;
    gap: 18px;
    margin-top: 10px;
  }

  .manual-btn-print,
  .manual-btn-chat {
    height: 60px;
    font-size: 18px;
    line-height: 26px;
  }

  .manual-source {
    padding: 6px 8px 0;
  }

  .manual-source-title {
    font-size: 15px;
    line-height: 22px;
  }

  .manual-source-copy {
    font-size: 15px;
    line-height: 25px;
  }
}

/* 打印 / 另存 PDF（参考站 toolbox.css 同款思路）：去掉底色与阴影，
   隐藏胶囊、返回与按钮行，说明内容连续排版。 */
@media print {
  .manual-page {
    background: transparent;
    padding: 0;
  }

  .manual-back-row,
  .manual-badge-row,
  .manual-actions {
    display: none;
  }

  .manual-doc {
    width: auto;
    max-width: none;
    padding: 0;
  }

  .manual-sec {
    box-shadow: none;
    border: 1px solid var(--color-border);
    break-inside: avoid;
  }
}
</style>
