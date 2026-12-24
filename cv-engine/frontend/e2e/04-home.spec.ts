import { expect, test } from '@playwright/test'
import { createConsentedParent, cleanupParent, setParentToken } from './helpers'

// ---------------------------------------------------------------------------
// B1 (UI 对齐 07_WEBSITE d01–d04 / m01–m02): the parent home is a 1:1 of the
// customer replica —
//   d01 hero: copy + minutes card LEFT, full-bleed Dr Minna portrait RIGHT;
//   d02: eight FIXED reference category tiles (reference icons + copy) that
//        deep-link into /parent/library?category=<code>;
//   d03: the tired-you band with the first two REAL audio catalog rows and
//        the 听一听 CTA → /parent/audio;
//   d04: exactly three fixed toolbox teasers (视觉时间表 → /parent/manual-schedule,
//        行为记录表 → /parent/toolbox, 孩子发展检查清单 → /parent/checklist);
//   D3: the invented quick-ask bar is REMOVED; footer stays the single
//       App-level SiteFooter (no page-level duplicate).
// The layout flips to the stacked m01/m02 mobile design below 1280px (same
// threshold as the A2 header hamburger), never hamburger + desktop body.
// ---------------------------------------------------------------------------

// d02 texts verbatim — tile 5 carries the reference's own line break
// (电子产品与\n游戏), rendered on the tile via pre-line.
const EIGHT_TILES = [
  '情绪与行为',
  'ADHD 注意力问题',
  '自闭谱系',
  '学习困难',
  '电子产品与\n游戏',
  '亲子关系',
  '学校问题',
  '青春期',
]

test.describe('B1 home · desktop 1440 (d01–d04)', () => {
  test.use({ viewport: { width: 1440, height: 900 } })

  test('hero portrait sits right, minutes card left, sections follow the reference', async ({
    page,
    request,
  }) => {
    const { token } = await createConsentedParent(request)
    await setParentToken(page, token)

    await page.goto('/parent')
    await expect(page.getByRole('heading', { name: '育儿视频库' })).toBeVisible({ timeout: 15_000 })

    // d01: the portrait photo lives on the RIGHT half — its left edge sits at
    // x≈600 of 1440 (reference photo box), never left of the copy column
    // (the pre-B1 build had the mirrored layout).
    const photoBox = await page.locator('.home-hero .avatar-photo').boundingBox()
    expect(photoBox, 'hero portrait rendered').toBeTruthy()
    expect(photoBox!.x, 'portrait starts right of the copy column (mirror fix)').toBeGreaterThanOrEqual(560)
    await expect(page.locator('.home-hero .quota-number')).toContainText(/\d+/)
    await expect(page.locator('.home-hero .talk-button')).toBeVisible()
    await expect(page.locator('.home-hero .plan-link')).toBeVisible()

    // d02: exactly the eight fixed reference tiles with the reference icons.
    const cards = page.getByTestId('home-category-card')
    await expect(cards).toHaveCount(8)
    for (let i = 0; i < EIGHT_TILES.length; i++) {
      await expect(cards.nth(i)).toContainText(EIGHT_TILES[i])
    }
    await expect(cards.first().locator('img.topic-icon')).toBeVisible()

    // d03: the tired band carries the first two REAL recordings + listen CTA.
    await expect(page.locator('.tired-row')).toHaveCount(2)
    await expect(page.getByRole('button', { name: '听一听' })).toBeVisible()

    // d04: exactly three fixed teasers — the old catalog-driven 8-row list
    // (diff-report §5.1) is gone.
    const teasers = page.locator('.tool-teaser')
    await expect(teasers).toHaveCount(3)
    await expect(teasers.nth(0)).toContainText('视觉时间表')
    await expect(teasers.nth(1)).toContainText('行为记录表')
    await expect(teasers.nth(2)).toContainText('孩子发展检查清单')

    // D3: the quick-ask bar (参考没有) is removed for good.
    await expect(page.getByTestId('quick-ask-input')).toHaveCount(0)

    // A2: exactly ONE footer — the App-level site footer.
    await expect(page.getByTestId('site-footer')).toHaveCount(1)

    await cleanupParent(request, token)
  })

  test('tiles deep-link into the library; tool teasers route to their tools', async ({
    page,
    request,
  }) => {
    const { token } = await createConsentedParent(request)
    await setParentToken(page, token)

    await page.goto('/parent')
    await expect(page.getByTestId('home-category-card').first()).toBeVisible({ timeout: 15_000 })

    // Tile 1 → library pre-filtered to 情绪与行为 (LibraryPage reads ?category=).
    await page.getByTestId('home-category-card').first().click()
    await expect(page).toHaveURL(/\/parent\/library\?category=emotion_behavior/)

    // Toolbox teasers → REAL destinations since C3/C4 (B13 2026-12-24: the old
    // 建设中 placeholder assertions here went stale when the placeholder pages
    // were replaced — assert each destination actually renders now).
    await page.goto('/parent')
    await page.locator('.tool-teaser', { hasText: '视觉时间表' }).click()
    await expect(page).toHaveURL(/\/parent\/manual-schedule/)
    await expect(page.getByRole('heading', { level: 1, name: '视觉时间表' })).toBeVisible()

    await page.goto('/parent')
    await page.locator('.tool-teaser', { hasText: '孩子发展检查清单' }).click()
    await expect(page).toHaveURL(/\/parent\/checklist/)
    await expect(page.getByTestId('cl-title')).toContainText('孩子发展检查清单')

    await cleanupParent(request, token)
  })
})

test.describe('B1 home · mobile 390 (m01–m02)', () => {
  test.use({
    viewport: { width: 390, height: 844 },
    deviceScaleFactor: 2,
    isMobile: true,
    hasTouch: true,
  })

  test('stacked reference flow: photo card, minutes card, 4-col tiles, tool rows', async ({
    page,
    request,
  }) => {
    const { token } = await createConsentedParent(request)
    await setParentToken(page, token)

    await page.goto('/parent')
    await expect(page.getByTestId('home-category-card').first()).toBeVisible({ timeout: 15_000 })

    // m01: photo card on top, minutes card under it, eight tiles in a
    // four-column grid.
    await expect(page.locator('.home-hero .avatar-photo')).toBeVisible()
    await expect(page.locator('.home-hero .quota-number')).toContainText(/\d+/)
    await expect(page.getByTestId('home-category-card')).toHaveCount(8)

    // m02: tired band with two real rows + three fixed tool rows.
    await expect(page.locator('.tired-row')).toHaveCount(2)
    await expect(page.locator('.tool-teaser')).toHaveCount(3)

    // Review Focus 1: no horizontal scroll at 390.
    const scrollWidth = await page.evaluate(() => document.documentElement.scrollWidth)
    expect(scrollWidth).toBeLessThanOrEqual(392)

    await cleanupParent(request, token)
  })
})
