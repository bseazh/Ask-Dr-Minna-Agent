import type { Router } from 'vue-router'
import { getParentToken, registerParentRedirect } from '../services/parentAuth'

/**
 * Parent routes that need a token (Spec 02 global guard).
 * The backend enforces consent with 403 CONSENT_REQUIRED on every business
 * endpoint; this guard only keeps unauthenticated users out of the funnel.
 * C1 (2026-12-24): /disclaimer joins the protected group — the informed-
 * consent document sits INSIDE the login funnel (登录 → disclaimer → consent),
 * and its readonly mode needs the bearer to answer /consent/latest.
 */
const PARENT_PROTECTED_ROUTES = new Set(['/parent/chat', '/parent/voice', '/consent', '/disclaimer'])

/**
 * Wave 1 navigation guards (parent login/consent funnel).
 * - No token on a parent route -> /login (with a redirect hint).
 * - API failures are funnelled by parentAuth: 401 -> /login,
 *   403 CONSENT_REQUIRED -> /consent.
 */
export function installWave1Guards(router: Router): void {
  registerParentRedirect(path => {
    void router.push(path)
  })

  router.beforeEach(to => {
    if (!PARENT_PROTECTED_ROUTES.has(to.path)) return true
    if (getParentToken()) return true
    return {
      path: '/login',
      query: to.fullPath === '/login' ? {} : { redirect: to.fullPath },
    }
  })
}
