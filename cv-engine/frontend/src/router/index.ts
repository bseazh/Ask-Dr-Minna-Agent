import { createRouter, createWebHistory } from 'vue-router'
import { loadLaunchWorkspaceMode } from '../utils/launchModePreference'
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
    { path: '/minna/xunfei', component: () => import('../embed/xunfei/XunfeiTestPage.vue') },
    { path: '/minna/vidu', component: () => import('../embed/vidu/ViduS2TestPage.vue') },
    { path: '/minna/baidu', component: () => import('../embed/baidu/BaiduTestPage.vue') },
    { path: '/minna/duix', component: () => import('../embed/duix/DuixTestPage.vue') },
    { path: '/minna/tencent', component: () => import('../pages/TencentAvatarTestPage.vue') },
    { path: '/minna/volcengine', component: () => import('../pages/VolcengineAvatarTestPage.vue') },
    { path: '/minna/aliyun', component: () => import('../pages/AliyunAvatarTestPage.vue') },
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
  ],
})

export default router
