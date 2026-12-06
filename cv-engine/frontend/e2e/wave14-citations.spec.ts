import fs from 'node:fs'
import os from 'node:os'
import { expect, test } from '@playwright/test'
import { createConsentedParent, cleanupParent, setParentToken } from './helpers'
import {
  buildHistoryWindow,
  containsEmoji,
  containsTechnicalLeak,
  parseEngineKnowledgeEvent,
  parseSseKnowledgeMeta,
  sanitizeCitations,
} from '../src/services/knowledge'

// Wave 14 (Spec 18 FE-3): the knowledge-citation surface.
//
// Two layers of locks:
//  1. Pure-function contract tests (always on): the shared knowledge module
//     must normalise the brain's `minna_meta` SSE frames and the engine's
//     `kb_status` / `citations` WS events, drop every leaky field, and build
//     the multi-round history window.
//  2. UI flows (only under WAVE14_SSE_STUB=1 with e2e/wave14-sse-proxy.mjs
//     in front of the 18118 backend): searching hint -> streaming bubble ->
//     folded citation pill -> expanded card, plus the Spec 18 red lines — a
//     full page with zero `viking://`, zero `.md`, zero emoji, zero L2 jargon,
//     and round 2's short follow-up carrying the `history` array.
//
// The scripted lane is the FE-first contract (same pattern as the Wave 12
// session-mint gate); the real-backend regression runs without the stub env.

const CAPTURE_FILE = `${os.tmpdir()}/wave14_chat_bodies.json`

const Q1 = '孩子写作业发脾气怎么办？'
const Q2 = '那还是不听怎么办'
const A1 = '先蹲下来，和孩子一起把情绪说出来。'
const A2 = '先连心再教路：用温和陪伴帮孩子降回思考区。'
const Q_VOICE = '孩子早上不肯起床怎么办？'

const CLEAN_DR = {
  title: '《先连心，再教路》',
  section: '情绪像水：先疏导，再引流',
  excerpt: '情绪像水一样需要疏导而不是堵住，先看清孩子处在红灯还是黄灯状态，再用温和陪伴帮他降回思考区。',
  depth: 'L2',
  is_dr_minna: true,
}

const LEAKY = {
  title: 'viking://resources/parenting-books/Dr-Minna-Library_ch04.md',
  section: 'Dr-Minna-Library_ch04_v0.2',
  excerpt: 'read parenting-books-emotions.md for details',
  depth: 'L2',
  is_dr_minna: true,
}

const CLEAN_LIB = {
  title: '《正面管教》',
  section: '先连接，再纠正',
  excerpt: '孩子感觉更好，才能做得更好；先连接情感，再引导行为。',
  depth: 'L1',
}

// ---------------------------------------------------------------------------
// Layer 1: pure-function wire-contract locks (no backend, always run).
// ---------------------------------------------------------------------------

test('minna_meta SSE frames map to meta and never become reply text', () => {
  // Bare brain frame: data: {"minna_meta": {...}}
  const searching = parseSseKnowledgeMeta({ minna_meta: { stage: 'searching', label: '正在查阅周博士资料…' } })
  expect(searching?.stage).toBe('searching')
  expect(searching?.label).toBe('正在查阅周博士资料…')

  // Relay shape: minna_meta nested inside an OpenAI-style chunk.
  const nested = parseSseKnowledgeMeta({
    choices: [{ delta: { minna_meta: { stage: 'citations', latency_ms: 380, citations: [CLEAN_DR] } } }],
  })
  expect(nested?.stage).toBe('citations')
  expect(nested?.latency_ms).toBe(380)
  expect(nested?.citations).toHaveLength(1)
  expect(nested?.citations[0].is_dr_minna).toBe(true)

  // Unknown stage / plain content chunks resolve to null (stays reply text).
  expect(parseSseKnowledgeMeta({ minna_meta: { stage: 'warmup' } })).toBeNull()
  expect(parseSseKnowledgeMeta({ choices: [{ delta: { content: '正文' } }] })).toBeNull()
  expect(parseSseKnowledgeMeta('plain string')).toBeNull()
})

test('engine kb_status/citations events map cleanly and never touch subtitles', () => {
  const searching = parseEngineKnowledgeEvent({ type: 'kb_status', stage: 'searching', label: '正在查阅周博士资料…' })
  expect(searching).toEqual({ kind: 'kb_status', stage: 'searching', label: '正在查阅周博士资料…', citations: [] })

  const cites = parseEngineKnowledgeEvent({ type: 'citations', citations: [LEAKY, CLEAN_DR] })
  expect(cites?.kind).toBe('citations')
  expect(cites?.stage).toBe('citations')
  expect(cites?.citations).toHaveLength(1) // the leaky entry is dropped

  // Transcript-shaped frames stay transcript-shaped (null here).
  expect(parseEngineKnowledgeEvent({ type: 'transcript', text: 'viking://x.md' })).toBeNull()
  expect(parseEngineKnowledgeEvent({ type: 'avatar_status', status: 'speaking' })).toBeNull()

  // A leaky label is rejected, not rendered.
  expect(parseEngineKnowledgeEvent({ type: 'kb_status', label: 'see dr-minna-library-x.md' })?.label).toBe('')
})

test('sanitizer drops slugs, md files and emoji before anything renders', () => {
  // Fully leaky entries vanish outright.
  expect(sanitizeCitations([LEAKY])).toHaveLength(0)
  expect(sanitizeCitations('not-an-array')).toHaveLength(0)

  // Emoji are stripped from a clean title; the slug-leaking excerpt is dropped
  // instead of mangled (fail closed on the red line).
  const dirty = sanitizeCitations([
    { title: '《先连心，再教路》😊', excerpt: 'cross-multi-word-hyphen-slug-leak and **bold**', depth: 'L2' },
  ])
  expect(dirty).toHaveLength(1)
  expect(dirty[0].title).toBe('《先连心，再教路》')
  expect(dirty[0].excerpt).toBeUndefined()
  expect(containsEmoji(dirty[0].title)).toBe(false)

  expect(containsTechnicalLeak('viking://resources/x.md')).toBe(true)
  expect(containsTechnicalLeak('《先连心，再教路》')).toBe(false)
})

test('history window keeps the last 4 completed turns and caps 500 chars', () => {
  const history = buildHistoryWindow([
    { role: 'parent', content: '一' },
    { role: 'minna', content: '二' },
    { role: 'parent', content: '三' },
    { role: 'minna', content: '四' },
    { role: 'parent', content: '五' },
    { role: 'minna', content: '  ' }, // empty replies never ride along
  ])
  expect(history).toHaveLength(4)
  expect(history[0]).toEqual({ role: 'assistant', content: '二' })
  expect(history[1]).toEqual({ role: 'user', content: '三' })
  expect(history[2]).toEqual({ role: 'assistant', content: '四' })
  expect(history[3]).toEqual({ role: 'user', content: '五' })

  const capped = buildHistoryWindow([{ role: 'minna', content: '啊'.repeat(600) }])
  expect(capped[0].content).toHaveLength(500)
})

// ---------------------------------------------------------------------------
// Layer 2: scripted-UI flows — run against e2e/wave14-sse-proxy.mjs
// (WAVE14_SSE_STUB=1); skipped in the plain-regression pass.
// ---------------------------------------------------------------------------

const stubMode = process.env.WAVE14_SSE_STUB === '1'

test('text chat: searching hint, folded pill, expandable card, zero leakage, history on round 2', async ({ page, request }) => {
  test.skip(!stubMode, 'needs e2e/wave14-sse-proxy.mjs (WAVE14_SSE_STUB=1)')
  const { token } = await createConsentedParent(request)
  await setParentToken(page, token)
  fs.rmSync(CAPTURE_FILE, { force: true })

  await page.goto('/parent/chat')
  await expect(page.getByText('文字问答免费，不扣减面对面分钟。')).toBeVisible()

  // Round 1: the searching hint appears at the pending reply slot, then the
  // first streamed word swaps it for the flowing bubble.
  await page.locator('textarea').fill(Q1)
  await page.locator('button[type=submit]').click()
  await expect(page.getByTestId('kb-searching')).toBeVisible({ timeout: 10_000 })
  const reply = page.locator('.chat-bubble--doctor').last()
  await expect(reply).toContainText(A1, { timeout: 15_000 })

  // The pill folds under the reply; the leaky entry is silently dropped, so
  // the count only covers the two clean references.
  const pill = page.getByTestId('citation-pill')
  await expect(pill).toContainText('周博士理念 · 参考 2 处', { timeout: 10_000 })
  await expect(page.getByTestId('citation-panel')).toHaveCount(0)

  // Expand: Chinese book titles, section themes, excerpts, plain-language
  // badges — and none of the technical values.
  await pill.click()
  const panel = page.getByTestId('citation-panel')
  await expect(panel).toBeVisible()
  await expect(panel).toContainText('《先连心，再教路》')
  await expect(panel).toContainText('情绪像水：先疏导，再引流')
  await expect(panel).toContainText('红灯还是黄灯')
  await expect(panel).toContainText('深度原文')
  await expect(panel).toContainText('《正面管教》')
  await expect(panel).toContainText('概览')
  await expect(panel).not.toContainText('viking://')
  await expect(panel).not.toContainText('.md')
  await expect(panel).not.toContainText('L2')
  await expect(page.locator('.citation-chevron--open')).toHaveCount(1)

  // Round 2: a short follow-up must ride the recent history.
  await page.locator('textarea').fill(Q2)
  await page.locator('button[type=submit]').click()
  await expect(page.locator('.chat-bubble--doctor').last()).toContainText(A2, { timeout: 15_000 })
  await expect(page.getByTestId('citation-pill').nth(1)).toContainText('育儿资料库 · 参考 1 处')

  // Spec 18 red lines on the WHOLE page: no raw URIs, no filenames, no
  // depth jargon, no emoji anywhere.
  const bodyText = await page.locator('body').innerText()
  expect(bodyText).not.toContain('viking://')
  expect(bodyText).not.toContain('.md')
  expect(bodyText).not.toContain('L2')
  expect(containsEmoji(bodyText)).toBe(false)

  // Wave 14 BE-2 contract: round 1 sends no history, round 2 sends the last
  // completed turns (never the current message itself).
  const bodies = fs.readFileSync(CAPTURE_FILE, 'utf8')
    .trim()
    .split('\n')
    .map(line => JSON.parse(line) as Record<string, unknown>)
  expect(bodies).toHaveLength(2)
  expect(bodies[0].message).toBe(Q1)
  expect(bodies[0].history).toBeUndefined()
  expect(bodies[1].message).toBe(Q2)
  const history = bodies[1].history as Array<{ role: string; content: string }>
  expect(Array.isArray(history)).toBeTruthy()
  expect(history).toHaveLength(2)
  expect(history[0]).toEqual({ role: 'user', content: Q1 })
  expect(history[1].role).toBe('assistant')
  expect(history[1].content).toBe(A1)
  expect(JSON.stringify(history)).not.toContain(Q2)

  fs.rmSync(CAPTURE_FILE, { force: true })
  await cleanupParent(request, token)
})

test('voice page typed path: searching hint and citation pill in the transcript log', async ({ page, request }) => {
  test.skip(!stubMode, 'needs e2e/wave14-sse-proxy.mjs (WAVE14_SSE_STUB=1)')
  const { token } = await createConsentedParent(request)
  await setParentToken(page, token)

  // Real admit on the dedicated backend; only the /chat/text lane is scripted.
  await page.goto('/parent/voice')
  await expect(page.getByTestId('voice-mic')).toBeEnabled({ timeout: 20_000 })

  await page.locator('.voice-form textarea').fill(Q_VOICE)
  await page.locator('.voice-form button[type=submit]').click()
  await expect(page.getByTestId('kb-searching')).toBeVisible({ timeout: 10_000 })

  const pill = page.getByTestId('citation-pill')
  await expect(pill).toContainText('育儿资料库 · 参考 1 处', { timeout: 15_000 })
  await pill.click()
  const panel = page.getByTestId('citation-panel')
  await expect(panel).toBeVisible()
  await expect(panel).toContainText('《如何说孩子才会听，怎么听孩子才肯说》')
  await expect(panel).toContainText('起床的仪式感')
  await expect(panel).toContainText('概览')

  const bodyText = await page.locator('body').innerText()
  expect(bodyText).not.toContain('viking://')
  expect(bodyText).not.toContain('.md')
  expect(bodyText).not.toContain('L2')
  expect(containsEmoji(bodyText)).toBe(false)

  await cleanupParent(request, token)
})
