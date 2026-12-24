<script setup lang="ts">
// A2 占位页：「认识 Dr Minna」（/parent/about）。参考站有此页（d07/m04），
// C2 任务按参考稿实现真正页面；在此之前导航链接不能 404，先给一张居中卡片。
// 视觉沿用参考语言：奶油底 + 白卡片 + 衬线标题。
import { useI18n } from 'vue-i18n'
import ParentHeader from '../../components/parent/ParentHeader.vue'

const { t } = useI18n()
</script>

<template>
  <main class="placeholder-page">
    <ParentHeader />
    <section class="placeholder-card">
      <h1 class="placeholder-title">{{ t('parent.header.navAbout') }}</h1>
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
