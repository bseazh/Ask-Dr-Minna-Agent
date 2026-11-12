// Single-use, tab-local credentials. Never persist RTC tokens in storage or URLs.
let pending: { sessionId: string; raw: string } | undefined
export function setAliyunHandoff(sessionId: string, raw: string) { pending = { sessionId, raw } }
export function takeAliyunHandoff(sessionId: string): string {
  const value = pending
  pending = undefined
  return value?.sessionId === sessionId ? value.raw : ''
}
