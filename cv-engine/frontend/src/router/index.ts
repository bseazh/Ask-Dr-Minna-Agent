import { createRouter, createWebHistory } from 'vue-router'
import { loadLaunchWorkspaceMode } from '../utils/launchModePreference'
import { getParentToken } from '../services/parentAuth'
import { translate } from '../i18n'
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
    // Parents open the root domain: they must always land on the parent home,
    // never on the CyberVerse landing page (Spec 12 / prototype P0 decision).
    // The CyberVerse marketing page stays reachable at /cyberverse.
    {
      path: '/',
      name: 'landing',
      redirect: { path: '/parent' },
    },
    {
      path: '/cyberverse',
      name: 'cyberverse-landing',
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
    // ---- Wave 2: parent home catalog & toolbox (owned by catalog domain) ----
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
    // ---- Wave 2: L2 web voice session (owned by sessions_ledger domain) ----
    {
      path: '/parent/voice',
      name: 'parent-voice-session',
      component: () => import('../pages/parent/VoiceSessionPage.vue'),
    },
    // ---- Wave 3: L3 call prep / queue / summary / plan (owned by sessions & plans domains) ----
    {
      path: '/parent/call-prep',
      name: 'parent-call-prep',
      component: () => import('../pages/parent/CallPrepPage.vue'),
    },
    {
      path: '/parent/queue',
      name: 'parent-call-queue',
      component: () => import('../pages/parent/QueuePage.vue'),
    },
    {
      path: '/parent/call-summary',
      name: 'parent-call-summary',
      component: () => import('../pages/parent/CallSummaryPage.vue'),
    },
    {
      path: '/parent/plan',
      name: 'parent-my-plan',
      component: () => import('../pages/parent/MyPlanPage.vue'),
    },
    // ---- Wave 3: emergency & billing (owned by safety_admin domain) ----
    {
      path: '/parent/emergency',
      name: 'parent-emergency',
      component: () => import('../pages/parent/EmergencyPage.vue'),
    },
    {
      path: '/parent/billing',
      name: 'parent-billing',
      component: () => import('../pages/parent/MyBillingPage.vue'),
    },
    // ---- Wave 10 M-E2: parent avatar call stage. Cream face-to-face
    // surface replacing the dark /session/:id page for the parent flow;
    // that route remains for the /minna/baidu vendor smoke only. ----
    {
      path: '/parent/avatar-call/:id',
      name: 'parent-avatar-call',
      component: () => import('../pages/parent/ParentAvatarCallPage.vue'),
    },
    // ---- Wave 3/6: admin operations console. Every workbench page renders
    // inside AdminLayout (full-width desktop shell, 220px sidebar, 6-section
    // nav). Auth is gated by AdminLayout's mounted check -> /admin/login;
    // the standalone login page deliberately sits outside the layout. ----
    {
      path: '/admin/login',
      name: 'admin-login',
      component: () => import('../pages/admin/AdminLoginPage.vue'),
    },
    {
      path: '/admin',
      component: () => import('../components/admin/AdminLayout.vue'),
      children: [
        { path: '', redirect: { name: 'admin-upload' } },
        {
          path: 'upload',
          name: 'admin-upload',
          component: () => import('../pages/admin/UploadCenterPage.vue'),
          meta: { workbenchKicker: 'admin.uploadCenter.kicker', workbenchTitle: 'admin.uploadCenter.title' },
        },
        {
          path: 'knowledge',
          name: 'admin-knowledge',
          component: () => import('../pages/admin/KnowledgeUploadPage.vue'),
          meta: { workbenchKicker: 'admin.knowledge.kicker', workbenchTitle: 'admin.knowledge.title' },
        },
        {
          path: 'videos',
          name: 'admin-videos',
          component: () => import('../pages/admin/VideosPage.vue'),
          meta: { workbenchKicker: 'admin.videos.kicker', workbenchTitle: 'admin.videos.title' },
        },
        {
          path: 'review',
          name: 'admin-review',
          component: () => import('../pages/admin/KnowledgeReviewPage.vue'),
          meta: { workbenchKicker: 'admin.review.kicker', workbenchTitle: 'admin.review.title' },
        },
        {
          path: 'users',
          name: 'admin-users',
          component: () => import('../pages/admin/UsersPage.vue'),
          meta: { workbenchKicker: 'admin.users.kicker', workbenchTitle: 'admin.users.title' },
        },
        {
          path: 'alerts',
          name: 'admin-alerts',
          component: () => import('../pages/admin/AlertsPage.vue'),
          meta: { workbenchKicker: 'admin.alerts.kicker', workbenchTitle: 'admin.alerts.title' },
        },
        {
          path: 'billing',
          name: 'admin-billing',
          component: () => import('../pages/admin/BillingPage.vue'),
          meta: { workbenchKicker: 'admin.billing.kicker', workbenchTitle: 'admin.billing.title' },
        },
        {
          path: 'schools',
          name: 'admin-schools',
          component: () => import('../pages/admin/SchoolsPage.vue'),
          meta: { workbenchKicker: 'admin.schools.kicker', workbenchTitle: 'admin.schools.title' },
        },
      ],
    },
  ],
})

installWave1Guards(router)

/**
 * Wave 2 parent catalog routes reuse the same rule as installWave1Guards:
 * no token on a parent route -> /login with a redirect hint. The API-level
 * funnel (401 -> /login, 403 CONSENT_REQUIRED -> /consent) stays in parentAuth.
 * Kept here because guards.ts is owned by the auth_consent domain.
 */
const PARENT_CATALOG_ROUTES = new Set([
  '/parent',
  '/parent/library',
  '/parent/audio',
  '/parent/toolbox',
  '/parent/voice',
  '/parent/call-prep',
  '/parent/queue',
  '/parent/call-summary',
  '/parent/plan',
  '/parent/emergency',
  '/parent/billing',
])

// Wave 11: the browser tab follows the route — the bare "frontend" build
// artifact never shows again. Admin pages reuse their workbenchTitle meta;
// parent pages map by path; everything else keeps the brand line.
const DEFAULT_TITLE = 'Ask Dr Minna · 育儿支持'

const ROUTE_TITLES: Record<string, string> = {
  '/login': 'parent.login.title',
  '/parent': 'parent.header.navHome',
  '/parent/chat': 'parent.textChat.title',
  '/parent/library': 'parent.library.title',
  '/parent/audio': 'parent.audio.title',
  '/parent/toolbox': 'parent.toolbox.title',
  '/parent/voice': 'parent.voice.title',
  '/parent/call-prep': 'parent.prep.title',
}

router.afterEach(to => {
  // Translate exactly once: workbenchTitle carries an i18n key, ROUTE_TITLES a
  // key too — re-translating the already-localized string just warns in intlify.
  const section =
    (typeof to.meta.workbenchTitle === 'string' ? translate(to.meta.workbenchTitle) : '')
    || (ROUTE_TITLES[to.path] ? translate(ROUTE_TITLES[to.path]) : '')
  document.title = section ? `${section} · ${DEFAULT_TITLE}` : DEFAULT_TITLE
})

router.beforeEach(to => {
  // Dynamic call route: guard by prefix since the session id is part of the path.
  const onParentRoute = PARENT_CATALOG_ROUTES.has(to.path) || to.path.startsWith('/parent/avatar-call/')
  if (!onParentRoute) return true
  if (getParentToken()) return true
  return {
    path: '/login',
    query: to.fullPath === '/login' ? {} : { redirect: to.fullPath },
  }
})

export default router
