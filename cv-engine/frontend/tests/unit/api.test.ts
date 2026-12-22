import { beforeEach, describe, expect, it, vi } from 'vitest'
import {
  createSession,
  deleteSession,
  getCharacters,
  sendMessage,
} from '../../src/services/api'
import { setParentToken } from '../../src/services/parentAuth'

const fetchMock = vi.fn()
vi.stubGlobal('fetch', fetchMock)

beforeEach(() => {
  fetchMock.mockReset()
  window.localStorage.clear()
})

function okResponse(value: unknown, status = 200): Response {
  return new Response(JSON.stringify(value), { status })
}

describe('engine REST client', () => {
  it('createSession posts the full payload with the parent bearer token', async () => {
    setParentToken('jwt-e')
    fetchMock.mockResolvedValueOnce(okResponse({ session_id: 's1', mode: 'standard' }))
    const resp = await createSession('char-1', 'standard', 'yue', 'happy', '1.1', { userId: 'u1', schoolId: 'sz' }, { audioOnly: true, streamingMode: 'livekit', conversationId: 'conv-9' })
    expect(resp.session_id).toBe('s1')
    const [url, init] = fetchMock.mock.calls[0]
    expect(url).toBe('/api/v1/sessions')
    expect(init.headers.Authorization).toBe('Bearer jwt-e')
    expect(JSON.parse(init.body)).toEqual({
      character_id: 'char-1',
      mode: 'standard',
      language: 'yue',
      speaking_style: 'happy',
      speech_rate: '1.1',
      parent_user_id: 'u1',
      parent_school_id: 'sz',
      audio_only: true,
      streaming_mode: 'livekit',
      conversation_id: 'conv-9',
    })
  })

  it('deleteSession uses keepalive and tolerates 404', async () => {
    fetchMock.mockResolvedValueOnce(new Response('', { status: 204 }))
    await deleteSession('s1', true)
    expect(fetchMock.mock.calls[0]).toEqual(['/api/v1/sessions/s1', { method: 'DELETE', keepalive: true }])
    fetchMock.mockResolvedValueOnce(new Response('', { status: 404 }))
    await expect(deleteSession('s1')).resolves.toBeUndefined()
    fetchMock.mockResolvedValueOnce(new Response('', { status: 500 }))
    await expect(deleteSession('s1')).rejects.toThrow('Failed to delete session: 500')
  })

  it('sendMessage posts {text} and getCharacters reads the list', async () => {
    fetchMock.mockResolvedValueOnce(okResponse({ status: 'queued' }))
    await sendMessage('s1', '你好')
    const [, init] = fetchMock.mock.calls[0]
    expect(fetchMock.mock.calls[0][0]).toBe('/api/v1/sessions/s1/message')
    expect(init.method).toBe('POST')
    expect(JSON.parse(init.body)).toEqual({ text: '你好' })

    fetchMock.mockResolvedValueOnce(okResponse([{ id: 'c1' }]))
    const chars = await getCharacters()
    expect(fetchMock.mock.calls[1][0]).toBe('/api/v1/characters')
    expect(chars).toEqual([{ id: 'c1' }])
  })

  it('surfaces the backend error message from the JSON body', async () => {
    fetchMock.mockResolvedValueOnce(new Response(JSON.stringify({ error: 'only the standard pipeline mode is supported' }), { status: 400 }))
    await expect(createSession('c')).rejects.toThrow('only the standard pipeline mode is supported')
  })
})
