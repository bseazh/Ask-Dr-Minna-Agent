import { expect, test, type Page } from '@playwright/test'
import fs from 'node:fs'
import path from 'node:path'
import { BUSINESS, createConsentedParent, ensureUploader, setAdminToken, setParentToken, staffLogin } from './helpers'

// Wave 8 acceptance (Spec 13 track 2): the unified admin upload center.
//  1. a knowledge .txt uploads with the real XHR progress bar and lands the
//     OpenViking badge + extracted preview + inline retrieval probe
//  2. an .mp4 uploads with real byte progress, plays inline, appears in the
//     admin registry and in the parent video library
//  3. an .mp3 calm audio uploads and reaches the parent audio shelf
//     (needs worker-be's POST /admin/catalog/audio/upload)
//  4. a toolbox set (printable PDF + demo MP4) uploads and reaches the parent
//     toolbox (needs worker-be's POST /admin/catalog/toolbox/upload)
//  5. the parent audio/toolbox pages play the seeded rows once the tiny media
//     fixtures sit on the expected storage keys (backend resolves storage keys
//     per request, no restart needed - same trick as wave7 seedMediaFixtures)
// Fixtures are self-contained tiny files generated once with ffmpeg (plus a
// hand-written minimal PDF) and committed under e2e/fixtures/.
const OUT_DIR = path.resolve(new URL('.', import.meta.url).pathname, '../../../docs/reports/screenshots')
const FIXTURE_DIR = path.resolve(new URL('.', import.meta.url).pathname, 'fixtures')
const STORAGE_ROOT = process.env.MINNA_STORAGE_LOCAL_DIR || '/tmp/minna_storage'

test.use({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: 2 })

/** Unique-per-run titles so reruns append rows instead of colliding. */
const RUN = new Date().toISOString().replace(/[-:TZ.]/g, '').slice(8, 14)
const KB_TITLE = `W8 睡前流程指南 ${RUN}`
const VIDEO_TITLE = `W8 情绪示范视频 ${RUN}`
const AUDIO_TITLE = `W8 放松音频 ${RUN}`
const TOOL_TITLE = `W8 视觉时间表 ${RUN}`

/** Install the tiny fixtures onto the seed storage keys (idempotent). */
function seedMediaFixtures(): void {
  fs.mkdirSync(path.join(STORAGE_ROOT, 'catalog', 'videos'), { recursive: true })
  fs.mkdirSync(path.join(STORAGE_ROOT, 'catalog', 'audio'), { recursive: true })
  fs.mkdirSync(path.join(STORAGE_ROOT, 'catalog', 'tools'), { recursive: true })
  fs.copyFileSync(
    path.join(FIXTURE_DIR, 'w8_tiny_video.mp4'),
    path.join(STORAGE_ROOT, 'catalog', 'videos', 'emotion_01.mp4'),
  )
  fs.copyFileSync(
    path.join(FIXTURE_DIR, 'w8_tiny_audio.mp3'),
    path.join(STORAGE_ROOT, 'catalog', 'audio', 'calm_01.mp3'),
  )
  fs.copyFileSync(
    path.join(FIXTURE_DIR, 'w8_tiny_video.mp4'),
    path.join(STORAGE_ROOT, 'catalog', 'tools', 'visual_schedule_demo.mp4'),
  )
  fs.copyFileSync(
    path.join(FIXTURE_DIR, 'w8_tool_printable.pdf'),
    path.join(STORAGE_ROOT, 'catalog', 'tools', 'visual_schedule_printable.pdf'),
  )
}

async function openUploadCenter(page: Page, role: 'uploader' | 'ops' = 'uploader'): Promise<void> {
  const token =
    role === 'uploader' ? await ensureUploader(page.request) : await staffLogin(page.request, role)
  await setAdminToken(page, token)
  await page.goto('/admin/upload')
  // Vite dev-server HMR websocket keeps networkidle from firing; the tab cards
  // are the readiness signal instead.
  await expect(page.getByRole('tab', { name: /全能入库/ })).toBeVisible({ timeout: 20_000 })
}

/** Click a lane's primary action and wait for the real progress bar to park at 100%. */
async function uploadAndWaitProgress(page: Page, scope: Page['locator'], buttonName: RegExp): Promise<void> {
  await scope.getByRole('button', { name: buttonName }).click()
  // The label is driven by xhr.upload.onprogress; tiny fixtures finish fast,
  // but the bar always stays visible parked at 100% once the response lands.
  await expect(page.locator('.progress-label').first()).toHaveText(/100%/, { timeout: 30_000 })
}

/**
 * WP3a review gate: uploads land pending_review and stay invisible to parents
 * until a reviewer decides. The uploader here is the promoted uploader role,
 * so ops (a different staff account) approves through the review queue —
 * exercising the real non-self-review path (wave6 covers the ops self-review
 * exception).
 */
async function approveViaOps(request: Page['request'], title: string): Promise<void> {
  const opsToken = await staffLogin(request, 'ops')
  const queue = await request.get(`${BUSINESS}/admin/catalog/review-queue`, {
    headers: { Authorization: `Bearer ${opsToken}` },
  })
  expect(queue.ok(), 'ops opens the review queue').toBeTruthy()
  const body = (await queue.json()) as { items: Array<{ id: string; title_zh: string }> }
  const row = body.items.find(item => item.title_zh === title)
  expect(row, `pending item ${title} sits in the review queue`).toBeTruthy()
  const review = await request.post(`${BUSINESS}/admin/catalog/items/${row!.id}/review`, {
    headers: { Authorization: `Bearer ${opsToken}`, 'Content-Type': 'application/json' },
    data: { decision: 'approved' },
  })
  expect(review.ok(), `ops approves ${title}`).toBeTruthy()
  const reviewBody = (await review.json()) as { self_review: boolean }
  expect(reviewBody.self_review, 'uploader != reviewer, so no self-review stamp').toBe(false)
}

test('knowledge doc uploads with real progress, shows the OpenViking badge and probes retrieval', async ({
  page,
}) => {
  await openUploadCenter(page)

  // Sidebar entry exists and is the active item.
  await expect(page.locator('.side-nav .nav-item', { hasText: '上传中心' })).toBeVisible()
  await expect(page.locator('.side-nav .nav-item--active')).toHaveText(/上传中心/)

  // Live published badges render on the four lane cards.
  await expect(page.getByRole('tab', { name: /已上线/ }).first()).toContainText(/已上线/)

  const kbPanel = page.getByTestId('kb-panel')
  await kbPanel.locator('.dropzone input[type="file"]').setInputFiles(
    path.join(FIXTURE_DIR, 'w8_knowledge_doc.txt'),
  )
  await kbPanel.getByLabel('标题').fill(KB_TITLE)
  await kbPanel.getByPlaceholder('例如：Dr Minna 官方教学包 2026').fill('E2E 内部测试授权 2026')

  await uploadAndWaitProgress(page, kbPanel, /上传并进入解析/)

  // The OpenViking badge + URI + extracted preview appear right away.
  const badge = page.locator('.ov-line .tag').first()
  await expect(badge).toBeVisible({ timeout: 20_000 })
  const uri = (await page.locator('.ov-uri').textContent()) ?? ''
  // selfhosted viking:// or the degraded local:// fallback - never a TODO stub.
  expect(
    uri.startsWith('viking://') || uri.startsWith('local://') || uri === '—',
    `ov uri: ${uri}`,
  ).toBeTruthy()
  await expect(page.locator('.extract-box')).toBeVisible()

  // Inline retrieval probe against OpenViking.
  await page.getByRole('button', { name: /用这段内容立即试检索/ }).click()
  await page.getByTestId('upload-center-probe-input').fill('孩子半夜哭闹怎么办')
  await page.getByTestId('upload-center-probe-run').click()
  // Either hits or an honest empty result; both render the meta line.
  await expect(page.locator('.probe-box .search-meta')).toBeVisible({ timeout: 20_000 })

  // The registry picks the new version up under the knowledge filter.
  await page.getByTestId('upload-center-shelf-filter').selectOption('knowledge')
  await expect(page.locator('.wb-table .row-title', { hasText: KB_TITLE }).first()).toBeVisible({
    timeout: 20_000,
  })

  fs.mkdirSync(OUT_DIR, { recursive: true })
  await page.screenshot({ path: `${OUT_DIR}/w8_admin_upload_center.png` })
})

test('video uploads with real byte progress and shows up in the admin registry and parent library', async ({
  page,
}) => {
  await openUploadCenter(page)

  await page.getByRole('tab', { name: /仅发育儿视频/ }).click()
  const videoPanel = page.getByTestId('video-panel')
  await videoPanel.locator('.dropzone input[type="file"]').setInputFiles(
    path.join(FIXTURE_DIR, 'w8_tiny_video.mp4'),
  )
  await videoPanel.getByLabel('标题').fill(VIDEO_TITLE)

  await uploadAndWaitProgress(page, videoPanel, /上传并送审/)

  // Inline muted autoplay preview over a signed play-url.
  const preview = videoPanel.locator('video.preview-player')
  await expect(preview).toBeVisible({ timeout: 20_000 })
  const src = await preview.getAttribute('src')
  expect(src, 'signed business-api link').toContain('/business-api/')
  await page.waitForFunction(
    () => {
      const v = document.querySelector('video.preview-player')
      return !!v && v.readyState >= 1 && Number.isFinite(v.duration) && v.duration > 0
    },
    null,
    { timeout: 30_000 },
  )

  // The registry row appears immediately (unified endpoint or degraded view)
  // and still shows the pending-review badge: the shelf lists every review
  // state so uploaders can track their own submissions.
  await page.getByTestId('upload-center-shelf-filter').selectOption('video_library')
  const shelfRow = page.locator('.wb-table tr', { hasText: VIDEO_TITLE }).first()
  await expect(shelfRow).toBeVisible({ timeout: 20_000 })
  await expect(shelfRow.locator('[data-testid^="shelf-review-"]')).toHaveText(/待审核/)

  // Parent-side verification in the same browser profile (admin + parent
  // tokens live in separate localStorage keys). WP3a: the pending upload must
  // NOT reach the parent shelf — only after ops approves it.
  const { token } = await createConsentedParent(page.request)
  await setParentToken(page, token)
  await page.goto('/parent/library')
  await expect(page.locator('.course-card', { hasText: VIDEO_TITLE })).toHaveCount(0, { timeout: 5_000 })
  await approveViaOps(page.request, VIDEO_TITLE)
  await page.goto('/parent/library')
  const row = page.locator('.course-card', { hasText: VIDEO_TITLE }).first()
  await expect(row).toBeVisible({ timeout: 20_000 })
  await row.click()
  await page.waitForFunction(
    () => {
      const v = document.querySelector('video.theater-player')
      return !!v && v.readyState >= 1 && Number.isFinite(v.duration) && v.duration > 0
    },
    null,
    { timeout: 30_000 },
  )
})

test('calm audio uploads and reaches the parent audio shelf', async ({ page }) => {
  await openUploadCenter(page)

  await page.getByRole('tab', { name: /仅发放松音频/ }).click()
  const audioPanel = page.getByTestId('audio-panel')
  await audioPanel.locator('.dropzone input[type="file"]').setInputFiles(
    path.join(FIXTURE_DIR, 'w8_tiny_audio.mp3'),
  )
  await audioPanel.getByLabel('标题').fill(AUDIO_TITLE)

  await uploadAndWaitProgress(page, audioPanel, /上传音频并送审/)
  await expect(audioPanel.locator('audio.preview-audio')).toBeVisible({ timeout: 20_000 })

  // Registry row (pending badge) + parent shelf behind the review gate.
  await page.getByTestId('upload-center-shelf-filter').selectOption('audio_calm')
  const shelfRow = page.locator('.wb-table tr', { hasText: AUDIO_TITLE }).first()
  await expect(shelfRow).toBeVisible({ timeout: 20_000 })
  await expect(shelfRow.locator('[data-testid^="shelf-review-"]')).toHaveText(/待审核/)

  const { token } = await createConsentedParent(page.request)
  await setParentToken(page, token)
  await page.goto('/parent/audio')
  await expect(page.locator('.audio-card', { hasText: AUDIO_TITLE })).toHaveCount(0, { timeout: 5_000 })
  await approveViaOps(page.request, AUDIO_TITLE)
  await page.goto('/parent/audio')
  const card = page.locator('.audio-card', { hasText: AUDIO_TITLE }).first()
  await expect(card).toBeVisible({ timeout: 20_000 })
  await card.locator('.listen-button').click()
  await page.waitForFunction(
    () => {
      const a = document.querySelector('audio.player')
      return !!a && a.readyState >= 1 && Number.isFinite(a.duration) && a.duration > 0
    },
    null,
    { timeout: 30_000 },
  )
})

test('toolbox set uploads printable PDF plus demo video and reaches the parent toolbox', async ({
  page,
}) => {
  await openUploadCenter(page)

  await page.getByRole('tab', { name: /实用工具箱/ }).click()
  const toolPanel = page.getByTestId('toolbox-panel')
  const inputs = toolPanel.locator('.dropzone input[type="file"]')
  await inputs.nth(0).setInputFiles(path.join(FIXTURE_DIR, 'w8_tool_printable.pdf'))
  await inputs.nth(1).setInputFiles(path.join(FIXTURE_DIR, 'w8_tiny_video.mp4'))
  await toolPanel.getByLabel('工具名称').fill(TOOL_TITLE)

  await uploadAndWaitProgress(page, toolPanel, /上传工具并送审/)

  // Demo video plays and the printable PDF exposes a signed link.
  const demo = toolPanel.locator('video.preview-player')
  await expect(demo).toBeVisible({ timeout: 20_000 })
  await page.waitForFunction(
    () => {
      const v = document.querySelector('video.preview-player')
      return !!v && v.readyState >= 1
    },
    null,
    { timeout: 30_000 },
  )
  const pdfLink = toolPanel.locator('a', { hasText: '点开下载 PDF 核验' })
  await expect(pdfLink).toBeVisible()
  expect(await pdfLink.getAttribute('href')).toContain('/business-api/')

  // Registry row (pending badge) + parent toolbox behind the review gate.
  await page.getByTestId('upload-center-shelf-filter').selectOption('toolbox')
  const shelfRow = page.locator('.wb-table tr', { hasText: TOOL_TITLE }).first()
  await expect(shelfRow).toBeVisible({ timeout: 20_000 })
  await expect(shelfRow.locator('[data-testid^="shelf-review-"]')).toHaveText(/待审核/)

  const { token } = await createConsentedParent(page.request)
  await setParentToken(page, token)
  await page.goto('/parent/toolbox')
  await expect(page.locator('.tool-row', { hasText: TOOL_TITLE })).toHaveCount(0, { timeout: 5_000 })
  await approveViaOps(page.request, TOOL_TITLE)
  await page.goto('/parent/toolbox')
  const tool = page.locator('.tool-row', { hasText: TOOL_TITLE }).first()
  await expect(tool).toBeVisible({ timeout: 20_000 })
  await tool.click()
  await expect(page.locator('video.player').first()).toBeVisible({ timeout: 20_000 })
  await page.waitForFunction(
    () => {
      const v = document.querySelector('video.player')
      return !!v && v.readyState >= 1 && Number.isFinite(v.duration) && v.duration > 0
    },
    null,
    { timeout: 30_000 },
  )
  const download = page.locator('.download-button').first()
  await expect(download).toBeVisible()
})

test('parent audio and toolbox shelves play seeded media from the same storage root', async ({
  page,
}) => {
  seedMediaFixtures()
  const { token } = await createConsentedParent(page.request)
  await setParentToken(page, token)

  await page.goto('/parent/audio')
  const audioCard = page.locator('.audio-card', { hasText: '当你觉得自己快撑不下去时' }).first()
  await expect(audioCard).toBeVisible({ timeout: 20_000 })
  await audioCard.locator('.listen-button').click()
  await page.waitForFunction(
    () => {
      const a = document.querySelector('audio.player')
      return !!a && a.readyState >= 1 && Number.isFinite(a.duration) && a.duration > 0
    },
    null,
    { timeout: 30_000 },
  )

  await page.goto('/parent/toolbox')
  const tool = page.locator('.tool-row', { hasText: '视觉时间表' }).first()
  await expect(tool).toBeVisible({ timeout: 20_000 })
  await tool.click()
  await expect(page.locator('video.player').first()).toBeVisible({ timeout: 20_000 })
  await page.waitForFunction(
    () => {
      const v = document.querySelector('video.player')
      return !!v && v.readyState >= 1 && Number.isFinite(v.duration) && v.duration > 0
    },
    null,
    { timeout: 30_000 },
  )
  // The printable PDF download button renders with a signed business-api href.
  const download = page.locator('.download-button').first()
  await expect(download).toBeVisible()
  expect(await download.getAttribute('href')).toContain('/business-api/')
})
