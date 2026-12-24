import { expect, test } from '@playwright/test'
import { createConsentedParent, setParentToken } from './helpers'

// C2 验收（UI 对齐 07_WEBSITE d07 桌面 / m04 移动）：「认识 Dr Minna」正式页。
//  - 移动 390（m04）：顶部返回箭头+小标题、人像（m04 横裁）、居中大衬线名、
//    专长/资历 卡、深绿联系卡（电话/WhatsApp 同 Footer）、居中「返回」胶囊 → /parent；
//    390 无横向溢出（Review Focus 1）。
//  - 桌面 1440（d07）：左人像（d07 竖裁）+ 右 80px 衬线大标题「认识 Dr Minna」、
//    专长/资历 双卡并排、浅灰绿联系条 + 右端灰绿「返回」钮；页脚仍在页底。
//  - 入口：Footer「认识 Dr Minna」与头部导航均可到达本页。
// 注意：本 spec 由控制器在合并后统一跑（并行工作树不各自起 Playwright）。

test.describe('C2 about · mobile 390 (m04)', () => {
  test.use({ viewport: { width: 390, height: 844 } })

  test('renders the m04 layout and 返回 returns home without horizontal overflow', async ({ page, request }) => {
    const { token } = await createConsentedParent(request)
    await setParentToken(page, token)
    await page.goto('/parent/about')

    await expect(page.getByTestId('about-page')).toBeVisible()
    await expect(page.locator('.ph-root')).toBeVisible()

    // m04 文案要点：小标题行 + 居中名 + 专长/资历 + 深绿联系卡。
    await expect(page.getByTestId('about-page')).toContainText('认识 Dr Minna')
    await expect(page.getByTestId('about-page')).toContainText('Dr Minna Chau')
    await expect(page.getByTestId('about-page')).toContainText('临床儿童心理学家 · Sprout in Motion 创办人')
    await expect(page.getByTestId('about-page')).toContainText('专长')
    await expect(page.getByTestId('about-page')).toContainText('ADHD、自闭症谱系（ASD）、特殊学习困难')
    await expect(page.getByTestId('about-page')).toContainText('资历')
    await expect(page.getByTestId('about-page')).toContainText('美国俄亥俄大学临床心理学博士')

    const contact = page.getByTestId('about-contact')
    await expect(contact).toBeVisible()
    await expect(contact).toContainText('联系 Dr Minna')
    await expect(contact).toContainText('电话 +852 2563 4800')
    await expect(contact).toContainText('WhatsApp +852 6022 9088')

    // Review Focus 1: 整页（header + about + footer）在 390px 不横向溢出。
    const scrollWidth = await page.evaluate(() => document.documentElement.scrollWidth)
    expect(scrollWidth).toBeLessThanOrEqual(392)

    // m04.back-btn → 首页。
    await page.getByTestId('about-back').click()
    await expect(page).toHaveURL(/\/parent$/)
  })

  test('m04 top row arrow returns home', async ({ page, request }) => {
    const { token } = await createConsentedParent(request)
    await setParentToken(page, token)
    await page.goto('/parent/about')
    await page.getByTestId('about-toprow-back').click()
    await expect(page).toHaveURL(/\/parent$/)
  })
})

test.describe('C2 about · desktop 1440 (d07)', () => {
  test.use({ viewport: { width: 1440, height: 900 } })

  test('renders the d07 layout: portrait left, big serif title, contact strip + back', async ({ page, request }) => {
    const { token } = await createConsentedParent(request)
    await setParentToken(page, token)
    await page.goto('/parent/about')

    await expect(page.getByTestId('about-page')).toBeVisible()
    await expect(page.getByTestId('about-portrait')).toBeVisible()
    await expect(page.getByTestId('about-page')).toContainText('认识 Dr Minna')
    await expect(page.getByTestId('about-page')).toContainText('Dr Minna Chau')
    await expect(page.getByTestId('about-page')).toContainText('亲子互动、家长辅导')
    await expect(page.getByTestId('about-page')).toContainText('澳门注册心理治疗师')

    // d07.contact：联系条三段一行；d07.back：右端返回钮 → 首页。
    const contact = page.getByTestId('about-contact')
    await expect(contact).toBeVisible()
    await expect(contact).toContainText('联系 Dr Minna')
    await expect(contact).toContainText('电话 +852 2563 4800')
    await expect(contact).toContainText('WhatsApp +852 6022 9088')

    await page.getByTestId('about-back').click()
    await expect(page).toHaveURL(/\/parent$/)
  })

  test('footer 认识 Dr Minna link reaches this page; footer still present', async ({ page, request }) => {
    const { token } = await createConsentedParent(request)
    await setParentToken(page, token)
    await page.goto('/parent')

    const footer = page.getByTestId('site-footer')
    await expect(footer).toBeVisible()
    await footer.getByRole('button', { name: '认识 Dr Minna' }).click()
    await expect(page).toHaveURL(/\/parent\/about$/)
    await expect(page.getByTestId('about-page')).toBeVisible()
  })
})

test.describe('C2 about · desktop 1280 (laptop tier)', () => {
  test.use({ viewport: { width: 1280, height: 800 } })

  test('desktop layout scales down without overflow', async ({ page, request }) => {
    const { token } = await createConsentedParent(request)
    await setParentToken(page, token)
    await page.goto('/parent/about')

    await expect(page.getByTestId('about-page')).toBeVisible()
    await expect(page.getByTestId('about-contact')).toBeVisible()
    const scrollWidth = await page.evaluate(() => document.documentElement.scrollWidth)
    expect(scrollWidth).toBeLessThanOrEqual(1280)
  })
})
