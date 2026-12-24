// WP5 (O7 + captions): citation surface and the call-page captions toggle.
//
// Text channel: the /chat/text SSE stream is intercepted with Playwright's
// route API — one reply carries the brain's minna_meta frames (searching +
// citations), the follow-up carries none. The pill must appear only on the
// cited reply and the reply text must never name the book (red line).
//
// Call page: the captions toggle defaults ON since the B4 immersive restyle
// (the reference stage shows the caption bubble by default); the pill hides
// the bubble and swaps the log for the off note when the parent turns it off.
import { expect, test } from '@playwright/test'
import { createConsentedParent, setParentToken } from './helpers'

test.use({ locale: 'zh-CN' })

/** SSE body: searching meta -> citations meta -> two text chunks -> [DONE]. */
function citedSse(reply: string): string {
  const frame = (payload: unknown) => `data: ${JSON.stringify(payload)}\n\n`
  return (
    frame({ minna_meta: { stage: 'searching', label: '正在查阅周博士资料…' } })
    + frame({
      minna_meta: {
        stage: 'citations',
        latency_ms: 200,
        citations: [
          {
            title: '《先连心，再教路》',
            section: '第三章',
            excerpt: '先处理情绪，再处理事情。',
            depth: 'L1',
            is_dr_minna: true,
          },
        ],
      },
    })
    + frame({ choices: [{ delta: { content: reply.slice(0, Math.ceil(reply.length / 2)) } }] })
    + frame({ choices: [{ delta: { content: reply.slice(Math.ceil(reply.length / 2)) } }] })
    + 'data: [DONE]\n\n'
  )
}

const PLAIN_SSE = 'data: {"choices":[{"delta":{"content":"好的，慢慢来。"}}]}\n\ndata: [DONE]\n\n'

test('text page shows the citation pill only for the cited reply', async ({
  page,
  request,
}) => {
  const { token } = await createConsentedParent(request)
  await setParentToken(page, token)

  let callCount = 0
  await page.route('**/chat/text', async (route) => {
    callCount += 1
    const body = callCount === 1
      ? citedSse('先看见孩子的情绪，再谈方法。')
      : PLAIN_SSE
    await route.fulfill({
      status: 200,
      headers: { 'Content-Type': 'text/event-stream' },
      body,
    })
  })

  await page.goto('/parent/chat')
  await expect(page.locator('.chat-page')).toBeVisible()

  // Turn 1: cited reply -> pill visible, searching line settled, no book name
  // leaks into the reply bubble (red line: the answer never cites titles).
  await page.locator('textarea').fill('孩子发脾气怎么办')
  await page.locator('button[type=submit]').click()
  const reply1 = page.locator('.chat-bubble--doctor').last()
  await expect(reply1).toContainText('先看见孩子的情绪', { timeout: 15_000 })
  await expect(page.getByTestId('citation-pill')).toBeVisible()
  await expect(page.getByTestId('kb-searching')).toHaveCount(0)
  await expect(reply1).not.toContainText('先连心')

  // Turn 2: uncited reply -> no NEW pill. The existing pill stays with its
  // own reply; the new bubble must not grow one.
  const pillCountAfterTurn1 = await page.getByTestId('citation-pill').count()
  await page.locator('textarea').fill('那早上上学磨蹭呢')
  await page.locator('button[type=submit]').click()
  const reply2 = page.locator('.chat-bubble--doctor').last()
  await expect(reply2).toContainText('好的，慢慢来。', { timeout: 15_000 })
  await expect(page.getByTestId('citation-pill')).toHaveCount(pillCountAfterTurn1)
})

test('call page captions default on with the reference bubble; toggle hides them', async ({
  page,
  request,
}) => {
  const { token } = await createConsentedParent(request)
  await setParentToken(page, token)

  // Same synthesized launch state as wave10: layout is the assertion.
  const sessionId = `w16-captions-${Date.now()}`
  const launchState = {
    session_id: sessionId,
    character_id: 'char_w16_e2e',
    mode: 'standard',
    streaming_mode: 'direct',
    return_path: '/parent',
    avatar_enabled: true,
    idle_strategy: 'cached_video',
    baidu_xiling: {
      iframe_url: 'about:blank',
      origin: 'https://h5.xiling.baidu.com',
      figure_id: 'fig_e2e_layout',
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
  await expect(page.getByTestId('avatar-call-page')).toBeVisible()

  // Default ON (B4 immersive, matching the reference stage): the caption
  // bubble shows the approved idle copy and the pill reads 隐藏字幕.
  const toggle = page.getByTestId('avatar-call-captions')
  const bubble = page.getByTestId('avatar-call-caption')
  await expect(toggle).toBeVisible()
  await expect(toggle).toContainText('隐藏字幕')
  await expect(toggle).toHaveAttribute('aria-pressed', 'true')
  await expect(bubble).toContainText('我还在听，你可以接着说。')

  // Opening the conversation overlay reveals the (empty) log — captions on.
  await page.getByTestId('avatar-call-chat-toggle').click()
  await expect(page.getByTestId('avatar-call-chat')).toContainText('对话开始后会显示在这里')

  // Turning captions off hides the bubble, flips the label, and the log
  // shows the off note instead of any bubbles.
  await toggle.click()
  await expect(toggle).toContainText('显示字幕')
  await expect(toggle).toHaveAttribute('aria-pressed', 'false')
  await expect(bubble).toHaveCount(0)
  await expect(page.getByTestId('avatar-call-chat')).toContainText('字幕已关闭')
  await expect(page.locator('.chat-log .bubble')).toHaveCount(0)
})
