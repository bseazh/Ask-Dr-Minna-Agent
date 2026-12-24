<script setup lang="ts">
// B13（UI 对齐收尾）：router catch-all（/:pathMatch(.*)*）的 404 兜底页。
// 参考站没有 404 屏，视觉沿用参考语言（A2/B1 占位页同款）：奶油底 + 居中
// 白卡片 + 衬线标题 + 描边「返回首页」→ /parent；颜色/字体全部走 tokens。
// 页脚由 App.vue 挂（/parent 前缀命中非沉浸规则）。本页不需要登录——
// 不进 router/index.ts 的 PARENT_CATALOG_ROUTES 守卫表。
import { useI18n } from 'vue-i18n'
import ParentHeader from '../../components/parent/ParentHeader.vue'

const { t } = useI18n()
</script>

<template>
  <main class="notfound-page">
    <ParentHeader />
    <section class="notfound-card">
      <p class="notfound-code">404</p>
      <h1 class="notfound-title">{{ t('parent.notFound.title') }}</h1>
      <p class="notfound-copy">{{ t('parent.notFound.copy') }}</p>
      <RouterLink class="notfound-home" to="/parent">{{ t('parent.notFound.backHome') }}</RouterLink>
    </section>
  </main>
</template>

<style scoped>
.notfound-page {
  min-height: 100dvh;
  background: var(--color-page);
}

.notfound-card {
  max-width: 560px;
  margin: 64px auto 96px;
  background: var(--color-card);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-card);
  box-shadow: var(--shadow-card);
  padding: 48px 36px;
  text-align: center;
}

.notfound-code {
  margin: 0 0 6px;
  font-family: var(--font-mono);
  font-size: 14px;
  color: var(--color-body);
}

.notfound-title {
  margin: 0 0 10px;
  font-family: var(--font-serif);
  font-size: var(--text-title);
  color: var(--color-wordmark);
}

.notfound-copy {
  margin: 0 0 22px;
  font-size: var(--text-body);
  color: var(--color-body);
}

.notfound-home {
  display: inline-block;
  border: 1.5px solid var(--color-primary);
  border-radius: var(--radius-pill);
  padding: 10px 26px;
  font-size: 14px;
  color: var(--color-primary);
  text-decoration: none;
}

.notfound-home:hover {
  background: var(--color-primary);
  color: var(--color-card);
}

/* 键盘焦点提示（参考站同款）。 */
.notfound-home:focus-visible {
  outline: 3px solid var(--color-primary);
  outline-offset: 3px;
}

@media (min-width: 1280px) {
  .notfound-card {
    max-width: 640px;
    margin-top: 96px;
    padding: 64px 48px;
  }
}
</style>
