import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import {
  PARENT_TOKEN_KEY,
  clearParentToken,
  getParentToken,
  handleParentApiFailure,
  parentPasswordLogin,
  registerParentRedirect,
  registerParentAccount,
  setParentToken,
  streamChatText,
} from '../../src/services/parentAuth'

// fetch is stubbed per test; localStorage comes from the happy-dom environment.
const fetchMock = vi.fn()
vi.stubGlobal('fetch', fetchMock)

beforeEach(() => {
  fetchMock.mockReset()
  window.localStorage.clear()
  registerParentRedirect(null)
})
afterEach(() => {
  registerParentRedirect(null)
  // Tests that simulate deep-links move the happy-dom URL; restore the root
  // so the historical bare-funnel assertions below stay order-independent.
  window.history.replaceState({}, '', '/')
  vi.unstubAllEnvs()
})

describe('parent token storage', () => {
  it('round-trips and clears the JWT', () => {
    expect(getParentToken()).toBeNull()
    setParentToken('jwt-1')
    expect(window.localStorage.getItem(PARENT_TOKEN_KEY)).toBe('jwt-1')
    expect(getParentToken()).toBe('jwt-1')
    clearParentToken()
    expect(getParentToken()).toBeNull()
  })
})

describe('handleParentApiFailure maps failures onto the auth funnel', () => {
  it('401 clears the token and redirects to /login', () => {
    setParentToken('stale')
    const seen: string[] = []
    registerParentRedirect(p => seen.push(p))
    expect(handleParentApiFailure(401)).toBe(true)
    expect(getParentToken()).toBeNull()
    expect(seen).toEqual(['/login'])
  })

  it('403 CONSENT_REQUIRED redirects to /consent (token kept)', () => {
    setParentToken('jwt')
    const seen: string[] = []
    registerParentRedirect(p => seen.push(p))
    expect(handleParentApiFailure(403, 'CONSENT_REQUIRED')).toBe(true)
    expect(getParentToken()).toBe('jwt')
    expect(seen).toEqual(['/consent'])
  })

  it('everything else is not handled', () => {
    const seen: string[] = []
    registerParentRedirect(p => seen.push(p))
    expect(handleParentApiFailure(403, 'OTHER')).toBe(false)
    expect(handleParentApiFailure(500)).toBe(false)
    expect(seen).toEqual([])
  })

  it('403 from a deep-linked parent page carries ?redirect (C1 residual fix)', () => {
    // Logged-in un-consented parent deep-links /parent/plan: the gate must
    // keep the target so acceptance returns there instead of /parent.
    setParentToken('jwt')
    window.history.replaceState({}, '', '/parent/plan')
    const seen: string[] = []
    registerParentRedirect(p => seen.push(p))
    expect(handleParentApiFailure(403, 'CONSENT_REQUIRED')).toBe(true)
    expect(seen).toEqual(['/consent?redirect=%2Fparent%2Fplan'])
  })

  it('a sibling 403 after the funnel landed on /consent is a no-op (keeps the attached redirect)', () => {
    // Page mounts fire parallel calls; once the first 403 navigated to
    // /consent?redirect=…, re-navigating bare would strip the query.
    setParentToken('jwt')
    window.history.replaceState({}, '', '/consent?redirect=%2Fparent%2Fplan')
    const seen: string[] = []
    registerParentRedirect(p => seen.push(p))
    expect(handleParentApiFailure(403, 'CONSENT_REQUIRED')).toBe(true)
    expect(seen).toEqual([])
  })
})

describe('parentPasswordLogin', () => {
  it('posts account+password WITHOUT an Authorization header (wrong password must not trip the 401 funnel)', async () => {
    setParentToken('jwt-should-not-leak')
    fetchMock.mockResolvedValueOnce(new Response(JSON.stringify({ access_token: 't' }), { status: 200 }))
    await parentPasswordLogin('13800000000', 'pw123456')
    const [url, init] = fetchMock.mock.calls[0]
    expect(url).toBe('/business-api/api/v1/auth/password/login')
    expect(init.method).toBe('POST')
    expect(JSON.parse(init.body)).toEqual({ account: '13800000000', password: 'pw123456' })
    expect(init.headers.Authorization).toBeUndefined()
  })

  it('a failed login throws the ParentApiError with the backend code but does not redirect', async () => {
    const seen: string[] = []
    registerParentRedirect(p => seen.push(p))
    fetchMock.mockResolvedValueOnce(new Response(JSON.stringify({ detail: { code: 'INVALID_CREDENTIALS' } }), { status: 401 }))
    await expect(parentPasswordLogin('13800000000', 'bad')).rejects.toMatchObject({ status: 401, code: 'INVALID_CREDENTIALS' })
    expect(seen).toEqual([]) // bare fetch on purpose: stays on the page
  })
})

describe('registerParentAccount', () => {
  it('posts the three-field payload to /auth/register', async () => {
    fetchMock.mockResolvedValueOnce(new Response(JSON.stringify({ access_token: 't' }), { status: 200 }))
    await registerParentAccount({ phone: '13800000000', country_code: '+86', password: 'abc12345', invite_code: 'INV-1' })
    const [url, init] = fetchMock.mock.calls[0]
    expect(url).toBe('/business-api/api/v1/auth/register')
    expect(JSON.parse(init.body)).toEqual({
      phone: '13800000000',
      country_code: '+86',
      password: 'abc12345',
      invite_code: 'INV-1',
    })
  })
})

describe('authenticated requests via request()', () => {
  it('attaches the stored bearer token and surfaces backend error codes', async () => {
    setParentToken('jwt-9')
    // consent/latest succeeds with the header…
    fetchMock.mockResolvedValueOnce(new Response(JSON.stringify({ policy_version: '1.0' }), { status: 200 }))
    const { getLatestConsent } = await import('../../src/services/parentAuth')
    await getLatestConsent()
    expect(fetchMock.mock.calls[0][1].headers.Authorization).toBe('Bearer jwt-9')
    // …and a 403 CONSENT_REQUIRED failure routes to /consent.
    fetchMock.mockResolvedValueOnce(new Response(JSON.stringify({ detail: { code: 'CONSENT_REQUIRED' } }), { status: 403 }))
    const seen: string[] = []
    registerParentRedirect(p => seen.push(p))
    await expect(getLatestConsent()).rejects.toMatchObject({ status: 403, code: 'CONSENT_REQUIRED' })
    expect(seen).toEqual(['/consent'])
  })
})

describe('acceptConsent nickname payload (B3, ruling R8)', () => {
  it('sends { nickname } and retries with the legacy {} body on a 422 unknown-field rejection', async () => {
    setParentToken('jwt-nick')
    // First call: a stricter backend refuses the unknown/over-long nickname…
    fetchMock.mockResolvedValueOnce(
      new Response(JSON.stringify({ detail: { code: 'NICKNAME_TOO_LONG' } }), { status: 422 }),
    )
    // …second call with the legacy empty body must succeed (acceptance never blocks).
    fetchMock.mockResolvedValueOnce(
      new Response(JSON.stringify({ accepted: true, policy_version: 'v1', record_id: 'cst1' }), { status: 200 }),
    )
    const { acceptConsent } = await import('../../src/services/parentAuth')
    const res = await acceptConsent('小豆丁')
    expect(res).toMatchObject({ accepted: true })
    expect(fetchMock.mock.calls[0][0]).toBe('/business-api/api/v1/consent/accept')
    expect(JSON.parse(fetchMock.mock.calls[0][1].body)).toEqual({ nickname: '小豆丁' })
    expect(fetchMock.mock.calls[1][0]).toBe('/business-api/api/v1/consent/accept')
    expect(JSON.parse(fetchMock.mock.calls[1][1].body)).toEqual({})
  })

  it('sends {} when no nickname was typed and never retries on success', async () => {
    fetchMock.mockResolvedValueOnce(
      new Response(JSON.stringify({ accepted: true, policy_version: 'v1', record_id: 'cst2' }), { status: 200 }),
    )
    const { acceptConsent } = await import('../../src/services/parentAuth')
    await acceptConsent()
    expect(JSON.parse(fetchMock.mock.calls[0][1].body)).toEqual({})
    expect(fetchMock.mock.calls.length).toBe(1)
  })

  it('blank nicknames travel as {} and other failures surface without a retry', async () => {
    fetchMock.mockResolvedValueOnce(
      new Response(JSON.stringify({ detail: { code: 'X' } }), { status: 500 }),
    )
    const { acceptConsent } = await import('../../src/services/parentAuth')
    await expect(acceptConsent('   ')).rejects.toMatchObject({ status: 500 })
    expect(JSON.parse(fetchMock.mock.calls[0][1].body)).toEqual({})
    expect(fetchMock.mock.calls.length).toBe(1)
  })
})

describe('streamChatText SSE parsing', () => {
  function sseResponse(frames: string[]): Response {
    const encoded = frames.map(f => `data: ${f}\n\n`).join('')
    const body = new ReadableStream({
      start(controller) {
        controller.enqueue(new TextEncoder().encode(encoded))
        controller.close()
      },
    })
    return { ok: true, body } as unknown as Response
  }

  it('routes OpenAI deltas to onDelta, meta frames to onMeta and stops at [DONE]', async () => {
    fetchMock.mockResolvedValueOnce(sseResponse([
      '{"choices":[{"delta":{"content":"你"}}]}',
      '{"minna_meta":{"stage":"searching"}}',
      '{"choices":[{"delta":{"content":"好"}}]}',
      '{"minna_meta":{"stage":"citations","citations":[{"title":"书","depth":"L2"}]}}',
      '{"choices":[{"delta":{"content":"呀"}}]}',
      '[DONE]',
    ]))
    const deltas: string[] = []
    const metas: string[] = []
    await streamChatText('你好吗', d => deltas.push(d), { onMeta: m => metas.push(m.stage), sessionId: 'conv-1', language: 'yue' })
    expect(deltas.join('')).toBe('你好呀')
    expect(metas).toEqual(['searching', 'citations'])
    const [url, init] = fetchMock.mock.calls[0]
    expect(url).toBe('/business-api/api/v1/chat/text')
    expect(JSON.parse(init.body)).toEqual({ message: '你好吗', language: 'yue', session_id: 'conv-1' })
    expect(init.headers.Authorization).toBeUndefined() // no token stored in this test
  })

  it('keeps history out when empty and passes history when given', async () => {
    fetchMock.mockResolvedValueOnce(sseResponse(['[DONE]']))
    await streamChatText('m', () => {}, { history: [{ role: 'user', content: ' earlier' }] })
    // history rides verbatim; trimming is buildHistoryWindow's job at the call site.
    expect(JSON.parse(fetchMock.mock.calls[0][1].body).history).toEqual([{ role: 'user', content: ' earlier' }])
  })

  it('treats plain-text data lines as reply text (tolerant reader)', async () => {
    fetchMock.mockResolvedValueOnce(sseResponse(['"裸字符串"', '[DONE]']))
    const deltas: string[] = []
    await streamChatText('m', d => deltas.push(d))
    expect(deltas.join('')).toBe('裸字符串')
  })

  it('throws and runs the funnel on a failed stream', async () => {
    const seen: string[] = []
    registerParentRedirect(p => seen.push(p))
    fetchMock.mockResolvedValueOnce(new Response(JSON.stringify({ detail: { code: 'X' } }), { status: 500 }))
    await expect(streamChatText('m', () => {})).rejects.toMatchObject({ status: 500 })
    expect(seen).toEqual([])
  })
})
