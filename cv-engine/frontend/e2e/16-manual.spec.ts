import { expect, test, type Page } from '@playwright/test'
import { createConsentedParent, cleanupParent, setParentToken } from './helpers'

// ---------------------------------------------------------------------------
// C4 · 五份工具使用说明（07_WEBSITE d22–d26 / m16–m20），共用 ManualPage 模板。
// 内容为「草稿 · 待 Dr Minna 审核」的逐字文案（src/constants/manuals.ts），
// 所以这里钉结构（标题/草稿胶囊/六个节/两颗按钮）与 390 无横向溢出，
// 不逐字断言正文（逐字由 tests/unit/manuals.test.ts 钉住）。
// ---------------------------------------------------------------------------

const MANUALS = [
  { id: 'zones', title: '情绪调节区' },
  { id: 'pride', title: 'PRIDE 技巧（PCIT）' },
  { id: 'planb', title: '协作解决问题 · B 计划' },
  { id: 'thermometer', title: '情绪温度计' },
  { id: 'schedule', title: '视觉时间表' },
] as const

async function expectManualPage(page: Page, title: string): Promise<void> {
  await expect(page.getByRole('heading', { level: 1, name: title })).toBeVisible()
  // 草稿胶囊 + 六个节标题（是什么/什么时候用/怎么做/可以这样说/要留意/出处）。
  await expect(page.getByText('草稿 · 待 Dr Minna 审核')).toBeVisible()
  for (const label of ['是什么', '什么时候用', '怎么做', '可以这样说', '要留意', '出处']) {
    await expect(page.getByRole('heading', { name: label })).toBeVisible()
  }
  // 底部两颗按钮。
  await expect(page.getByRole('button', { name: '下载打印 · PDF' })).toBeVisible()
  await expect(page.getByRole('link', { name: '回去和 Dr Minna 接着聊' })).toBeVisible()
}

test('five manual pages render the shared template on desktop and mobile', async ({
  page,
  request,
}) => {
  const { token } = await createConsentedParent(request)
  await setParentToken(page, token)

  // 桌面 1440：每条路径渲染完整模板。
  await page.setViewportSize({ width: 1440, height: 900 })
  for (const { id, title } of MANUALS) {
    await page.goto(`/parent/manual-${id}`)
    await expectManualPage(page, title)
  }

  // 移动 390（实施计划约束 5）：整页不得出现横向滚动。
  await page.setViewportSize({ width: 390, height: 844 })
  for (const { id, title } of MANUALS) {
    await page.goto(`/parent/manual-${id}`)
    await expectManualPage(page, title)
    const scrollWidth = await page.evaluate(() => document.documentElement.scrollWidth)
    expect(scrollWidth, `/parent/manual-${id} @390`).toBeLessThanOrEqual(392)
  }

  // 未知 id：兜底卡，不允许裸空白。
  await page.goto('/parent/manual-nope')
  await expect(page.getByRole('heading', { level: 1, name: '这一页还在准备中' })).toBeVisible()

  await cleanupParent(request, token)
})

// B13 (2026-12-24)：守卫钉子。五份手册都走「无 token → /login?redirect=…」的
// 目录守卫（PARENT_CATALOG_ROUTES）；合并时 /parent/manual-schedule 一行被
// 掉过，未登录直访会直接渲染页面。逐条钉死五条路径，缺一行本测试就红。
test('manual routes are guard-protected: unauthenticated visits land on /login', async ({
  page,
}) => {
  for (const { id } of MANUALS) {
    await page.goto(`/parent/manual-${id}`)
    await page.waitForURL('**/login**', { timeout: 15_000 })
    expect(
      new URL(page.url()).searchParams.get('redirect'),
      `/parent/manual-${id} must ride the redirect hint`,
    ).toBe(`/parent/manual-${id}`)
  }
})
