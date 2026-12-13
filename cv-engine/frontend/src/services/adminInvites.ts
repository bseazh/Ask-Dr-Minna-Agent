/**
 * Admin invite-code management API client (WP2 step 8, ops only).
 *
 * Wraps the school_invites domain: generate the school's active code, list
 * codes with remaining quota and masked redeemers, and disable a code. All
 * calls go through the Vite business-api proxy with the admin bearer token.
 */

import { request, type AdminApiError } from './adminKnowledge'

export interface InviteRedeemer {
  user_id: string
  phone_masked: string | null
  role: string
  status: string
  created_at: string | null
}

export interface InviteRow {
  id: string
  school_id: string
  code: string
  max_uses: number
  used_count: number
  remaining: number
  expires_at: string | null
  status: string
  created_by: string | null
  created_at: string | null
  redeemed_by: InviteRedeemer[]
}

export interface InviteList {
  total: number
  invites: InviteRow[]
}

export function createInvite(payload: {
  schoolId: string
  maxUses: number
  ttlDays: number
}): Promise<InviteRow> {
  return request('/admin/invites', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      school_id: payload.schoolId,
      max_uses: payload.maxUses,
      ttl_days: payload.ttlDays,
    }),
  })
}

export function listInvites(schoolId = ''): Promise<InviteList> {
  const qs = schoolId ? `?school_id=${encodeURIComponent(schoolId)}` : ''
  return request(`/admin/invites${qs}`)
}

export function disableInvite(code: string): Promise<InviteRow> {
  return request(`/admin/invites/${encodeURIComponent(code)}/disable`, { method: 'POST' })
}

export type { AdminApiError }
