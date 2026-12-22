// Chat WebSocket composable for the Baidu Xiling call page.
//
// Since the 2026-12 cleanup every conversation turn runs on the voice-agent;
// the engine's WebSocket only relays transcripts, knowledge metadata, avatar
// status and the Baidu Xiling PCM audio stream to this page. The task
// timeline, dialog-context history, idle-video pushes, visual input and the
// Direct WebRTC signaling relay are gone with the retired engine pipelines.

import { ref, computed } from 'vue'
import { sendMessage } from '../services/api'
import { translate } from '../i18n'
import type { ChatKnowledgeCitation } from '../services/knowledge'

export interface ChatMessage {
  id?: string
  role: 'user' | 'assistant' | 'system'
  content: string
  timestamp: number
  citations?: ChatKnowledgeCitation[]
}

export type AvatarStatus = 'idle' | 'speaking' | 'processing'

export interface BaiduXilingAudioEvent {
  requestId: string
  audio: string
  first: boolean
  last: boolean
  turnSeq: number
}

function readString(value: unknown): string {
  return typeof value === 'string' ? value : ''
}

export function useChat(sessionId: () => string) {
  const ws = ref<WebSocket | null>(null)
  const messages = ref<ChatMessage[]>([])
  const currentTranscript = ref('')
  const currentVoiceResponse = ref('')   // partial transcript draft (voice pipeline)
  const currentTextResponse = ref('')    // accumulated llm tokens (text fallback)
  const activeResponseId = ref<string>('')
  const voiceDraft = ref('')

  const kbSearching = ref(false)
  let pendingCitations: ChatKnowledgeCitation[] | null = null

  const currentLLMResponse = computed(() => currentTextResponse.value || currentVoiceResponse.value)
  const avatarStatus = ref<AvatarStatus>('idle')
  const isConnected = ref(false)

  function takePendingCitations(): ChatKnowledgeCitation[] | undefined {
    const parked = pendingCitations
    pendingCitations = null
    return parked ?? undefined
  }

  function resetTransientState() {
    currentTranscript.value = ''
    currentVoiceResponse.value = ''
    currentTextResponse.value = ''
    activeResponseId.value = ''
    voiceDraft.value = ''
    pendingCitations = null
    kbSearching.value = false
  }

  function upsertMessage(message: ChatMessage) {
    if (message.id) {
      const existingIndex = messages.value.findIndex(m => m.id === message.id)
      if (existingIndex >= 0) {
        messages.value.splice(existingIndex, 1, message)
        return
      }
    }
    messages.value.push(message)
  }

  function clearActiveResponse(responseId: string) {
    if (activeResponseId.value === responseId) {
      activeResponseId.value = ''
    }
  }

  let baiduXilingAudioHandler: ((event: BaiduXilingAudioEvent) => void) | null = null

  function registerBaiduXilingAudioHandler(fn: (event: BaiduXilingAudioEvent) => void) {
    baiduXilingAudioHandler = fn
  }

  function sendWSMessage(msg: Record<string, unknown>): boolean {
    if (!ws.value || ws.value.readyState !== WebSocket.OPEN) return false
    ws.value.send(JSON.stringify(msg))
    return true
  }

  function connect(): Promise<void> {
    return new Promise((resolve, reject) => {
      const wsBase = import.meta.env.VITE_WS_BASE || `${window.location.protocol === 'https:' ? 'wss:' : 'ws:'}//${window.location.host}`
      const url = `${wsBase}/ws/chat/${sessionId()}`
      ws.value = new WebSocket(url)

      ws.value.onopen = () => {
        isConnected.value = true
        resolve()
      }

      ws.value.onclose = () => {
        isConnected.value = false
      }

      ws.value.onerror = (e) => {
        reject(e)
      }

      ws.value.onmessage = (event: MessageEvent) => {
        const data = JSON.parse(event.data)

        switch (data.type) {
          case 'transcript': {
            const role: ChatMessage['role'] = data.speaker === 'assistant' ? 'assistant' : 'user'
            if (role === 'user') {
              // Live caption of the parent's speech until the turn finalizes.
              currentTranscript.value = data.text || ''
              if (data.is_final) {
                if (data.text) {
                  upsertMessage({
                    id: `user-${Date.now()}`,
                    role,
                    content: data.text,
                    timestamp: Date.now(),
                  })
                }
                currentTranscript.value = ''
              }
            } else {
              // The voice-agent streams partial captions; the finalized text
              // lands as a normal assistant message.
              if (data.is_final) {
                const draft = voiceDraft.value
                const incoming = data.text || ''
                const finalText = draft && incoming && !incoming.startsWith(draft)
                  ? draft + incoming
                  : (incoming || draft)
                if (finalText) {
                  upsertMessage({
                    id: activeResponseId.value || `voice-${Date.now()}`,
                    role,
                    content: finalText,
                    timestamp: Date.now(),
                    citations: takePendingCitations(),
                  })
                }
                voiceDraft.value = ''
                clearActiveResponse(activeResponseId.value)
              } else {
                voiceDraft.value = (voiceDraft.value || '') + (data.text || '')
                activeResponseId.value = activeResponseId.value || `voice-${Date.now()}`
                currentVoiceResponse.value = voiceDraft.value
              }
            }
            break
          }

          case 'llm_token': {
            // Text fallback (HTTP-relayed turns) accumulates tokens instead.
            const responseId = activeResponseId.value || `text-${Date.now()}`
            activeResponseId.value = responseId
            currentTextResponse.value = data.accumulated
            if (data.is_final) {
              upsertMessage({
                id: responseId,
                role: 'assistant',
                content: data.accumulated,
                timestamp: Date.now(),
                citations: takePendingCitations(),
              })
              currentTextResponse.value = ''
              clearActiveResponse(responseId)
            }
            break
          }

          case 'assistant_message': {
            upsertMessage({
              id: `assistant-message-${Date.now()}`,
              role: 'assistant',
              content: data.text || data.message || '',
              timestamp: Date.now(),
            })
            break
          }

          // WP5 (O7): engine-relayed brain knowledge metadata. Both events
          // arrive before the first reply token; citations stay parked until
          // the reply message is finalized.
          case 'kb_status': {
            kbSearching.value = data.stage === 'searching'
            break
          }

          case 'citations': {
            kbSearching.value = false
            const list = Array.isArray(data.citations) ? (data.citations as ChatKnowledgeCitation[]) : []
            if (!list.length) {
              pendingCitations = null
              break
            }
            // D-F09-5: WS reordering can deliver citations AFTER the reply
            // finalized. Backfill the current assistant bubble (within a
            // small window so an old reply is never rewritten); otherwise
            // park them for the next finalized reply as before.
            const last = messages.value[messages.value.length - 1]
            if (last && last.role === 'assistant' && !last.citations
                && Date.now() - last.timestamp < 10_000) {
              messages.value.splice(messages.value.length - 1, 1, { ...last, citations: list })
            } else {
              pendingCitations = list
            }
            break
          }

          case 'avatar_warning':
            console.warn('[CyberVerse]', data.message || data)
            break

          case 'error': {
            const message = readString(data.message) || translate('chat.serverErrorFallback')
            messages.value.push({
              role: 'system',
              content: translate('chat.serverError', { message }),
              timestamp: Date.now(),
            })
            resetTransientState()
            avatarStatus.value = 'idle'
            break
          }

          // The engine relays the Baidu H5's synthesized PCM16 chunks so the
          // page can feed them back into the iframe's audio input.
          case 'baidu_xiling_audio': {
            baiduXilingAudioHandler?.({
              requestId: readString(data.request_id),
              audio: typeof data.audio === 'string' ? data.audio : '',
              first: !!data.first,
              last: !!data.last,
              turnSeq: Number(data.turn_seq ?? 0),
            })
            break
          }

          case 'avatar_status': {
            avatarStatus.value = data.status
            if (data.status === 'idle') {
              resetTransientState()
            }
            break
          }

          default:
            console.warn('Unknown message type:', data.type)
        }
      }
    })
  }

  function sendText(text: string) {
    const trimmed = text.trim()
    if (!trimmed) return

    const sid = sessionId()
    const payload = JSON.stringify({ type: 'text_input', text: trimmed })
    let sentViaWS = false

    if (ws.value && ws.value.readyState === WebSocket.OPEN) {
      try {
        ws.value.send(payload)
        sentViaWS = true
      } catch (err) {
        console.error('[useChat] WS send failed, fallback to HTTP:', err)
      }
    }

    if (!sentViaWS) {
      if (!sid) {
        console.error('[useChat] Cannot send text: missing session id')
        messages.value.push({
          role: 'system',
          content: translate('chat.sendFailedNoSession'),
          timestamp: Date.now(),
        })
        return
      }
      void sendMessage(sid, trimmed).catch((err) => {
        console.error('[useChat] HTTP fallback send failed:', err)
        messages.value.push({
          role: 'system',
          content: translate('chat.sendFailedNetwork'),
          timestamp: Date.now(),
        })
      })
    }

    messages.value.push({
      role: 'user',
      content: trimmed,
      timestamp: Date.now(),
    })
  }

  function interrupt() {
    if (!ws.value || ws.value.readyState !== WebSocket.OPEN) return
    ws.value.send(JSON.stringify({ type: 'interrupt' }))
  }

  function disconnect() {
    ws.value?.close()
    ws.value = null
    isConnected.value = false
    resetTransientState()
  }

  return {
    messages,
    currentTranscript,
    currentLLMResponse,
    kbSearching,
    avatarStatus,
    isConnected,
    connect,
    sendText,
    interrupt,
    disconnect,
    registerBaiduXilingAudioHandler,
    sendWSMessage,
  }
}
