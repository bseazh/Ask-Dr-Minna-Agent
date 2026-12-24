<script setup lang="ts">
// A2 全站页脚挂载点（UI 对齐 07_WEBSITE）：家长端滚动页（含占位页）底部统一
// 出现 SiteFooter（d05 桌面 / m02 移动双版式，variant 按视口切换）。
// 例外：沉浸页（文字聊天 / 语音 / 头像通话）有自己的满屏布局与底部输入区，
// 登录/知情同意页（B2/B3 已按参考站改版，参考稿无站点页脚）、管理后台
// （不是家长面）——都不挂页脚；/disclaimer（C1 真页）照 d20 挂页脚。
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { useRoute } from 'vue-router'
import SiteFooter from './components/parent/SiteFooter.vue'

const route = useRoute()

// 移动版式阈值与 Header 汉堡断点同源（<1280px，fix round 1：桌面六项导航
// 连同 R3 右侧元素至少需要 ~1250px，窄于 1280 一律走汉堡 + 居中页脚）。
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

// 沉浸页（满屏舞台 + 底部输入/控制）不挂页脚，避免顶掉输入区。
// B5：通话流程尾页 call-summary 也不挂（参考稿 d10/m07 无页脚/无站点导航）。
const IMMERSIVE = /^\/parent\/(chat|voice|avatar-call\/|call-summary)/

const footerVariant = computed<'desktop' | 'mobile' | null>(() => {
  const path = route.path
  if (IMMERSIVE.test(path)) return null
  if (path.startsWith('/parent') || path === '/disclaimer') {
    return isMobileViewport.value ? 'mobile' : 'desktop'
  }
  return null
})
</script>

<template>
  <router-view />
  <SiteFooter v-if="footerVariant" :variant="footerVariant" />
</template>
