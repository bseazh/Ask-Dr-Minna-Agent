import { beforeEach, describe, expect, it, vi } from 'vitest'
import { setParentToken } from '../../src/services/parentAuth'

// Contract smoke for the thin business-api wrappers: right URL, method, body
// and auth header. Deeper behaviour lives in the dedicated suites above.
const fetchMock = vi.fn()
vi.stubGlobal('fetch', fetchMock)

beforeEach(() => {
  fetchMock.mockReset()
  window.localStorage.clear()
})

function ok(value: unknown, status = 200): Response {
  return new Response(JSON.stringify(value), { status })
}

describe('services/sessions (paid funnel ledger hooks)', () => {
  it('admitSession posts the mode and tick/finish hit the ledger paths', async () => {
    setParentToken('p-jwt')
    const { admitSession, tickSession, finishSession } = await import('../../src/services/sessions')
    fetchMock.mockResolvedValueOnce(ok({ status: 'ready' }))
    await admitSession('avatar_video')
    expect(fetchMock.mock.calls[0][0]).toBe('/business-api/api/v1/sessions/admit')
    expect(JSON.parse(fetchMock.mock.calls[0][1].body)).toEqual({ mode: 'avatar_video' })
    expect(fetchMock.mock.calls[0][1].headers.Authorization).toBe('Bearer p-jwt')

    fetchMock.mockResolvedValueOnce(ok({ projected_remaining_seconds: 100 }))
    await tickSession('s1', 5)
    expect(fetchMock.mock.calls[1][0]).toBe('/business-api/api/v1/sessions/s1/tick?elapsed_seconds=5')

    fetchMock.mockResolvedValueOnce(ok({ status: 'ended' }))
    await finishSession('s1', 42)
    expect(fetchMock.mock.calls[2][0]).toBe('/business-api/api/v1/sessions/s1/finish')
    expect(JSON.parse(fetchMock.mock.calls[2][1].body)).toEqual({ billable_seconds: 42, end_reason: 'user_hangup' })
  })
})

describe('services/sessionHooks (L3 call ledger client)', () => {
  it('admit / first-utterance / tick carry the parent token', async () => {
    setParentToken('hook-jwt')
    const { admitL3Call, markFirstUtterance } = await import('../../src/services/sessionHooks')
    fetchMock.mockResolvedValueOnce(ok({ session_id: 's', status: 'ready', remaining_seconds: 60 }))
    await admitL3Call()
    expect(fetchMock.mock.calls[0][1].headers.Authorization).toBe('Bearer hook-jwt')
    fetchMock.mockResolvedValueOnce(ok({ session_id: 's' }))
    await markFirstUtterance('s1')
    expect(fetchMock.mock.calls[1][0]).toBe('/business-api/api/v1/sessions/s1/first-utterance')
  })
})

describe('services/plans', () => {
  it('savePlan posts title+detail; listReports reads the list', async () => {
    setParentToken('p')
    const { savePlan, listReports } = await import('../../src/services/plans')
    fetchMock.mockResolvedValueOnce(ok({ plan: { id: 'p1' } }))
    await savePlan('s1', 't', 'd', true)
    expect(fetchMock.mock.calls[0][0]).toBe('/business-api/api/v1/plans')
    expect(JSON.parse(fetchMock.mock.calls[0][1].body)).toEqual({
      session_id: 's1', title: 't', detail: 'd', opt_in_confirmed: true,
    })
    fetchMock.mockResolvedValueOnce(ok({ reports: [] }))
    await listReports()
    expect(fetchMock.mock.calls[1][0]).toBe('/business-api/api/v1/reports')
  })
})

describe('services/safetyAdmin (parent + admin scopes)', () => {
  it('triggerEmergency authenticates as the parent; fetchAlerts as the admin', async () => {
    setParentToken('parent-tok')
    window.localStorage.setItem('minna_admin_token', 'admin-tok')
    const { triggerEmergency, fetchAlerts } = await import('../../src/services/safetyAdmin')
    fetchMock.mockResolvedValueOnce(ok({ triggered: true }))
    await triggerEmergency('s1')
    expect(fetchMock.mock.calls[0][1].headers.Authorization).toBe('Bearer parent-tok')
    fetchMock.mockResolvedValueOnce(ok({ alerts: [] }))
    await fetchAlerts()
    expect(fetchMock.mock.calls[1][1].headers.Authorization).toBe('Bearer admin-tok')
  })
})

describe('services/parentAccount + parentDataRights + surveyEval', () => {
  it('fetchParentMe degrades to null on 404 and funnels on 401', async () => {
    setParentToken('t')
    const { fetchParentMe } = await import('../../src/services/parentAccount')
    fetchMock.mockResolvedValueOnce(new Response('{}', { status: 404 }))
    expect(await fetchParentMe()).toBeNull()
    fetchMock.mockResolvedValueOnce(new Response('{}', { status: 401 }))
    expect(await fetchParentMe()).toBeNull()
    expect(window.localStorage.getItem('minna_parent_token')).toBeNull() // 401 funnel cleared it
  })

  it('putMemorySetting flips the memory switch; submitDataRequest posts the type', async () => {
    setParentToken('t')
    const { putMemorySetting } = await import('../../src/services/parentDataRights')
    const { submitDataRequest } = await import('../../src/services/parentDataRights')
    fetchMock.mockResolvedValueOnce(ok({ memory_enabled: false }))
    await putMemorySetting(false)
    expect(JSON.parse(fetchMock.mock.calls[0][1].body)).toEqual({ memory_enabled: false })
    fetchMock.mockResolvedValueOnce(ok({ id: 'd1' }))
    await submitDataRequest('export')
    expect(fetchMock.mock.calls[1][1].method).toBe('POST')
  })

  it('surveyEval status + issueSurveyCode', async () => {
    setParentToken('t')
    const mod = await import('../../src/services/surveyEval')
    fetchMock.mockResolvedValueOnce(ok({ done: false }))
    await mod.fetchSurveyStatus()
    expect(fetchMock.mock.calls[0][0]).toBe('/business-api/api/v1/survey/status')
    fetchMock.mockResolvedValueOnce(ok({ code: 'SC1' }))
    await mod.issueSurveyCode('pre')
    expect(fetchMock.mock.calls[1][0]).toBe('/business-api/api/v1/survey/code')
    expect(JSON.parse(fetchMock.mock.calls[1][1].body)).toEqual({ kind: 'pre' })
  })
})

describe('services/admin* (staff token + query building)', () => {
  beforeEach(() => {
    window.localStorage.setItem('minna_admin_token', 'a-jwt')
    window.localStorage.setItem('minna_admin_role', 'ops')
  })

  it('adminUsers.listUsers builds the filter query with the admin token', async () => {
    const { listUsers } = await import('../../src/services/adminUsers')
    fetchMock.mockResolvedValueOnce(ok({ users: [], total: 0 }))
    await listUsers({ q: '138', role: 'parent', reveal: true })
    const url = fetchMock.mock.calls[0][0] as string
    expect(url.startsWith('/business-api/api/v1/admin/users?')).toBe(true)
    expect(url).toContain('q=138')
    expect(url).toContain('role=parent')
    expect(url).toContain('reveal=true')
    expect(fetchMock.mock.calls[0][1].headers.Authorization).toBe('Bearer a-jwt')
  })

  it('adminInvites.createInvite posts the payload', async () => {
    const { createInvite } = await import('../../src/services/adminInvites')
    fetchMock.mockResolvedValueOnce(ok({ code: 'INV1' }))
    await createInvite({ school_id: 'sz', quota: 5, note: 'x' } as never)
    expect(fetchMock.mock.calls[0][1].method).toBe('POST')
    expect(fetchMock.mock.calls[0][1].headers.Authorization).toBe('Bearer a-jwt')
  })

  it('adminVideos publishes valid categories; adminKnowledge token round-trips', async () => {
    const { VIDEO_CATEGORIES } = await import('../../src/services/adminVideos')
    expect(VIDEO_CATEGORIES.length).toBeGreaterThan(0)
    const { setAdminToken, getAdminToken, clearAdminToken } = await import('../../src/services/adminKnowledge')
    setAdminToken('k1')
    expect(getAdminToken()).toBe('k1')
    clearAdminToken()
    expect(getAdminToken()).toBe('')
  })
})
