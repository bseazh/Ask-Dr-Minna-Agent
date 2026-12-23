// WP6.2d (contract F22 — FR-RT-08 / NFR-C-02): every conversation surface
// carries a persistent AI identity badge. Three channels, one contract —
// text chat, free web voice, and the avatar call stage (which additionally
// shows the「AI 生成」corner tag on the picture itself).
import { expect, test, type Page } from '@playwright/test'
import { createConsentedParent, setParentToken } from './helpers'

// Synthesize the launch state CallPrepPage would have stored (same trick
// as wave10): the layout is the assertion, not the vendor render.
async function openAvatarCall(page: Page, sessionId: string): Promise<void> {
  const launchState = {
    session_id: sessionId,
    character_id: 'char_ai_badge_e2e',
    mode: 'standard',
    streaming_mode: 'direct',
    return_path: '/parent',
    avatar_enabled: true,
    idle_strategy: 'cached_video',
    baidu_xiling: {
      iframe_url: 'about:blank',
      origin: 'https://h5.xiling.baidu.com',
      figure_id: 'fig_ai_badge',
      width: 1280,
      height: 720,
      audio_sample_rate: 16000,
      audio_max_pcm_bytes: 262144,
    },
  }
  await page.addInitScript(
    ([key, value]) => window.sessionStorage.setItem(key, value),
    [`cyberverse.session.launch.${sessionId}`, JSON.stringify(launchState)],
  )

  await page.goto(`/parent/avatar-call/${sessionId}`)
}

test('text chat page shows the AI identity badge', async ({ page, request }) => {
  const { token } = await createConsentedParent(request)
  await setParentToken(page, token)
  await page.goto('/parent/chat')
  await expect(page.getByTestId('ai-badge')).toBeVisible({ timeout: 15_000 })
  await expect(page.getByTestId('ai-badge')).toContainText('AI 数字人')
})

test('web voice page shows the AI identity badge', async ({ page, request }) => {
  const { token } = await createConsentedParent(request)
  await setParentToken(page, token)
  await page.goto('/parent/voice')
  await expect(page.getByTestId('ai-badge')).toBeVisible({ timeout: 15_000 })
  await expect(page.getByTestId('ai-badge')).toContainText('AI 数字人')
})

test('avatar call shows the AI badge plus the AI-generated corner tag', async ({ page, request }) => {
  const { token } = await createConsentedParent(request)
  await setParentToken(page, token)

  await openAvatarCall(page, `ai-badge-${Date.now()}`)
  await expect(page.getByTestId('avatar-call-page')).toBeVisible({ timeout: 15_000 })
  // top-bar pill says who this is and that it is not the human doctor
  await expect(page.getByTestId('avatar-call-ai-badge')).toBeVisible()
  await expect(page.getByTestId('avatar-call-ai-badge')).toContainText('AI 数字人')
  await expect(page.getByTestId('avatar-call-ai-badge')).toContainText('不是 Dr Minna 本人')
  // the picture itself carries the "AI-generated" corner tag
  await expect(page.getByTestId('avatar-call-ai-tag')).toBeVisible()
  await expect(page.getByTestId('avatar-call-ai-tag')).toContainText('AI 生成')
})

// F22 trilingual lock: a dropped key renders the key path itself (e.g.
// "parent.aiBadge.label"), so each locale asserts exact copy AND no bare key.
const TRILINGUAL = [
  { storage: 'zh-CN', label: 'AI 数字人', generated: 'AI 生成', note: '不是 Dr Minna 本人' },
  { storage: 'zh-TW', label: 'AI 數位人', generated: 'AI 生成', note: '不是 Dr Minna 本人' },
  { storage: 'en-US', label: 'AI digital human', generated: 'AI-generated', note: 'Not Dr Minna in person' },
] as const
const BARE_KEY = /\b(?:common|locale|parent|admin|chat|u|auth)\.[a-zA-Z][a-zA-Z0-9]*(?:\.[a-zA-Z][a-zA-Z0-9]*)+/

test.describe('AI badge trilingual copy', () => {
  for (const locale of TRILINGUAL) {
    test(`AI badge copy is correct in ${locale.storage} on all three session pages`, async ({ page, request }) => {
      const { token } = await createConsentedParent(request)
      // Set the locale ourselves: setParentToken pins zh-CN.
      await page.addInitScript(([k, v]) => window.localStorage.setItem(k!, v!), ['minna_parent_token', token])
      await page.addInitScript(([k, v]) => window.localStorage.setItem(k!, v!), ['cyberverse.locale', locale.storage])

      for (const path of ['/parent/chat', '/parent/voice']) {
        await page.goto(path)
        const badge = page.getByTestId('ai-badge')
        await expect(badge).toBeVisible({ timeout: 15_000 })
        await expect(badge).toHaveText(locale.label)
        await expect(page.locator('body')).not.toContainText(BARE_KEY)
      }

      await openAvatarCall(page, `ai-badge-${locale.storage}-${Date.now()}`)
      // The two spans render with no whitespace between them (Vue condenses
      // inter-element whitespace), so the exact textContent is the two strings
      // concatenated — no injected space.
      await expect(page.getByTestId('avatar-call-ai-badge')).toHaveText(`${locale.label}${locale.note}`)
      await expect(page.getByTestId('avatar-call-ai-tag')).toHaveText(locale.generated)
      await expect(page.locator('body')).not.toContainText(BARE_KEY)
    })
  }
})
