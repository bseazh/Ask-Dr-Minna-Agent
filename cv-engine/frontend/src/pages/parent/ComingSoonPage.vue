<script setup lang="ts">
// UI 对齐 A2/B1 占位页（共用一张卡）：客户参考站有、我们还没建成的页面
// 在对应任务（C3 孩子发展检查清单 / C4 视觉时间表等使用说明）落地前，
// 先用居中「建设中」卡顶住，保证 home 工具箱三卡与后续导航不 404。
// 页面标题由路由 props.titleKey 给出（i18n key），视觉沿用参考语言：
// 奶油底 + 白卡片 + 衬线标题。页脚由 App.vue 挂（非沉浸页）。
import { useI18n } from 'vue-i18n'
import ParentHeader from '../../components/parent/ParentHeader.vue'

defineProps<{
  /** 路由静态 props：标题的 i18n key（router/index.ts 注入）。 */
  titleKey: string
}>()

const { t } = useI18n()
</script>

<template>
  <main class="placeholder-page">
    <ParentHeader />
    <section class="placeholder-card">
      <h1 class="placeholder-title">{{ t(titleKey) }}</h1>
      <p class="placeholder-copy">{{ t('parent.placeholder.title') }}</p>
    </section>
  </main>
</template>

<style scoped>
.placeholder-page {
  min-height: 100dvh;
}

.placeholder-card {
  max-width: 560px;
  margin: 64px auto;
  background: var(--color-card);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-card);
  box-shadow: var(--shadow-card);
  padding: 48px 36px;
  text-align: center;
}

.placeholder-title {
  margin: 0 0 10px;
  font-family: var(--font-serif);
  font-size: var(--text-title);
  color: var(--color-wordmark);
}

.placeholder-copy {
  margin: 0;
  font-size: var(--text-body);
  color: var(--color-body);
}
</style>
