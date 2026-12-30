import { beforeEach, describe, expect, it } from 'vitest'
import {
  buildSessionLaunchState,
  clearCallTranscriptSummary,
  clearSessionLaunchState,
  loadCallTranscriptSummary,
  loadSessionLaunchState,
  saveCallTranscriptSummary,
  saveSessionLaunchState,
  type SessionLaunchState,
} from '../../src/utils/sessionLaunchState'
import type { CreateSessionResponse } from '../../src/services/api'

const baseResponse: CreateSessionResponse = {
  session_id: 's-9',
  mode: 'standard',
  streaming_mode: 'livekit',
  avatar_enabled: true,
  idle_strategy: 'cached_video',
  audio_input: { enabled: true },
  baidu_xiling: {
    iframe_url: 'https://h5.example.com/r',
    origin: 'https://h5.example.com',
    figure_id: 'fig-1',
    width: 1280,
    height: 720,
    audio_sample_rate: 16000,
    audio_max_pcm_bytes: 262144,
  },
  livekit_url: 'wss://example/livekit',
  livekit_token: 'tok',
  warnings: [],
}

beforeEach(() => {
  window.sessionStorage.clear()
})

describe('buildSessionLaunchState', () => {
  it('keeps the standard mode and normalizes the return path', () => {
    const state = buildSessionLaunchState(baseResponse, 'char-1', 'standard', '/parent', ' conv-1 ')
    expect(state.mode).toBe('standard')
    expect(state.character_id).toBe('char-1')
    expect(state.return_path).toBe('/parent')
    expect(state.conversation_id).toBe('conv-1')
    expect(state.baidu_xiling?.figure_id).toBe('fig-1')
    expect(state.audio_input).toEqual({ enabled: true })
  })

  it('the retired omni mode falls back and unsafe return paths are dropped', () => {
    // After the 2026-12 cleanup the engine only accepts "standard"; a legacy
    // stored "omni" must not survive normalization.
    const state = buildSessionLaunchState({ ...baseResponse, mode: 'omni' as never }, 'c', 'standard', '//evil.example')
    expect(state.mode).toBe('standard')
    expect(state.return_path).toBeUndefined()
  })

  it('retired response fields (anam / idle_video / visual_input) are not carried', () => {
    const legacy = {
      ...baseResponse,
      anam: { avatar_id: 'a' },
      idle_video_url: 'https://x/v.mp4',
      visual_input: { enabled: true },
    } as CreateSessionResponse & Record<string, unknown>
    const state = buildSessionLaunchState(legacy, 'c', 'standard')
    expect('anam' in state).toBe(false)
    expect('idle_video_url' in state).toBe(false)
    expect('visual_input' in state).toBe(false)
  })
})

describe('save / load / clear round-trip', () => {
  it('restores the same state including the conversation id', () => {
    const state = buildSessionLaunchState(baseResponse, 'char-1', 'standard', '/parent/voice', 'conv-77')
    saveSessionLaunchState(state)
    const loaded = loadSessionLaunchState('s-9')
    expect(loaded).toEqual(state)
    expect(loaded?.conversation_id).toBe('conv-77')
    clearSessionLaunchState('s-9')
    expect(loadSessionLaunchState('s-9')).toBeNull()
  })

  it('rejects a stored state whose session id does not match', () => {
    const state: SessionLaunchState = buildSessionLaunchState(baseResponse, 'c', 'standard')
    saveSessionLaunchState(state)
    expect(loadSessionLaunchState('other-session')).toBeNull()
    expect(loadSessionLaunchState('')).toBeNull()
  })

  it('a stored legacy payload without retired fields still loads', () => {
    saveSessionLaunchState(buildSessionLaunchState(baseResponse, 'c', 'standard'))
    const raw = window.sessionStorage.getItem('cyberverse.session.launch.s-9')!
    const legacy = JSON.parse(raw) as Record<string, unknown>
    legacy.anam = { avatar_id: 'old' }
    legacy.idle_video_url = 'https://x/v.mp4'
    window.sessionStorage.setItem('cyberverse.session.launch.s-9', JSON.stringify(legacy))
    const loaded = loadSessionLaunchState('s-9')
    expect(loaded?.livekit_token).toBe('tok')
    expect('anam' in (loaded as unknown as Record<string, unknown>)).toBe(false)
  })

  it('preserves avatar_provider across save / load round-trip', () => {
    const state = buildSessionLaunchState(
      { ...baseResponse, avatar_provider: 'anam_sfu' },
      'char-1',
      'standard',
    )
    saveSessionLaunchState(state)
    const loaded = loadSessionLaunchState('s-9')
    expect(loaded?.avatar_provider).toBe('anam_sfu')
  })

  it('stashes and clears call transcript summary for post-call recommendations', () => {
    saveCallTranscriptSummary('s-adhd', '家长: 孩子有 ADHD 注意力不集中怎么办？\nDr Minna: 我很理解你的担心。')
    expect(loadCallTranscriptSummary('s-adhd')).toContain('ADHD')
    clearCallTranscriptSummary('s-adhd')
    expect(loadCallTranscriptSummary('s-adhd')).toBe('')
  })
})
