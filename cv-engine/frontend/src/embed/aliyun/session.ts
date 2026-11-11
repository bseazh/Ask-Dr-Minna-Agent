import type { IAvatarInitConfig } from 'lm-avatar-chat-sdk/cloud'

// Accept only the short-lived CreateChatSession response, never cloud AccessKeys.
export function parseSession(raw: string, rootContainer: string): IAvatarInitConfig {
  const body = JSON.parse(raw)
  const data = body?.data ?? body?.body?.data
  const rtc = data?.rtcParams
  if (!data || !rtc || typeof data.sessionId !== 'string') throw new Error('INVALID_SESSION')
  const keys = ['appId', 'channel', 'token', 'clientUserId', 'serverUserId', 'avatarUserId'] as const
  for (const key of keys) {
    if (typeof rtc[key] !== 'string' || !rtc[key].trim() || rtc[key].includes('****')) throw new Error('INVALID_SESSION')
  }
  if (!Number.isFinite(rtc.timestamp) || rtc.timestamp * 1000 <= Date.now()) throw new Error('EXPIRED_SESSION')
  return {
    appId: rtc.appId, channel: rtc.channel, token: rtc.token, timestamp: rtc.timestamp,
    clientUserId: rtc.clientUserId, serverUserId: rtc.serverUserId, avatarUserId: rtc.avatarUserId,
    sessionId: data.sessionId, rootContainer, ignoreAudioInput: true,
  }
}
