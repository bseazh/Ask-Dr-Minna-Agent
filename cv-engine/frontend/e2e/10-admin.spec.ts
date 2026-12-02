import { expect, test } from '@playwright/test'
import { BUSINESS, adminLoginApi, cleanupParent, createConsentedParent, randomPhone, setAdminToken, setParentToken } from './helpers'

// Scenario 10a: knowledge upload (uploader) -> review desk (reviewer) publishes
// the version onto the retrieval whitelist.
test('knowledge review desk publishes an uploaded version', async ({ page, request }) => {
  const uploader = randomPhone()
  const uploaderToken = await adminLoginApi(request, uploader, 'uploader')

  // Unique per run: a fixed title left a pending row behind on every run and
  // the second run's review desk locator then hit strict-mode collisions.
  const DOC_TITLE = `E2E 睡前流程指南 ${new Date().toISOString().replace(/[-:TZ.]/g, '').slice(8, 14)}`
  const boundary = 'e2e-boundary'
  const fileBody = [
    `--${boundary}`,
    'Content-Disposition: form-data; name="title"',
    '',
    DOC_TITLE,
    `--${boundary}`,
    'Content-Disposition: form-data; name="asset_type"',
    '',
    'text',
    `--${boundary}`,
    'Content-Disposition: form-data; name="license_source"',
    '',
    'E2E 内部测试授权 2026',
    `--${boundary}`,
    'Content-Disposition: form-data; name="file"; filename="pasted.md"; content-type="text/markdown"',
    '',
    '睡前流程：先刷牙，再讲故事，最后关灯。坚持两周记录变化。',
    `--${boundary}--`,
    '',
  ].join('\r\n')
  const upload = await request.post(`${BUSINESS}/admin/knowledge/upload`, {
    headers: {
      Authorization: `Bearer ${uploaderToken}`,
      'Content-Type': `multipart/form-data; boundary=${boundary}`,
    },
    data: fileBody,
  })
  expect(upload.ok(), `upload -> ${upload.status()}`).toBeTruthy()
  const uploaded = (await upload.json()) as { version_id: string }

  // Inline worker tick until the version leaves parsing.
  let parsed = ''
  for (let i = 0; i < 10; i++) {
    const tick = await request.post(`${BUSINESS}/admin/knowledge/jobs/tick`, {
      headers: { Authorization: `Bearer ${uploaderToken}`, 'Content-Type': 'application/json' },
      data: {},
    })
    expect(tick.ok(), 'jobs/tick').toBeTruthy()
    const preview = await request.get(`${BUSINESS}/admin/knowledge/versions/${uploaded.version_id}/preview`, {
      headers: { Authorization: `Bearer ${uploaderToken}` },
    })
    if (preview.ok()) {
      parsed = ((await preview.json()) as { parse_status: string }).parse_status
      if (parsed === 'ready' || parsed === 'parsed') break
    }
    await page.waitForTimeout(300)
  }
  expect(['ready', 'parsed']).toContain(parsed)

  // Reviewer signs in through the desk UI and approves the version.
  const reviewerToken = await adminLoginApi(request, randomPhone(), 'reviewer')
  await setAdminToken(page, reviewerToken)
  await page.goto('/admin/review')

  await page.locator('ul.divide-y li button').filter({ hasText: DOC_TITLE }).click()
  await page.locator('button', { hasText: '批准发布' }).click()
  await expect(page.getByText(/批准成功，当前状态：published/)).toBeVisible({ timeout: 15_000 })

  const whitelist = await request.get(`${BUSINESS}/internal/knowledge/whitelist`, {
    headers: { Authorization: `Bearer ${uploaderToken}` },
  })
  const uris = ((await whitelist.json()) as { published_uris: string[] }).published_uris
  expect(uris.length).toBeGreaterThan(0)
})

// Scenario 10b: the parent report lands on the alerts desk; claiming it flips
// the status so the parent-facing badge can honestly show acknowledgement.
test('alerts desk claims a parent report and flips its status', async ({ page, request }) => {
  const parent = await createConsentedParent(request)
  await setParentToken(page, parent.token)
  await page.goto('/parent/emergency')
  await page.locator('button', { hasText: '上报给值班台' }).click()
  await page.locator('button', { hasText: '再按一次，确认上报' }).click()
  await expect(page.getByText('已进入值班队列')).toBeVisible({ timeout: 15_000 })

  const opsToken = await adminLoginApi(request, randomPhone(), 'ops')
  await setAdminToken(page, opsToken)
  await page.goto('/admin/alerts')

  const openPill = page.locator('.status-pill', { hasText: '待认领' }).first()
  await expect(openPill).toBeVisible({ timeout: 15_000 })

  await page.locator('button', { hasText: '认领' }).first().click()
  await expect(page.locator('.status-pill', { hasText: '已认领' }).first()).toBeVisible({ timeout: 15_000 })
  await expect(page.getByText(/已认领（编号/)).toBeVisible()

  await cleanupParent(request, parent.token)
})
