// WP6.2d (contract F22 — FR-RT-08 / NFR-C-02): every conversation surface
// carries a persistent AI identity badge. Three channels, one contract —
// text chat, free web voice, and the avatar call stage (which additionally
// shows the「AI 生成」corner tag on the picture itself).
import { expect, test } from '@playwright/test'
import { createConsentedParent, setParentToken } from './helpers'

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

  // Synthesize the launch state CallPrepPage would have stored (same trick
  // as wave10): the layout is the assertion, not the vendor render.
  const sessionId = `ai-badge-${Date.now()}`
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
  await expect(page.getByTestId('avatar-call-page')).toBeVisible({ timeout: 15_000 })
  // top-bar pill says who this is and that it is not the human doctor
  await expect(page.getByTestId('avatar-call-ai-badge')).toBeVisible()
  await expect(page.getByTestId('avatar-call-ai-badge')).toContainText('AI 数字人')
  await expect(page.getByTestId('avatar-call-ai-badge')).toContainText('不是 Dr Minna 本人')
  // the picture itself carries the "AI-generated" corner tag
  await expect(page.getByTestId('avatar-call-ai-tag')).toBeVisible()
  await expect(page.getByTestId('avatar-call-ai-tag')).toContainText('AI 生成')
})
