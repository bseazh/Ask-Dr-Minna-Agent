import { expect, test, type Page, type Response } from '@playwright/test'
import { execSync } from 'node:child_process'
import fs from 'node:fs'
import path from 'node:path'
import { cleanupParent, createConsentedParent, ensureUploader, setAdminToken, setParentToken, staffLogin } from './helpers'

// Wave 11 front-end polish acceptance:
//  1. library covers: every seeded micro-lesson gets a real cover_key, and the
//     page must render all of them through the /business-api proxy with zero
//     404s (the Wave 11 fix wraps cover_url in toMediaUrl)
//  2. parent home: the 16 duplicate category rows collapse into exactly 8
//     aggregated cards, the tab title carries the brand (never "frontend"),
//     and no img element keeps an empty src
//  3. admin upload center: the two-tone FileTypeIcon SVG set renders on the
//     lane cards / dropzones, shelf statuses read as Chinese pills (no raw
//     English enums), and "试检索" scrolls in a visible probe panel
//  4. (B7, 2026-12-24) toolbox hub rebuild (07_WEBSITE d21/m15): draft badge +
//     big photo with 5 desktop-only hotspots + exactly 5 fixed tool cards
//     routed to /parent/manual-<id> (C4), no 390px horizontal overflow, and
//     the legacy demo-video/PDF functionality folded into a page-bottom
//     collapsible that stays reachable (default-open).
const OUT_DIR = path.resolve(new URL('.', import.meta.url).pathname, '../../../docs/reports/screenshots')
const STORAGE_ROOT = process.env.MINNA_STORAGE_LOCAL_DIR || '/tmp/minna_storage'

test.use({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: 2 })

/**
 * Complete 320x180 green-gradient JPEG (ffmpeg-generated, EOI-terminated) so
 * naturalWidth checks mean something. A hand-rolled "minimal" base64 without a
 * frame/EOI decodes as an error image: the browser answers 200 yet stays at
 * naturalWidth 0 — exactly the state this test must never confuse with a
 * broken cover URL.
 */
const COVER_JPEG_B64 = [
  '/9j/4AAQSkZJRgABAgAAAQABAAD//gAQTGF2YzYyLjI4LjEwMQD/2wBDAAgODhAOEBMTExMTExYVFhcXFxYWFhYXFxcZGRkdHR0Z',
  'GRkXFxkZHBwdHSAhIB4eHR4hISMjIyoqKCgxMTI8PEj/xABXAAEBAQEBAQEBAAAAAAAAAAAABAMBCAIHBgEBAQEBAQEAAAAAAAAA',
  'AAAAAAIBAwUEEAEBAAAAAAAAAAAAAAAAAAAAAREBAAAAAAAAAAAAAAAAAAAAAP/AABEIALQBQAMBIgACEQADEQD/2gAMAwEAAhED',
  'EQA/AP6SxPYusT2PnfAgsTWL7E1jUIbE1i+xNY1CGxNYvsTWNQgsYVbYnsEMAGsAAAAAAAAAAAAAAAAAAAAAAAAAAAAfrViaxfYm',
  'sc33obE1i+xNY1CCxPYusT2CEFiexdYnsahBYmsX2JrGoQ2M1VietS+QBgAAAAAAAAAAAAAAAAAAAAAAAAAD9msTWLrE9jk9FBYn',
  'sXWJ7GoQWJ7F1iaxqENiaxfYmsahDYmsX2JrBCGxNYusT2NQjcaWM2pAAAAAAAAAAAAAAAAAAAAAAAAAAfuNiexdYmscnpobE1i+',
  'xNY1CGxNYvsTWCENiaxdYnsahBYnsXWJ7GoQWJ7F1iexqEFierrE1ghgOuNYAAAAAAAAAAAAAAAAAAAAAAAA/fbE1i+xNY4vVQ2J',
  'rF9iaxqEFiexdYnsahBYnsXWJ7GoQWJrF9iawQhsTWL7E1jUIbE1i+xNY1CCxmqsT2NS+QBgAAAAAAAAAAAAAAAAAAAAAD0RYnsX',
  'WJ7HF66CxPYusT2NQgsTWL7E1ghDYmsX2JrGoQ2JrF9iaxqEFiexdYnsahBYnsXWJ7BCCxNYvsTWNQjca2MmpAAAAAAAAAAAAAAA',
  'AAAAAAAekmFjd81xeyisTWL7E1ghDYmsX2JrGoQ2JrF1iexqEFiexdYnsEILE9i6xNY1CGxNYvsTWNQhsTWL7E1ghBYnsXWJ7GoT',
  'jrjWAAAAAAAAAAAAAAAAAAAAPSQDi9lnYnsWMbBiCxPYusT2CEFiexdYmsahDYmsX2JrGoQ2JrF9iaxqENiaxdYnsEILE9i6xPY1',
  'CCxPYusTWNQhsZK7E9gl8ANYAAAAAAAAAAAAAAAAAA9JAOL2RyugJrE1i+xNYJQ2JrF9iaxqENiaxfYmsEILE9i6xPY1CCxPYusT',
  '2NQgsTWL7E1jUIbE1i+xNYIQ2JrF9iaxqETjWxk1IAAAAAAAAAAAAAAAAAD0kA4vZAAGNjZyghsT2LrE9ghBYnsXWJ7GoQWJrF9i',
  'axqENiaxfYmsEIbE1i+xNY1CCxPYusT2NQgsT2LrE9jUILE9i6xNYJTjtcakAAAAAAAAAAAAAAAB6SAcXsgAAAPixNYsY2DENiex',
  'dYmsEIbE1i+xNY1CGxNYusT2NQhsTWLrE9jUILE9i6xNYIQ2JrF9iaxqENiaxfYmsahBYyV2J7GpfAAwAAAAAAAAAAAAAB6SAcXs',
  'gAAADldcoJ6mqmp6JTVNVVTVqEtT1TU9ahLU1VVNRCapqqqatQmqaqanrUJqmqmpqITVPVNTVqGDjrjUgAAAAAAAAAAAAAP/2Q==',
].join('')

/** Install a real cover file + point the eight seeded lessons at it (E2E-private db). */
function seedCoverKeys(): void {
  fs.mkdirSync(path.join(STORAGE_ROOT, 'catalog', 'covers'), { recursive: true })
  fs.writeFileSync(
    path.join(STORAGE_ROOT, 'catalog', 'covers', 'w11_cover.jpg'),
    Buffer.from(COVER_JPEG_B64, 'base64'),
  )
  execSync(
    `psql -h 127.0.0.1 -U postgres -d minna_e2e -c "UPDATE media_catalog_items SET cover_key='catalog/covers/w11_cover.jpg' WHERE id IN ('vid_01','vid_02','vid_03','vid_04','vid_05','vid_06','vid_07','vid_08');"`,
    { stdio: 'pipe' },
  )
}

async function openUploadCenter(page: Page, role: 'uploader' | 'ops' = 'uploader'): Promise<void> {
  const token =
    role === 'uploader' ? await ensureUploader(page.request) : await staffLogin(page.request, role)
  await setAdminToken(page, token)
  await page.goto('/admin/upload')
  // Vite dev-server HMR keeps networkidle from firing; the lane cards are the
  // readiness signal instead.
  await expect(page.getByRole('tab', { name: /全能入库/ })).toBeVisible({ timeout: 20_000 })
}

test('w11: video library covers render through /business-api with zero 404s', async ({
  page,
  request,
}) => {
  const { token } = await createConsentedParent(request)
  await setParentToken(page, token)
  seedCoverKeys()

  const imageResponses: Response[] = []
  page.on('response', res => {
    if (res.request().resourceType() === 'image') imageResponses.push(res)
  })

  await page.goto('/parent/library')
  await expect(page.locator('.cat-pill').first()).toBeVisible({ timeout: 20_000 })

  // The library shows one category at a time — walk all 8 chips so "全量" is
  // honest: every seeded lesson's cover loads through the /business-api proxy.
  const pills = page.locator('.cat-pill')
  const pillCount = await pills.count()
  expect(pillCount).toBe(8)
  const totalCovers: { src: string; naturalWidth: number }[] = []
  for (let i = 0; i < pillCount; i += 1) {
    await pills.nth(i).click()
    const covers = page.locator('.course-cover-img')
    await expect(covers.first()).toBeVisible({ timeout: 20_000 })
    // `loading="lazy"` imgs only fetch near the viewport — scroll the tail into
    // view so every cover in the category enters Chromium's load margin, then
    // wait until each img has actually decoded (naturalWidth > 0).
    await covers.last().scrollIntoViewIfNeeded()
    await expect
      .poll(
        async () =>
          covers.evaluateAll(els => els.filter(el => (el as HTMLImageElement).naturalWidth > 0).length),
        { timeout: 20_000, intervals: [250, 500, 1_000] },
      )
      .toBe(await covers.count())
    const rows = await covers.evaluateAll(els =>
      els.map(el => ({
        src: (el as HTMLImageElement).src,
        naturalWidth: (el as HTMLImageElement).naturalWidth,
      })),
    )
    expect(rows.length).toBeGreaterThanOrEqual(1)
    totalCovers.push(...rows)
  }

  // All eight seeded lessons showed a cover and every img really decodes.
  expect(totalCovers.length).toBeGreaterThanOrEqual(8)
  expect(
    totalCovers.every(cover => cover.naturalWidth > 0),
    `naturalWidths: ${totalCovers.map(cover => cover.naturalWidth).join(',')}`,
  ).toBe(true)

  // The request that used to 404 (root-relative /api/v1/catalog/media) now
  // rides the /business-api proxy: every cover URL must carry the prefix and
  // answer 200, and no image response may fail at all.
  expect(totalCovers[0].src).toContain('/business-api/')
  const mediaFetch = await request.get(totalCovers[0].src)
  expect(mediaFetch.status()).toBe(200)

  const failed = imageResponses.filter(res => res.status() >= 400)
  expect(failed.map(res => `${res.status()} ${res.url()}`)).toEqual([])

  await page.screenshot({ path: path.join(OUT_DIR, 'w11_video_library_covers.png') })
  await cleanupParent(request, token)
})

test('w11: home aggregates exactly 8 category cards under the brand title', async ({
  page,
  request,
}) => {
  const { token } = await createConsentedParent(request)
  await setParentToken(page, token)

  await page.goto('/parent')
  // The tab title follows the route (Wave 11 dynamic document.title).
  await expect(page).toHaveTitle(/Ask Dr Minna/)

  // The 16 duplicated category rows collapse into exactly 8 cards.
  const cards = page.getByTestId('home-category-card')
  await expect(cards.first()).toBeVisible({ timeout: 20_000 })
  await expect(cards).toHaveCount(8)

  // WP4.2 rebuilt the cards on the customer mockup: colored brand icon +
  // label; the Wave 11 per-category counter line ("共 N 节微课") is gone.
  await expect(cards.first().locator('img.topic-icon')).toBeVisible()

  // Defensive guard: no img element may keep an empty src.
  expect(await page.locator("img[src='']").count()).toBe(0)

  await page.screenshot({ path: path.join(OUT_DIR, 'w11_home_8_categories.png') })
  await cleanupParent(request, token)
})

test('w11: upload center renders two-tone SVG icons, Chinese status pills and a focused probe', async ({
  page,
}) => {
  await openUploadCenter(page)

  // Four lane cards each carry the two-tone FileTypeIcon SVG.
  const tabIcons = page.locator('.tab-card .file-type-icon svg')
  await expect(tabIcons).toHaveCount(4)
  await expect(tabIcons.first()).toBeVisible()

  // Every dropzone embeds the same glyph set (kb / video / audio / tool x2).
  await expect(page.locator('.dropzone .file-type-icon svg').first()).toBeVisible()
  expect(await page.locator('.dropzone .file-type-icon').count()).toBeGreaterThanOrEqual(5)

  // The live shelf renders statuses as localized Chinese pills only — the raw
  // English enums (ready / pending_review / unpublished / rejected) are gone.
  await expect(page.locator('.wb-table tbody tr').first()).toBeVisible({ timeout: 20_000 })
  const pillTexts = await page.locator('.wb-table .tag').allTextContents()
  expect(pillTexts.length).toBeGreaterThan(0)
  const rawEnums = pillTexts.filter(text =>
    /ready|parsed|parsing|transcribing|failed|published|unpublished|pending_review|rejected/i.test(text),
  )
  expect(rawEnums, `raw enum pills: ${rawEnums.join(' | ')}`).toEqual([])
  // The pending-review knowledge rows specifically read 待审核.
  expect(pillTexts.some(text => text.includes('待审核'))).toBe(true)

  // "试检索" opens the probe panel, scrolls it into view and focuses the input.
  await page.locator('.wb-table .chip-button', { hasText: '试检索' }).first().click()
  const probeBox = page.locator('.probe-box')
  await expect(probeBox).toBeVisible()
  const probeInput = page.getByTestId('upload-center-probe-input')
  await expect(probeInput).toBeFocused()
  // Either hit cards or the explicit zero-hit empty state: never a blank box.
  await expect(
    probeBox.locator('.search-meta, .muted-line, .warn-line').first(),
  ).toBeVisible({ timeout: 20_000 })

  await page.screenshot({ path: path.join(OUT_DIR, 'w11_upload_center_icons.png') })
})

// B7 (2026-12-24): the toolbox page is the curated 5-tool hub of 07_WEBSITE
// d21 (desktop) / m15 (mobile). The hub itself is static (titles/blurbs live in
// constants/toolboxTools.ts, verbatim from texts/d21), so this test needs no
// seeded catalog rows — the legacy demo/PDF collapsible tolerates an empty or
// failed catalog fetch (chaos_and_i18n covers that path).
test('w11/B7: toolbox hub shows draft badge, photo hotspots and 5 manual cards', async ({
  page,
}) => {
  const { token } = await createConsentedParent(page.request)
  await setParentToken(page, token)

  // Desktop (1440, d21): the big photo exposes exactly 5 click hotspots, one
  // per reference tool, and every hotspot lands on its C4 manual route.
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto('/parent/toolbox')
  const photo = page.locator('.toolbox-photo')
  await expect(photo).toBeVisible({ timeout: 20_000 })
  await expect(photo.locator('.toolbox-photo-img')).toHaveJSProperty('naturalWidth', 1536)

  await expect(page.locator('.toolbox-badge', { hasText: '草稿 · 待 Dr Minna 审核' })).toBeVisible()
  await expect(page.locator('.toolbox-title', { hasText: '实用工具箱' })).toBeVisible()

  const hotspots = page.locator('.toolbox-hot')
  await expect(hotspots).toHaveCount(5)
  const ROUTES = ['/parent/manual-zones', '/parent/manual-pride', '/parent/manual-planb', '/parent/manual-thermometer', '/parent/manual-schedule']
  for (let i = 0; i < 5; i += 1) {
    await expect(hotspots.nth(i)).toHaveAttribute('href', ROUTES[i])
    await expect(hotspots.nth(i)).toBeVisible()
  }

  // The 5 fixed tool cards carry the same routes in reference order (zones,
  // pride, planb, thermometer, schedule — d21 TOOLS table).
  const cards = page.locator('.toolbox-card')
  await expect(cards).toHaveCount(5)
  for (let i = 0; i < 5; i += 1) {
    await expect(cards.nth(i)).toHaveAttribute('href', ROUTES[i])
  }
  await cards.first().click()
  await page.waitForURL('**/parent/manual-zones')

  // Mobile (390, m15): hotspots hide, the hub stacks without horizontal
  // overflow (diff-report review focus #1), and the legacy demo/PDF section
  // stays reachable at the page bottom (default-open collapsible). The inner
  // content is catalog-driven: either tool rows or the explicit empty state.
  await page.goto('/parent/toolbox')
  await page.setViewportSize({ width: 390, height: 844 })
  await expect(page.locator('.toolbox-photo')).toBeVisible()
  await expect(page.locator('.toolbox-hot').first()).toBeHidden()
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth)
  expect(overflow).toBeLessThanOrEqual(392)
  await expect(page.locator('.toolbox-demo[open]')).toBeVisible()
  await expect(
    page.locator('.demo-body .tool-row, .demo-body .empty-text').first(),
  ).toBeVisible({ timeout: 20_000 })

  await page.screenshot({ path: path.join(OUT_DIR, 'w11_b7_toolbox_hub_mobile.png') })
  await cleanupParent(page.request, token)
})
