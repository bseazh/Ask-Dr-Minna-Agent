import { watch } from 'vue'
import { createRouter, createWebHistory } from 'vue-router'
import { getParentToken } from '../services/parentAuth'
import { i18n, translate } from '../i18n'
import { installWave1Guards } from './guards'

const router = createRouter({
  history: createWebHistory(),
  scrollBehavior(_to, _from, savedPosition) {
    if (savedPosition) {
      return savedPosition
    }

    return { left: 0, top: 0 }
  },
  routes: [
    // Public landing page at `/` (signed-in parents redirect to `/parent` in beforeEach).
    // `/welcome` always renders the public landing page even when signed in.
    {
      path: '/',
      name: 'landing',
      component: () => import('../pages/public/LandingPage.vue'),
    },
    {
      path: '/welcome',
      name: 'welcome',
      component: () => import('../pages/public/LandingPage.vue'),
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
    // ---- 访客入口（2026-12-25，客户演示）：公开路由，不进任何登录守卫表。页面自己
    // 调 POST /auth/guest 换一个独立的访客家长账号，再沿 确认书 → 同意 → 数字人
    // 通话准备页 走（访客只免账号信息，不绕过同意门）。开关未开时页面内联说明。 ----
    {
      path: '/guest',
      name: 'guest-entry',
      component: () => import('../pages/parent/GuestPage.vue'),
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
    // ---- UI 对齐 A2/C2：导航新目的地「认识 Dr Minna」真页（参考 d07/m04），
    // 保证 Header/Footer/抽屉的链接不 404。 ----
    {
      path: '/parent/about',
      name: 'parent-about',
      component: () => import('../pages/parent/AboutPage.vue'),
    },
    // ---- UI 对齐 C1：家长知情与确认书真页（参考 d20/m14），取代 A2 占位卡。
    // 登录 → 本页逐条知情 → /consent → 首页（D4 拍板）；受保护路由（见
    // guards.ts 的 PARENT_PROTECTED_ROUTES），未登录直访被送去
    // /login?redirect=/disclaimer。 ----
    {
      path: '/disclaimer',
      name: 'parent-disclaimer',
      component: () => import('../pages/parent/DisclaimerPage.vue'),
    },
    // ---- UI 对齐 B1：home 实用工具箱两张 teaser 卡的目的地（B11 建成真页，
    // 此前的「建设中」占位注册随 ComingSoonPage 下线一并移除）。 ----
    {
      path: '/parent/library',
      name: 'parent-library',
      component: () => import('../pages/parent/LibraryPage.vue'),
    },
    // ---- WP3b: parent article reader (list + one article, same page). ----
    {
      path: '/parent/articles',
      name: 'parent-articles',
      component: () => import('../pages/parent/ArticlePage.vue'),
    },
    {
      path: '/parent/articles/:id',
      name: 'parent-article-detail',
      component: () => import('../pages/parent/ArticlePage.vue'),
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
    // ---- C4 manuals: 五份工具使用说明（参考 07_WEBSITE d22–d26 / m16–m20），
    // 共用 ManualPage 模板，按 id 渲染（src/constants/manuals.ts）。工具箱 hub
    // （Task B7）链接的是具体路径 /parent/manual-zones 等 5 个，与守卫表、
    // ROUTE_TITLES 的条目一一对应；未知 id 由页面兜底卡处理。 ----
    {
      path: '/parent/manual-:id',
      name: 'parent-manual',
      component: () => import('../pages/parent/ManualPage.vue'),
    },
    // ---- C3 checklist：孩子发展检查清单真页（参考 d15/m11）。B1 曾用
    // ComingSoonPage 占位注册同一路径，合并时已删除占位块，仅保留真页。 ----
    {
      path: '/parent/checklist',
      name: 'parent-checklist',
      component: () => import('../pages/parent/ChecklistPage.vue'),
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
    // ---- WP6.1: account & data (memory switch + delete/export requests). ----
    {
      path: '/parent/account-data',
      name: 'parent-account-data',
      component: () => import('../pages/parent/AccountDataPage.vue'),
    },
    // ---- Wave 10 M-E2: parent avatar call stage (cream face-to-face surface). ----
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
          path: 'articles',
          name: 'admin-articles',
          component: () => import('../pages/admin/ArticleEditorPage.vue'),
          meta: { workbenchKicker: 'admin.articles.kicker', workbenchTitle: 'admin.articles.title' },
        },
        {
          path: 'users',
          name: 'admin-users',
          component: () => import('../pages/admin/UsersPage.vue'),
          meta: { workbenchKicker: 'admin.users.kicker', workbenchTitle: 'admin.users.title' },
        },
        // ---- F14 / C-3 (Task 11): ops data-requests worklist with the
        // execute-delete second confirmation. ----
        {
          path: 'requests',
          name: 'admin-requests',
          component: () => import('../pages/admin/DataRequestsPage.vue'),
          meta: { workbenchKicker: 'admin.requests.kicker', workbenchTitle: 'admin.requests.title' },
        },
        {
          path: 'invites',
          name: 'admin-invites',
          component: () => import('../pages/admin/InvitesPage.vue'),
          meta: { workbenchKicker: 'admin.invites.kicker', workbenchTitle: 'admin.invites.title' },
        },
        {
          path: 'alerts',
          name: 'admin-alerts',
          component: () => import('../pages/admin/AlertsPage.vue'),
          meta: { workbenchKicker: 'admin.alerts.kicker', workbenchTitle: 'admin.alerts.title' },
        },
        // ---- WP6.2b (P6): per-school pilot window / member cap / pause. ----
        {
          path: 'pilot',
          name: 'admin-pilot',
          component: () => import('../pages/admin/PilotConfigPage.vue'),
          meta: { workbenchKicker: 'admin.pilot.kicker', workbenchTitle: 'admin.pilot.title' },
        },
        // ---- WP6.2c (P10/Q-12): per-school evaluation aggregates + export. ----
        {
          path: 'eval-data',
          name: 'admin-eval-data',
          component: () => import('../pages/admin/EvalDataPage.vue'),
          meta: { workbenchKicker: 'admin.evalData.kicker', workbenchTitle: 'admin.evalData.title' },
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
    // ---- B13 (2026-12-24): 未知路径兜底。参考语言的居中小卡 + 「返回首页」，
    // 让拼错的链接不再是白屏/控制台报错。404 页本身不进守卫表（不需要登录）。
    // 放在路由表最末（fix round 1）：vue-router 按分数匹配、位置不影响结果，
    // 但 catch-all 垫底是惯例，读表人不会误以为它会截胡上面的路由。 ----
    {
      path: '/:pathMatch(.*)*',
      name: 'not-found',
      component: () => import('../pages/parent/NotFoundPage.vue'),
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
  '/parent/about',
  // C1：确认书真页也走同一条「无 token → /login 带 redirect」规则。
  '/disclaimer',
  '/parent/library',
  '/parent/articles',
  '/parent/audio',
  '/parent/toolbox',
  // C3 checklist：与 B1 的同名行重复时只留一条（见上方路由块的合并提示）。
  '/parent/checklist',
  '/parent/voice',
  '/parent/call-prep',
  '/parent/queue',
  '/parent/call-summary',
  '/parent/plan',
  '/parent/emergency',
  '/parent/billing',
  '/parent/account-data',
  // C4 manuals: 五份使用说明的具体路径（路由为 /parent/manual-:id 参数形式）。
  '/parent/manual-zones',
  '/parent/manual-pride',
  '/parent/manual-planb',
  '/parent/manual-thermometer',
  // B13 (2026-12-24)：补回合并时掉行的第五份手册（视觉时间表）。它是 home
  // d04 teaser 的目的地（ROUTE_TITLES 早已有标题行），缺这行会让未登录直访
  // 直接渲染页面而不是去 /login——e2e/16-manual 已钉死这条守卫行为。
  '/parent/manual-schedule',
])

// Wave 11: the browser tab follows the route — the bare "frontend" build
// artifact never shows again. Admin pages reuse their workbenchTitle meta;
// parent pages map by path; everything else keeps the localized brand line.
function defaultBrandTitle(): string {
  return translate('parent.header.siteTitle')
}

const ROUTE_TITLES: Record<string, string> = {
  '/login': 'parent.login.title',
  '/guest': 'parent.guest.title',
  '/parent': 'parent.header.navHome',
  '/parent/about': 'parent.header.navAbout',
  // C1：占位期借用 parent.login.disclaimerTitle；真页有自己的段（同值语义，
  // 但标签题按文档名走 parent.disclaimer.docTitle）。
  '/disclaimer': 'parent.disclaimer.docTitle',
  '/parent/chat': 'parent.textChat.title',
  '/parent/library': 'parent.library.title',
  '/parent/articles': 'parent.articles.title',
  '/parent/audio': 'parent.audio.title',
  '/parent/toolbox': 'parent.toolbox.title',
  // C3 checklist：标题用本页自己的 i18n 段（B1 占位版用的是 parent.home.toolChecklist
  // —— 合并时两条 '/parent/checklist' 键只留一条，两把 key 都存在，取哪条都能出标题）。
  '/parent/checklist': 'parent.checklist.title',
  '/parent/voice': 'parent.voice.title',
  '/parent/call-prep': 'parent.prep.title',
  '/parent/account-data': 'parent.accountData.title',
  // C4 manuals: 五份使用说明共用一个文档标题（手册名在正文 h1 里）。
  '/parent/manual-zones': 'parent.manuals.docTitle',
  '/parent/manual-pride': 'parent.manuals.docTitle',
  '/parent/manual-planb': 'parent.manuals.docTitle',
  '/parent/manual-thermometer': 'parent.manuals.docTitle',
  '/parent/manual-schedule': 'parent.manuals.docTitle',
}

function syncDocumentTitle(to: { path: string; meta: Record<string, unknown> }): void {
  // Translate exactly once: workbenchTitle carries an i18n key, ROUTE_TITLES a
  // key too — re-translating the already-localized string just warns in intlify.
  const section =
    (typeof to.meta.workbenchTitle === 'string' ? translate(to.meta.workbenchTitle) : '')
    || (ROUTE_TITLES[to.path] ? translate(ROUTE_TITLES[to.path]) : '')
  const brand = defaultBrandTitle()
  document.title = section ? `${section} · ${brand}` : brand
}

router.afterEach(to => {
  syncDocumentTitle(to)
})

watch(
  () => i18n.global.locale.value,
  () => {
    if (typeof document !== 'undefined') {
      syncDocumentTitle(router.currentRoute.value)
    }
  },
)

router.beforeEach(to => {
  if (to.path === '/' && getParentToken()) {
    return { path: '/parent' }
  }
  // Dynamic call route: guard by prefix since the session id is part of the path.
  const onParentRoute =
    PARENT_CATALOG_ROUTES.has(to.path)
    || to.path.startsWith('/parent/avatar-call/')
    || to.path.startsWith('/parent/articles/')
  if (!onParentRoute) return true
  if (getParentToken()) return true
  return {
    path: '/login',
    query: to.fullPath === '/login' ? {} : { redirect: to.fullPath },
  }
})

export default router
