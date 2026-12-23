// F14 C-3 (Task 11): the ops data-requests service must post the explicit
// second-confirmation flag on execute and hit the documented paths with the
// admin token — mirrors services-smoke.test.ts's stubbed-fetch pattern.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

let fetchMock: ReturnType<typeof vi.fn>
beforeEach(() => {
  fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify({ requests: [] }), { status: 200 }))
  vi.stubGlobal('fetch', fetchMock)
  localStorage.setItem('minna_admin_token', 'ops-token')
})
afterEach(() => vi.unstubAllGlobals())

describe('adminRequests', () => {
  it('executeDataRequest posts an explicit confirm flag', async () => {
    fetchMock.mockResolvedValueOnce(new Response(JSON.stringify({ request: { id: 'preq_1', status: 'purged' }, purged_rows: {}, proof_files_removed: 0 }), { status: 200 }))
    const { executeDataRequest } = await import('../../src/services/adminRequests')
    await executeDataRequest('preq_1', true)
    const [url, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit]
    expect(url).toMatch(/\/admin\/requests\/preq_1\/execute$/)
    expect(init.method).toBe('POST')
    expect(JSON.parse(String(init.body))).toEqual({ confirm: true })
  })
  it('list and accept hit the documented paths with the admin token', async () => {
    fetchMock.mockResolvedValueOnce(new Response(JSON.stringify({ id: 'preq_1', status: 'accepted' }), { status: 200 }))
    const mod = await import('../../src/services/adminRequests')
    await mod.listDataRequests()
    await mod.acceptDataRequest('preq_1')
    const [listUrl, listInit] = fetchMock.mock.calls[0] as unknown as [string, RequestInit]
    const [acceptUrl, acceptInit] = fetchMock.mock.calls[1] as unknown as [string, RequestInit]
    expect(listUrl).toMatch(/\/admin\/requests$/)
    expect((listInit.headers as Record<string, string>).Authorization).toBe('Bearer ops-token')
    expect(acceptUrl).toMatch(/\/admin\/requests\/preq_1\/accept$/)
    expect(acceptInit.method).toBe('POST')
  })
})
