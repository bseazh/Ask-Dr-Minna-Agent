import { expect, test } from '@playwright/test'
import fs from 'node:fs'
import path from 'node:path'
import { BUSINESS, createConsentedParent, setParentToken } from './helpers'

// Wave 6 acceptance: the real 27MB HEVC sample flows admin UI-API -> storage ->
// parent catalog -> an actually-playing <video>. Bundled chromium cannot decode
// HEVC, so this file runs on system Chrome (declared at file scope: a
// describe-level test.use would force a new worker).
const REAL_MP4 = '/Users/haizhao/project/minna/000-Assets/sample-videos/sample_video_1.mp4'
const UPLOAD_TITLE_ZH = '正面管教示范课'
const OUT_DIR = path.resolve(new URL('.', import.meta.url).pathname, '../../../docs/reports/screenshots')
const EVIDENCE_DIR = '/tmp/wave6_evidence'

test.use({ channel: 'chrome' })

test('admin uploads real sample_video_1.mp4 and parent plays it with a seekable timeline', async ({
  page,
  request,
}) => {
  test.skip(!fs.existsSync(REAL_MP4), 'sample asset missing on this machine')

  // 1) admin password login (the Wave 6 dual-mode backoffice entry)
  const login = await request.post(`${BUSINESS}/auth/password/login`, {
    data: { account: 'admin', password: 'MinnaAdmin2026!' },
  })
  expect(login.ok(), 'admin password login').toBeTruthy()
  const { access_token: adminToken } = (await login.json()) as { access_token: string }

  // 2) the real 27MB multipart upload through the endpoint the admin UI calls
  const buffer = fs.readFileSync(REAL_MP4)
  const up = await request.post(`${BUSINESS}/admin/catalog/videos/upload`, {
    headers: { Authorization: `Bearer ${adminToken}` },
    multipart: {
      file: { name: 'sample_video_1.mp4', mimeType: 'video/mp4', buffer },
      category_code: 'emotion_behavior',
      title_zh: UPLOAD_TITLE_ZH,
      title_en: 'Positive Discipline Demo',
      duration_sec: '142',
    },
  })
  expect(up.ok(), 'real MP4 upload').toBeTruthy()
  const upBody = (await up.json()) as {
    bytes: number
    item: { id: string }
    play_url: string
  }
  expect(upBody.bytes).toBe(fs.statSync(REAL_MP4).size)
  fs.mkdirSync(EVIDENCE_DIR, { recursive: true })
  fs.writeFileSync(
    `${EVIDENCE_DIR}/09_playwright_upload.json`,
    JSON.stringify({ status: up.status(), bytes: upBody.bytes, item: upBody.item, play_url: upBody.play_url }, null, 2),
  )

  // ranged streaming stays intact: the signed media endpoint answers 206.
  // play_url is the backend-native /api/v1/... path; browser traffic reaches it
  // through the /business-api vite proxy.
  const probe = await request.get(`/business-api${upBody.play_url}`, {
    headers: { Range: 'bytes=0-1023' },
  })
  expect(probe.status(), 'HTTP 206 partial content').toBe(206)
  fs.writeFileSync(`${EVIDENCE_DIR}/11_media_206_status.txt`, String(probe.status()))

  // 3) a consented parent finds the fresh item and actually plays it
  const { token } = await createConsentedParent(request)
  await setParentToken(page, token)
  await page.goto('/parent/library?category=emotion_behavior')
  const row = page.locator('.course-card', { hasText: UPLOAD_TITLE_ZH }).first()
  await expect(row).toBeVisible({ timeout: 15_000 })
  await row.click()

  const video = page.locator('video.theater-player').first()
  await expect(video).toBeVisible({ timeout: 15_000 })
  // metadata parsed -> duration known -> the seek bar is real, not a stub
  await page.waitForFunction(
    () => {
      const v = document.querySelector('video')
      return !!v && v.readyState >= 1 && Number.isFinite(v.duration) && v.duration > 0
    },
    null,
    { timeout: 30_000 },
  )
  await video.evaluate(el => {
    el.muted = true
    void el.play()
  })
  await page.waitForTimeout(1500)
  const progress = await video.evaluate(el => ({
    currentTime: el.currentTime,
    duration: el.duration,
    paused: el.paused,
  }))
  expect(progress.duration).toBeGreaterThan(0)
  expect(progress.paused, 'video actually advancing').toBeFalsy()
  fs.writeFileSync(`${EVIDENCE_DIR}/10_playback_state.json`, JSON.stringify(progress, null, 2))

  fs.mkdirSync(OUT_DIR, { recursive: true })
  await page.screenshot({ path: `${OUT_DIR}/w6_parent_playback_progress.png` })
})
