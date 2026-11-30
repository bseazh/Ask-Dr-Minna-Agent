import { createRouter, createWebHistory } from 'vue-router'
import { loadLaunchWorkspaceMode } from '../utils/launchModePreference'
import { installWave1Guards } from './guards'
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
    // ---- Wave 1: parent entry (owned by auth_consent domain) ----
    {
      path: '/login',
      name: 'login',
      component: () => import('../pages/parent/LoginPage.vue'),
    },
    {
      path: '/consent',
      name: 'consent',
      component: () => import('../pages/parent/ConsentPage.vue'),
    },
    {
      path: '/parent/chat',
      name: 'parent-text-chat',
      component: () => import('../pages/parent/TextChatPage.vue'),
    },
    // ---- Wave 1: knowledge admin (owned by knowledge domain) ----
    {
      path: '/admin/knowledge',
      name: 'admin-knowledge',
      component: () => import('../pages/admin/KnowledgeUploadPage.vue'),
    },
    {
      path: '/admin/review',
      name: 'admin-review',
      component: () => import('../pages/admin/KnowledgeReviewPage.vue'),
    },
  ],
})

installWave1Guards(router)

export default router
