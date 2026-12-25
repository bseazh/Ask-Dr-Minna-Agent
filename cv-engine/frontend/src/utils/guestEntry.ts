/**
 * 访客入口的纯决策（2026-12-25，客户演示；页面见 pages/parent/GuestPage.vue）。
 *
 * 访客 = 每次进入一个独立的家长账号（无手机号/邮箱/密码），所以这里只回答两个问题：
 *   - 浏览器里已有的会话能不能接着用？只有「仍是访客、且面对面分钟还没用完」才复用
 *     （分钟用完的旧访客一律换新——客户第二次打开链接永远是完整体验；真实家长/员工
 *     账号点访客链接则换成访客，不沿用那个账号）；
 *   - 进去以后先去哪？目标固定是数字人通话准备页；没签知情同意的先走确认书 →
 *     同意（redirect 透传，与登录漏斗同一条链——访客只免账号信息，不绕过同意门）。
 */

export const GUEST_TARGET = '/parent/call-prep'

export type GuestSessionDecision = 'reuse' | 'create'

/** `GET /auth/me` 里与复用判定有关的三个字段（接口未上线/读取失败时为 null）。 */
export interface GuestSessionProbe {
  guest?: boolean
  balance_seconds?: number
}

export function decideGuestSession(me: GuestSessionProbe | null): GuestSessionDecision {
  if (!me || me.guest !== true) return 'create'
  const seconds = typeof me.balance_seconds === 'number' ? me.balance_seconds : 0
  return seconds > 0 ? 'reuse' : 'create'
}

export type GuestNextStep = 'disclaimer' | 'call-prep'

export function guestNextStep(consented: boolean): GuestNextStep {
  return consented ? 'call-prep' : 'disclaimer'
}
