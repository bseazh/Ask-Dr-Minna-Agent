/**
 * Ops data-requests API client (F14 / C-3 — parent delete & export requests).
 *
 * The ops worklist behind `/admin/requests`: an accepted delete request is
 * executed by a NAMED ops human with a server-enforced second confirmation
 * (`{ confirm: true }` — anything else answers 409 CONFIRM_REQUIRED and
 * touches nothing). Same transport conventions as `adminUsers.ts`: rides
 * `request<T>` from `adminKnowledge.ts`, which attaches the admin JWT from
 * `minna_admin_token` automatically.
 */

import { request } from './adminKnowledge'

export interface DataRequestRow {
  id: string
  school_id: string
  user_id: string
  request_type: string
  trigger: string
  status: string
  requested_at: string | null
  completed_at: string | null
}

export interface ExecuteResult {
  request: DataRequestRow
  purged_rows: Record<string, number>
  proof_files_removed: number
}

/** GET /admin/requests — the ops worklist (submitted sorted first server-side). */
export function listDataRequests(): Promise<{ requests: DataRequestRow[] }> {
  return request('/admin/requests')
}

/** POST /admin/requests/{id}/accept — the only transition into `accepted`. */
export function acceptDataRequest(id: string): Promise<DataRequestRow> {
  return request(`/admin/requests/${id}/accept`, { method: 'POST' })
}

/**
 * POST /admin/requests/{id}/execute — C-3: the hard delete only happens when
 * `confirm` is literally true; the server refuses (409 CONFIRM_REQUIRED)
 * before touching any data otherwise.
 */
export function executeDataRequest(id: string, confirm: boolean): Promise<ExecuteResult> {
  return request(`/admin/requests/${id}/execute`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ confirm }),
  })
}

/** GET /admin/requests/{id}/export — the structured profile copy (export type only). */
export function exportDataRequest(id: string): Promise<Record<string, unknown>> {
  return request(`/admin/requests/${id}/export`)
}
