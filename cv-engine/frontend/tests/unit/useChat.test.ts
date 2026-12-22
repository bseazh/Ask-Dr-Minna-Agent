import { beforeEach, describe, expect, it, vi } from 'vitest'

// Minimal fake WebSocket: the composable only uses readyState, send, close
// and the onopen/onmessage/onclose/onerror handler slots.
class FakeWebSocket {
  static instances: FakeWebSocket[] = []
  static OPEN = 1
  static CLOSED = 3
  readyState = 0
  sent: string[] = []
  closed = false
  onopen: ((ev: unknown) => void) | null = null
  onmessage: ((ev: { data: string }) => void) | null = null
  onclose: ((ev: unknown) => void) | null = null
  onerror: ((ev: unknown) => void) | null = null
  constructor(public url: string) {
    FakeWebSocket.instances.push(this)
  }
  send(data: string): void {
    this.sent.push(data)
  }
  close(): void {
    this.closed = true
    this.readyState = FakeWebSocket.CLOSED
    this.onclose?.({})
  }
  openForTest(): void {
    this.readyState = FakeWebSocket.OPEN
    this.onopen?.({})
  }
  receive(payload: unknown): void {
    this.onmessage?.({ data: JSON.stringify(payload) })
  }
}

const fetchMock = vi.fn()
vi.stubGlobal('fetch', fetchMock)
vi.stubGlobal('WebSocket', FakeWebSocket as unknown as typeof WebSocket)

import { useChat } from '../../src/composables/useChat'

function lastSocket(): FakeWebSocket {
  return FakeWebSocket.instances[FakeWebSocket.instances.length - 1]
}

async function connectedChat(sessionId = 's-1') {
  const chat = useChat(() => sessionId)
  const connecting = chat.connect()
  lastSocket().openForTest()
  await connecting
  return { chat, ws: lastSocket() }
}

beforeEach(() => {
  FakeWebSocket.instances = []
  fetchMock.mockReset()
  vi.spyOn(console, 'warn').mockImplementation(() => {})
})

describe('useChat transcript handling', () => {
  it('shows the parent speech live, finalizes it as a user message, then clears the caption', async () => {
    const { chat, ws } = await connectedChat()
    ws.receive({ type: 'transcript', speaker: 'user', text: '孩子不肯写作业' })
    expect(chat.currentTranscript.value).toBe('孩子不肯写作业')
    ws.receive({ type: 'transcript', speaker: 'user', text: '孩子不肯写作业。', is_final: true })
    expect(chat.currentTranscript.value).toBe('')
    const last = chat.messages.value[chat.messages.value.length - 1]
    expect(last.role).toBe('user')
    expect(last.content).toBe('孩子不肯写作业。')
  })

  it('accumulates assistant partials into the reply draft and finalizes with parked citations', async () => {
    const { chat, ws } = await connectedChat()
    ws.receive({ type: 'kb_status', stage: 'searching' })
    expect(chat.kbSearching.value).toBe(true)
    ws.receive({ type: 'citations', citations: [{ title: '正面管教', depth: 'L2' }] })
    expect(chat.kbSearching.value).toBe(false)

    ws.receive({ type: 'transcript', speaker: 'assistant', text: '先连' })
    ws.receive({ type: 'transcript', speaker: 'assistant', text: '接，再纠正。' })
    expect(chat.currentLLMResponse.value).toBe('先连接，再纠正。')

    ws.receive({ type: 'transcript', speaker: 'assistant', text: '先连接，再纠正。', is_final: true })
    const last = chat.messages.value[chat.messages.value.length - 1]
    expect(last.role).toBe('assistant')
    expect(last.content).toBe('先连接，再纠正。')
    expect(last.citations).toHaveLength(1) // parked citations land on the finalized reply
    // The reply draft stays visible until the agent reports idle (original behaviour).
    expect(chat.currentLLMResponse.value).toBe('先连接，再纠正。')
  })

  it('final assistant text starting with a fresh chunk concatenates the draft (MiniMax chunking)', async () => {
    const { chat, ws } = await connectedChat()
    ws.receive({ type: 'transcript', speaker: 'assistant', text: '第一段。' })
    // Final frame repeats nothing of the draft: draft + incoming wins.
    ws.receive({ type: 'transcript', speaker: 'assistant', text: '第二段。', is_final: true })
    expect(chat.messages.value[chat.messages.value.length - 1].content).toBe('第一段。第二段。')
  })
})

describe('useChat fallback + control paths', () => {
  it('llm_token accumulates into currentTextResponse and finalizes the text reply', async () => {
    const { chat, ws } = await connectedChat()
    ws.receive({ type: 'llm_token', accumulated: '部分' })
    ws.receive({ type: 'llm_token', accumulated: '部分回复', is_final: true })
    expect(chat.messages.value[chat.messages.value.length - 1].content).toBe('部分回复')
    expect(chat.currentLLMResponse.value).toBe('')
  })

  it('attaches late citations to the current assistant bubble, not the next one (D-F09-5)', async () => {
    const { chat, ws } = await connectedChat()
    // The reply finalizes BEFORE the citations event arrives (WS reordering).
    ws.receive({ type: 'transcript', speaker: 'assistant', text: '先连接再纠正。', is_final: true })
    const bubble = chat.messages.value[chat.messages.value.length - 1]
    expect(bubble.role).toBe('assistant')
    expect(bubble.citations).toBeUndefined()
    ws.receive({ type: 'citations', citations: [{ title: '正面管教', depth: 'L1' }] })
    // The late event must backfill the CURRENT bubble...
    expect(chat.messages.value[chat.messages.value.length - 1].citations).toHaveLength(1)
    // ...and must not leak into a following reply that carries none.
    ws.receive({ type: 'transcript', speaker: 'assistant', text: '下一轮回复', is_final: true })
    expect(chat.messages.value[chat.messages.value.length - 1].citations).toBeUndefined()
  })

  it('assistant_message lands as-is', async () => {
    const { chat, ws } = await connectedChat()
    ws.receive({ type: 'assistant_message', text: '一次性回复' })
    expect(chat.messages.value[chat.messages.value.length - 1].content).toBe('一次性回复')
  })

  it('the error event pushes a system message and resets transient state', async () => {
    const { chat, ws } = await connectedChat()
    ws.receive({ type: 'transcript', speaker: 'user', text: '进行中' })
    ws.receive({ type: 'error', message: 'engine down' })
    const last = chat.messages.value[chat.messages.value.length - 1]
    expect(last.role).toBe('system')
    expect(last.content).toContain('engine down')
    expect(chat.currentTranscript.value).toBe('')
  })

  it('avatar_status drives the pill state and idle resets the draft', async () => {
    const { chat, ws } = await connectedChat()
    ws.receive({ type: 'avatar_status', status: 'speaking' })
    expect(chat.avatarStatus.value).toBe('speaking')
    ws.receive({ type: 'transcript', speaker: 'assistant', text: '残留' })
    ws.receive({ type: 'avatar_status', status: 'idle' })
    expect(chat.avatarStatus.value).toBe('idle')
    expect(chat.currentLLMResponse.value).toBe('')
  })

  it('baidu_xiling_audio events reach the registered handler (the lossless PCM relay)', async () => {
    const { chat, ws } = await connectedChat()
    const seen: Array<Record<string, unknown>> = []
    chat.registerBaiduXilingAudioHandler(e => seen.push({ ...e }))
    ws.receive({ type: 'baidu_xiling_audio', request_id: 'r1', audio: 'AAAA', first: true, last: false, turn_seq: 3 })
    expect(seen).toEqual([{ requestId: 'r1', audio: 'AAAA', first: true, last: false, turnSeq: 3 }])
  })
})

describe('useChat outbound paths', () => {
  it('sendText over an open WS relays text_input and appends the user bubble once', async () => {
    const { chat, ws } = await connectedChat()
    chat.sendText('  你好  ')
    expect(ws.sent).toContain(JSON.stringify({ type: 'text_input', text: '你好' }))
    const userBubbles = chat.messages.value.filter(m => m.role === 'user' && m.content === '你好')
    expect(userBubbles).toHaveLength(1)
  })

  it('sendText falls back to HTTP when the WS is down, and reports a missing session', async () => {
    const { chat, ws } = await connectedChat()
    ws.readyState = FakeWebSocket.CLOSED
    fetchMock.mockResolvedValueOnce(new Response('{}', { status: 202 }))
    chat.sendText('离线消息')
    await new Promise(r => setTimeout(r, 0))
    expect(fetchMock.mock.calls[0][0]).toBe('/api/v1/sessions/s-1/message')
    expect(JSON.parse(fetchMock.mock.calls[0][1].body)).toEqual({ text: '离线消息' })

    const noSession = useChat(() => '')
    const p = noSession.connect()
    lastSocket().openForTest()
    await p
    lastSocket().readyState = FakeWebSocket.CLOSED
    noSession.sendText('无会话')
    const last = noSession.messages.value[noSession.messages.value.length - 1]
    expect(last.role).toBe('system')
  })

  it('sendText ignores whitespace-only input; interrupt sends the interrupt frame', async () => {
    const { chat, ws } = await connectedChat()
    chat.sendText('   ')
    expect(chat.messages.value).toHaveLength(0)
    chat.interrupt()
    expect(ws.sent).toContain(JSON.stringify({ type: 'interrupt' }))
  })

  it('sendWSMessage reports failure when the socket is closed (client_media_ready gate)', async () => {
    const { chat, ws } = await connectedChat()
    expect(chat.sendWSMessage({ type: 'client_media_ready' })).toBe(true)
    ws.readyState = FakeWebSocket.CLOSED
    expect(chat.sendWSMessage({ type: 'client_media_ready' })).toBe(false)
  })

  it('disconnect closes the socket and resets state; unknown types only warn', async () => {
    const { chat, ws } = await connectedChat()
    ws.receive({ type: 'mystery_type' })
    expect(vi.mocked(console.warn).mock.calls.some(c => String(c[0]).includes('Unknown message type'))).toBe(true)
    chat.disconnect()
    expect(ws.closed).toBe(true)
    expect(chat.isConnected.value).toBe(false)
  })
})
