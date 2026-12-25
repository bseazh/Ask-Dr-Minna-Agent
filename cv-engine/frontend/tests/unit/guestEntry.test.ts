// tests/unit/guestEntry.test.ts
// 访客入口（2026-12-25，客户演示）：点一个链接、不填手机号/邮箱/密码，以独立的
// 访客家长身份进入数字人通话准备页。本文件钉三件事：
//   1. `enterAsGuest` 的调用形状（POST /auth/guest、不带旧令牌、失败不触发
//      401 → /login 漏斗——访客页要自己内联说明 404/429）；
//   2. 纯决策：什么时候复用已有访客会话、什么时候新建（decideGuestSession），
//      以及未签知情同意先走确认书（guestNextStep）；
//   3. 路由是公开的（不进登录守卫表），目标页固定是数字人通话准备页。
// 仓库没有 @vue/test-utils（见 headerNav.test.ts），页面行为用「读源码 + 词典」钉。
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import {
  PARENT_TOKEN_KEY,
  clearParentToken,
  enterAsGuest,
  probeParentSession,
  registerParentRedirect,
  setParentToken,
  type ParentApiError,
} from '../../src/services/parentAuth'
import { GUEST_TARGET, decideGuestSession, guestNextStep } from '../../src/utils/guestEntry'
import { baseMessages } from '../../src/i18n/messages'

const frontendRoot = resolve(import.meta.dirname, '../..')
const pageSrc = readFileSync(`${frontendRoot}/src/pages/parent/GuestPage.vue`, 'utf8')
const routerSrc = readFileSync(`${frontendRoot}/src/router/index.ts`, 'utf8')
const guardsSrc = readFileSync(`${frontendRoot}/src/router/guards.ts`, 'utf8')
const headerSrc = readFileSync(`${frontendRoot}/src/components/parent/ParentHeader.vue`, 'utf8')
const drawerSrc = readFileSync(`${frontendRoot}/src/components/parent/MobileDrawer.vue`, 'utf8')

const fetchMock = vi.fn()
vi.stubGlobal('fetch', fetchMock)

function jsonResponse(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

beforeEach(() => {
  fetchMock.mockReset()
  window.localStorage.clear()
  registerParentRedirect(null)
})
afterEach(() => {
  registerParentRedirect(null)
})

describe('enterAsGuest: POST /auth/guest', () => {
  it('posts without a bearer and returns the login-shaped payload', async () => {
    setParentToken('stale-token-from-another-account')
    fetchMock.mockResolvedValue(
      jsonResponse(200, {
        access_token: 'guest-jwt',
        user_id: 'usr_guest_1',
        role: 'parent',
        school_id: 'sz_pilot',
        needs_consent: true,
        balance_seconds: 1200,
        guest: true,
      }),
    )
    const res = await enterAsGuest()
    expect(res.access_token).toBe('guest-jwt')
    expect(res.guest).toBe(true)
    expect(res.needs_consent).toBe(true)
    expect(res.balance_seconds).toBe(1200)
    expect(fetchMock).toHaveBeenCalledTimes(1)
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit]
    expect(url).toBe('/business-api/api/v1/auth/guest')
    expect(init.method).toBe('POST')
    // 访客入口不携带浏览器里残留的旧令牌：身份只由服务端新建。
    expect((init.headers as Record<string, string>).Authorization).toBeUndefined()
  })

  it('a disabled switch (404) throws inline and never trips the login funnel', async () => {
    const seen: string[] = []
    registerParentRedirect(p => seen.push(p))
    fetchMock.mockResolvedValue(
      jsonResponse(404, { detail: { code: 'GUEST_ENTRY_DISABLED' } }),
    )
    const err = (await enterAsGuest().catch(e => e)) as ParentApiError
    expect(err.status).toBe(404)
    expect(err.code).toBe('GUEST_ENTRY_DISABLED')
    expect(seen).toEqual([])
  })

  it('a reached daily cap (429) surfaces its own code', async () => {
    fetchMock.mockResolvedValue(
      jsonResponse(429, { detail: { code: 'GUEST_DAILY_LIMIT_REACHED' } }),
    )
    const err = (await enterAsGuest().catch(e => e)) as ParentApiError
    expect(err.status).toBe(429)
    expect(err.code).toBe('GUEST_DAILY_LIMIT_REACHED')
  })
})

describe('probeParentSession: a stale token must not send the guest to the phone-number login', () => {
  it('no token -> null without any request', async () => {
    clearParentToken()
    expect(await probeParentSession()).toBeNull()
    expect(fetchMock).not.toHaveBeenCalled()
  })

  it('a live guest session comes back as-is', async () => {
    setParentToken('guest-jwt')
    fetchMock.mockResolvedValue(jsonResponse(200, { guest: true, balance_seconds: 600 }))
    expect(await probeParentSession()).toEqual({ guest: true, balance_seconds: 600 })
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit]
    expect(url).toBe('/business-api/api/v1/auth/me')
    expect((init.headers as Record<string, string>).Authorization).toBe('Bearer guest-jwt')
  })

  it('an expired token (401) is cleared quietly — no /login funnel redirect', async () => {
    // 昨天的访客令牌 12 小时后过期：客户今天再点链接，不能被送去要手机号的登录页。
    setParentToken('expired-guest-jwt')
    const seen: string[] = []
    registerParentRedirect(p => seen.push(p))
    fetchMock.mockResolvedValue(jsonResponse(401, { detail: { code: 'INVALID_TOKEN' } }))
    expect(await probeParentSession()).toBeNull()
    expect(window.localStorage.getItem(PARENT_TOKEN_KEY)).toBeNull()
    expect(seen).toEqual([])
  })
})

describe('decideGuestSession: reuse the guest session only while it can still demo', () => {
  it('creates a guest when there is no session', () => {
    expect(decideGuestSession(null)).toBe('create')
  })

  it('creates a guest when the signed-in account is not a guest', () => {
    // 真实家长/员工账号点访客链接：换成访客体验，而不是沿用那个账号。
    expect(decideGuestSession({ guest: false, balance_seconds: 900 })).toBe('create')
  })

  it('creates a fresh guest once the old one used up its minutes', () => {
    expect(decideGuestSession({ guest: true, balance_seconds: 0 })).toBe('create')
  })

  it('reuses a guest that still has face-to-face minutes', () => {
    expect(decideGuestSession({ guest: true, balance_seconds: 600 })).toBe('reuse')
  })
})

describe('guestNextStep: the digital-human page, behind the consent funnel', () => {
  it('always aims at the avatar call prep page', () => {
    expect(GUEST_TARGET).toBe('/parent/call-prep')
  })

  it('an unconsented guest reads the disclaimer first (redirect carried along)', () => {
    expect(guestNextStep(false)).toBe('disclaimer')
  })

  it('a consented guest lands on the call prep page directly', () => {
    expect(guestNextStep(true)).toBe('call-prep')
  })
})

describe('guest entry wiring (source pins)', () => {
  it('/guest is a public route — absent from both login-guard tables', () => {
    expect(routerSrc).toContain("path: '/guest'")
    expect(routerSrc).toContain("name: 'guest-entry'")
    // 守卫表本体（Set 字面量）里没有 /guest：只看表，不被文件里的注释提到守卫表干扰。
    const setStart = routerSrc.indexOf('PARENT_CATALOG_ROUTES = new Set(')
    const catalogSet = routerSrc.slice(setStart, routerSrc.indexOf('])', setStart))
    expect(catalogSet).not.toContain("'/guest'")
    expect(guardsSrc).not.toContain("'/guest'")
  })

  it('the page stores the guest token, reuses a live guest session and goes through the funnel', () => {
    expect(pageSrc).toContain('enterAsGuest')
    expect(pageSrc).toContain('setParentToken')
    expect(pageSrc).toContain('decideGuestSession')
    expect(pageSrc).toContain('guestNextStep')
    expect(pageSrc).toContain('probeParentSession')
    expect(pageSrc).toContain('getLatestConsent')
    expect(pageSrc).toContain('GUEST_TARGET')
    // 知情确认书 → 同意：redirect 透传到数字人通话准备页（与登录漏斗同一条链）。
    expect(pageSrc).toContain("path: '/disclaimer'")
  })

  it('the header labels a guest account and hides password change (a guest has no password)', () => {
    expect(headerSrc).toContain('parent.header.guestLabel')
    expect(headerSrc).toContain(':guest="isGuest"')
    expect(drawerSrc).toContain('guest?: boolean')
    // 密码项只对非访客渲染。
    expect(headerSrc).toMatch(/v-if="!isGuest"[\s\S]{0,200}parent\.header\.changePassword/)
    expect(drawerSrc).toMatch(/v-if="!guest"[\s\S]{0,200}parent\.header\.changePassword/)
  })

  it('every guest copy key exists in all three locales', () => {
    type MsgNode = Record<string, unknown>
    const keys = [
      'parent.guest.title',
      'parent.guest.preparing',
      'parent.guest.preparingSub',
      'parent.guest.errDisabled',
      'parent.guest.errLimit',
      'parent.guest.errDefault',
      'parent.guest.signIn',
      'parent.header.guestLabel',
    ]
    for (const locale of ['zh-CN', 'en-US', 'zh-TW'] as const) {
      for (const key of keys) {
        let node: unknown = (baseMessages as Record<string, MsgNode>)[locale]
        for (const part of key.split('.')) node = (node as MsgNode | undefined)?.[part]
        expect(node, `${locale} missing ${key}`).toBeTypeOf('string')
      }
    }
    // 未令牌化的访客不能被送回 /login 再要求手机号——未开放时给的是「返回首页」以外的明确去向。
    const zh = (baseMessages as Record<string, MsgNode>)['zh-CN'] as MsgNode
    const guest = (zh.parent as MsgNode).guest as MsgNode
    expect(guest.errDisabled).not.toContain('手机号')
  })
})
