import { expect, test } from '@playwright/test'
import fs from 'node:fs'
import path from 'node:path'
import { adminLoginApi, createConsentedParent, setAdminToken, setParentToken } from './helpers'

// Wave 6 acceptance shots: the polished parent home plus the three full-width
// admin workbenches. The real-media playback flow lives in wave6-media.spec.ts
// (it needs system Chrome for HEVC; these shots run on the bundled chromium).
const OUT_DIR = path.resolve(new URL('.', import.meta.url).pathname, '../../../docs/reports/screenshots')

test('polished parent home on mobile', async ({ page, request }) => {
  const { token } = await createConsentedParent(request)
  await setParentToken(page, token)
  await page.setViewportSize({ width: 375, height: 812 })
  await page.goto('/parent')
  await expect(page.locator('.topic-card').first()).toBeVisible({ timeout: 15_000 })
  // the two-minute-reminder test button is gone for good
  await expect(page.getByText('试听两分钟提醒')).toHaveCount(0)
  // the real portrait replaced the gradient circle
  await expect(page.locator('img.avatar-photo')).toBeVisible()
  fs.mkdirSync(OUT_DIR, { recursive: true })
  await page.screenshot({ path: `${OUT_DIR}/w6_home_mobile_polished.png`, fullPage: true })
})

test('admin knowledge workbench at desktop width', async ({ page, request }) => {
  const token = await adminLoginApi(request, `+8617${Math.floor(Math.random() * 100_000_000).toString().padStart(8, '0')}01`, 'ops')
  await setAdminToken(page, token)
  await page.setViewportSize({ width: 1280, height: 800 })
  await page.goto('/admin/knowledge')
  await expect(page.locator('.dropzone')).toBeVisible({ timeout: 15_000 })
  // the shelf lists the live OpenViking books (18 on this machine)
  await expect(page.locator('table.wb-table tbody tr').first()).toBeVisible({ timeout: 20_000 })
  expect(await page.locator('table.wb-table tbody tr').count()).toBeGreaterThanOrEqual(18)
  await expect(page.locator('.search-row')).toBeVisible()
  await page.screenshot({ path: `${OUT_DIR}/w6_admin_knowledge_workbench.png`, fullPage: true })
})

test('admin alerts workbench at desktop width', async ({ page, request }) => {
  const token = await adminLoginApi(request, `+8617${Math.floor(Math.random() * 100_000_000).toString().padStart(8, '0')}02`, 'ops')
  await setAdminToken(page, token)
  await page.setViewportSize({ width: 1280, height: 800 })
  await page.goto('/admin/alerts')
  // no 375px phone shell: the sidebar nav is the layout proof
  await expect(page.locator('.side-nav')).toBeVisible({ timeout: 15_000 })
  await expect(page.locator('.kpi-card').first()).toBeVisible()
  await page.screenshot({ path: `${OUT_DIR}/w6_admin_alerts_workbench.png`, fullPage: true })
})

test('admin review + billing workbench at desktop width', async ({ page, request }) => {
  const token = await adminLoginApi(request, `+8617${Math.floor(Math.random() * 100_000_000).toString().padStart(8, '0')}03`, 'ops')
  await setAdminToken(page, token)
  await page.setViewportSize({ width: 1280, height: 800 })

  // review queue renders inside the full-width workbench
  await page.goto('/admin/review')
  await expect(page.locator('.side-nav')).toBeVisible({ timeout: 15_000 })
  await expect(page.getByText('待审核队列')).toBeVisible()

  // billing desk shares the shell and carries the school-summary tab
  await page.goto('/admin/billing')
  await expect(page.locator('.page-tabs')).toBeVisible()
  await page.screenshot({ path: `${OUT_DIR}/w6_admin_review_billing_workbench.png`, fullPage: true })
})
