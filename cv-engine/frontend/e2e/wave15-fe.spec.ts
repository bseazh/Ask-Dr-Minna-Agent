import fs from 'node:fs'
import os from 'node:os'
import { expect, test, type Page } from '@playwright/test'
import { cleanupParent, createConsentedParent, setParentToken } from './helpers'
import { containsEmoji } from '../src/services/knowledge'

// Wave 15 (Spec 19 FE-3): parent-surface locks.
//
// Layer 1 (always on, real 18118 backend): the five core pages at both
// 390x844 and 1440x900 keep the hard layout bar — zero horizontal page
// overflow, zero emoji, zero Wave 14 citation leftovers, the sticky header
// never covers the in-page language switcher, and the text-chat input row
// stays inside the viewport next to the sticky header (the old 100vh shell
// pushed it below the fold).
//
// Layer 2 (WAVE15_SM_STUB=1 with e2e/wave15-state-machine-proxy.mjs): the
// text channel rides one stable `session_id` on every turn and the scripted
// 4-stage state machine answers 3 empathy rounds before the discovery
// question — the FE-first contract for the shared backend state machine
// (BE-4 lands on wave15-be).

const CAPTURE_FILE = `${os.tmpdir()}/wave15_chat_bodies.json`

const stubMode = process.env.WAVE15_SM_STUB === '1'

const VIEWPORTS = [
  { name: 'm390', width: 390, height: 844 },
  { name: 'pc1440', width: 1440, height: 900 },
] as const

// /parent/avatar itself has no route; the avatar call stage is the dynamic
// /parent/avatar-call/:id (an invalid id renders its not-ready card, which
// is exactly the layout surface we audit here).
const PAGES = [
  { name: 'home', path: '/parent' },
  { name: 'voice', path: '/parent/voice' },
  { name: 'chat', path: '/parent/chat' },
  { name: 'avatar', path: '/parent/avatar-call/wave15-probe' },
  { name: 'library', path: '/parent/library' },
] as const

const WIDE_BAN_WORDS = ['查阅', '参考 1 处', '参考 2 处', '周博士理念 · 参考']

async function pageLayoutMetrics(page: Page) {
  return page.evaluate(() => {
    const doc = document.documentElement
    const overflow = Math.max(doc.scrollWidth, document.body.scrollWidth) - doc.clientWidth
    const text = document.body.innerText
    return {
      overflowPx: overflow,
      bodyText: text,
      hasEmoji: /[\p{Extended_Pictographic}\u{FE0F}\u{200D}\u{20E3}]/u.test(text),
    }
  })
}

test.describe('Wave 15 layout bar: five pages x two viewports', () => {
  for (const viewport of VIEWPORTS) {
    for (const target of PAGES) {
      test(`${target.name} @ ${viewport.name}: no horizontal overflow, no occlusion, no idle citation surface, no emoji`, async ({ page, request }) => {
        const { token } = await createConsentedParent(request)
        await setParentToken(page, token)
        await page.setViewportSize({ width: viewport.width, height: viewport.height })

        await page.goto(target.path)
        await expect(page.locator('.ph-root')).toBeVisible()
        await page.waitForLoadState('networkidle')
        await page.waitForTimeout(400)

        const { overflowPx, bodyText, hasEmoji } = await pageLayoutMetrics(page)

        // Hard bar 1: no page-level horizontal overflow.
        expect(overflowPx, `${target.path} scrollWidth must not exceed clientWidth`).toBeLessThanOrEqual(0)

        // Hard bar 2 (WP5): with no exchange yet there is nothing to cite —
        // the citation surface stays hidden until a reply carries citations.
        await expect(page.getByTestId('citation-pill')).toHaveCount(0)
        await expect(page.getByTestId('kb-searching')).toHaveCount(0)
        for (const banned of WIDE_BAN_WORDS) {
          expect(bodyText, `${target.path} must not render "${banned}"`).not.toContain(banned)
        }

        // Hard bar 3: no emoji anywhere (global red line).
        expect(hasEmoji, `${target.path} must not render emoji`).toBe(false)

        // Hard bar 4: the sticky header stays above page content — the
        // header's own language pills must be hittable at their center point
        // on wide screens (the Wave 14 regression had them covered).
        if (viewport.name === 'pc1440') {
          const langs = page.locator('.ph-langs')
          await expect(langs).toBeVisible()
          const box = await langs.boundingBox()
          expect(box).not.toBeNull()
          const hittable = await page.evaluate(({ x, y }) => {
            const el = document.elementFromPoint(x, y)
            return !!el?.closest('.ph-langs')
          }, { x: box!.x + box!.width / 2, y: box!.y + box!.height / 2 })
          expect(hittable, 'header language pills must not be covered').toBe(true)
        }

        // Hard bar 5 (chat only): the input row and send button stay inside
        // the viewport — the old h-screen shell sank them below the fold on
        // both viewports.
        if (target.name === 'chat') {
          const form = page.locator('.chat-form')
          await expect(form).toBeVisible()
          const formBox = await form.boundingBox()
          expect(formBox).not.toBeNull()
          expect(formBox!.y + formBox!.height).toBeLessThanOrEqual(viewport.height + 1)
          const send = page.locator('.chat-send')
          await expect(send).toBeVisible()
          const sendBox = await send.boundingBox()
          expect(sendBox).not.toBeNull()
          expect(sendBox!.y + sendBox!.height).toBeLessThanOrEqual(viewport.height + 1)
        }

        await cleanupParent(request, token)
      })
    }
  }
})

test.describe('Wave 15 text channel: session pin + scripted state machine', () => {
  test.beforeAll(() => {
    if (stubMode) fs.rmSync(CAPTURE_FILE, { force: true })
  })

  test('four real turns: stable session_id, 3 empathy rounds, discovery on round 4, citations visible under each reply', async ({ page, request }) => {
    test.skip(!stubMode, 'needs e2e/wave15-state-machine-proxy.mjs (WAVE15_SM_STUB=1)')
    const { token } = await createConsentedParent(request)
    await setParentToken(page, token)

    await page.goto('/parent/chat')
    await expect(page.locator('.chat-page')).toBeVisible()

    const worry = '孩子写作业发脾气，我快撑不住了'
    for (let round = 1; round <= 4; round++) {
      const message = round === 1 ? worry : '唉，今天又是因为练琴闹了一场'
      await page.locator('textarea').fill(message)
      await page.locator('button[type=submit]').click()
      const reply = page.locator('.chat-bubble--doctor').last()
      await expect(reply).toContainText(/\S/, { timeout: 15_000 })
      await page.waitForTimeout(600)

      const replyText = (await reply.innerText()).trim()
      if (round <= 3) {
        // Stage 1 empathy: no advice features yet, empathy features present.
        for (const banned of ['建议', '方法', '应该', '可以试']) {
          expect(replyText, `round ${round} must not give advice yet`).not.toContain(banned)
        }
        expect(
          ['辛苦', '不容易', '用心', '着急', '陪着'].some(marker => replyText.includes(marker)),
          `round ${round} must carry empathy language`,
        ).toBe(true)
      } else {
        // Round 4: the discovery question opens stage 2.
        expect(replyText).toContain('几岁')
      }

      // WP5 (O7): the stub emits the Wave 14 meta frames, so EVERY reply must
      // show the citation pill; the transient searching line is gone once the
      // reply settles. The reply text itself never names the book (red line).
      await expect(page.getByTestId('citation-pill').last()).toBeVisible({ timeout: 10_000 })
      await expect(page.getByTestId('kb-searching')).toHaveCount(0)
      expect(replyText).not.toContain('先连心')
    }

    // Wire contract: every turn carries ONE stable uuid session_id.
    const bodies = fs.readFileSync(CAPTURE_FILE, 'utf8')
      .trim()
      .split('\n')
      .map(line => JSON.parse(line) as Record<string, unknown>)
    expect(bodies).toHaveLength(4)
    const ids = bodies.map(body => String(body.session_id ?? ''))
    for (const id of ids) {
      expect(id).toMatch(/^[A-Za-z0-9._-]{1,128}$/)
    }
    expect(new Set(ids).size, 'all four turns share one session_id').toBe(1)

    const bodyText = await page.locator('body').innerText()
    expect(bodyText).not.toContain('查阅')
    expect(containsEmoji(bodyText)).toBe(false)

    fs.rmSync(CAPTURE_FILE, { force: true })
    await cleanupParent(request, token)
  })

  test('a fresh page entry mints a NEW session_id', async ({ page, request }) => {
    test.skip(!stubMode, 'needs e2e/wave15-state-machine-proxy.mjs (WAVE15_SM_STUB=1)')
    const { token } = await createConsentedParent(request)
    await setParentToken(page, token)

    await page.goto('/parent/chat')
    await page.locator('textarea').fill('第一段对话的第一句')
    await page.locator('button[type=submit]').click()
    await expect(page.locator('.chat-bubble--doctor').last()).toContainText(/\S/, { timeout: 15_000 })

    await page.reload()
    await page.locator('textarea').fill('第二段对话的第一句')
    await page.locator('button[type=submit]').click()
    await expect(page.locator('.chat-bubble--doctor').last()).toContainText(/\S/, { timeout: 15_000 })

    const bodies = fs.readFileSync(CAPTURE_FILE, 'utf8')
      .trim()
      .split('\n')
      .map(line => JSON.parse(line) as Record<string, unknown>)
    const ids = bodies.map(body => String(body.session_id ?? ''))
    expect(ids.length).toBeGreaterThanOrEqual(2)
    expect(ids[0]).not.toBe(ids[ids.length - 1])

    fs.rmSync(CAPTURE_FILE, { force: true })
    await cleanupParent(request, token)
  })
})
