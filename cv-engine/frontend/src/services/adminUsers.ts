/**
 * Admin user management API client (Wave 6).
 *
 * Wraps the admin_users domain: user list with filters, role/school/status
 * patch, password reset and the append-only manual minute grant. All calls go
 * through the Vite business-api proxy with the admin bearer token.
 */

import { request, type AdminApiError } from './adminKnowledge'

export interface AdminUserRow {
  id: string
  phone_masked: string | null
  phone_e164?: string | null
  school_id: string
  role: string
  status: string
  balance_seconds: number
  created_at: string
}

export interface AdminUserList {
  total: number
  users: AdminUserRow[]
}

export interface AdjustMinutesResult {
  user_id: string
  delta_minutes: number
  balance_seconds: number
  idempotency_key: string
  [key: string]: unknown
}

export interface UserListFilter {
  q?: string
  role?: string
  schoolId?: string
  status?: string
  /** Ops-only: include the full E.164 numbers (reviewers get 403). */
  reveal?: boolean
}

export function listUsers(filter: UserListFilter = {}): Promise<AdminUserList> {
  const params = new URLSearchParams()
  if (filter.q) params.set('q', filter.q)
  if (filter.role) params.set('role', filter.role)
  if (filter.schoolId) params.set('school_id', filter.schoolId)
  if (filter.status) params.set('status', filter.status)
  if (filter.reveal) params.set('reveal', 'true')
  const qs = params.toString()
  return request(`/admin/users${qs ? `?${qs}` : ''}`)
}

export function updateUser(
  userId: string,
  patch: { role?: string; schoolId?: string; status?: string },
): Promise<AdminUserRow> {
  const body: Record<string, string> = {}
  if (patch.role) body.role = patch.role
  if (patch.schoolId) body.school_id = patch.schoolId
  if (patch.status) body.status = patch.status
  return request(`/admin/users/${encodeURIComponent(userId)}`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  })
}

export function resetUserPassword(userId: string, newPassword: string): Promise<{ reset: boolean }> {
  return request(`/admin/users/${encodeURIComponent(userId)}/reset-password`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ new_password: newPassword }),
  })
}

export function adjustUserMinutes(
  userId: string,
  deltaMinutes: number,
  reason = 'admin_manual_grant',
): Promise<AdjustMinutesResult> {
  return request(`/admin/users/${encodeURIComponent(userId)}/adjust-minutes`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ delta_minutes: deltaMinutes, reason }),
  })
}

export type { AdminApiError }
