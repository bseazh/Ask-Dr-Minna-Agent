import { createRouter, createWebHistory } from 'vue-router'
import { loadLaunchWorkspaceMode } from '../utils/launchModePreference'
import { loadSession } from '../pages/parent/session'
import LaunchConfigPage from '../pages/LaunchConfigPage.vue'
import OfflineVideoPage from '../pages/OfflineVideoPage.vue'

const router = createRouter({
  history: createWebHistory(),
  scrollBehavior(_to, _from, savedPosition) {
    if (savedPosition) {
      return savedPosition
    }

    return { left: 0, top: 0 }
  },
  routes: [
    // 厂商测试页：保留百度（定版数字人）与 anam（音频驱动 MVP）。其余厂商
    // （讯飞/Vidu/DUIX/腾讯/火山/阿里）已按 2026-11-18 决策移出定版，
    // 页面归档于仓库 archive/frontend-test-pages/。
    { path: '/minna/baidu', component: () => import('../embed/baidu/BaiduTestPage.vue') },
    { path: '/minna/anam', component: () => import('../embed/anam/AnamTestPage.vue') },
    { path: '/minna', component: () => import('../pages/MinnaTestPage.vue') },
    {
      path: '/',
      name: 'landing',
      component: () => import('../pages/LandingPage.vue'),
    },
    // Ask Dr Minna 家长端（Spec 02/04, Track C）。/ 保留给 cv-engine landing。
    {
      path: '/login',
      name: 'parent-login',
      component: () => import('../pages/parent/LoginPage.vue'),
    },
    {
      path: '/consent',
      name: 'parent-consent',
      component: () => import('../pages/parent/ConsentPage.vue'),
    },
    {
      path: '/parent',
      name: 'parent-home',
      component: () => import('../pages/parent/HomePage.vue'),
    },
    {
      path: '/parent/library',
      name: 'parent-library',
      component: () => import('../pages/parent/LibraryPage.vue'),
    },
    {
      path: '/parent/audio',
      name: 'parent-audio',
      component: () => import('../pages/parent/AudioPage.vue'),
    },
    {
      path: '/parent/toolbox',
      name: 'parent-toolbox',
      component: () => import('../pages/parent/ToolboxPage.vue'),
    },
    {
      path: '/kanshan',
      name: 'kanshan-landing',
      component: () => import('../pages/KanshanLandingPage.vue'),
    },
    {
      path: '/characters',
      name: 'characters',
      component: () => import('../pages/CharacterListPage.vue'),
    },
    {
      path: '/characters/new',
      name: 'character-create',
      component: () => import('../pages/CharacterEditPage.vue'),
    },
    {
      path: '/characters/:id/edit',
      name: 'character-edit',
      component: () => import('../pages/CharacterEditPage.vue'),
    },
    {
      path: '/launch/:id',
      name: 'launch',
      redirect: to => ({
        name: loadLaunchWorkspaceMode() === 'live' ? 'launch-live' : 'launch-offline',
        params: { id: to.params.id },
      }),
    },
    {
      path: '/launch/:id/offline',
      name: 'launch-offline',
      component: OfflineVideoPage,
    },
    {
      path: '/launch/:id/live',
      name: 'launch-live',
      component: LaunchConfigPage,
    },
    {
      path: '/characters/:id/offline-videos',
      redirect: to => ({ name: 'launch-offline', params: { id: to.params.id } }),
    },
    {
      path: '/session/:id',
      name: 'session',
      component: () => import('../pages/SessionPage.vue'),
    },
    {
      path: '/settings',
      name: 'settings',
      component: () => import('../pages/SettingsPage.vue'),
    },
  ],
})

// 家长端守卫：受保护页面未登录跳 /login；登录后仍需同意免责声明的跳 /consent。
const PARENT_PROTECTED = new Set(['parent-home', 'parent-library', 'parent-audio', 'parent-toolbox'])
router.beforeEach(to => {
  if (!PARENT_PROTECTED.has(to.name as string)) return true
  const session = loadSession()
  if (!session) return { name: 'parent-login' }
  if (session.needsConsent && to.name !== 'parent-consent') return { name: 'parent-consent' }
  return true
})

export default router
