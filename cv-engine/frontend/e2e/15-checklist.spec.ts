import { expect, test } from '@playwright/test'
import { createConsentedParent, setParentToken } from './helpers'

// C3 验收（UI 对齐 07_WEBSITE，参考屏 d15 桌面 / m11 移动）：孩子发展检查清单。
// 注意：本 spec 由控制台在合并后统一执行（并行 worktree 任务期间不跑 Playwright，
// 避免端口冲突）；单测层已被 tests/unit/checklistQuestions.test.ts 覆盖。
//  - 移动 390（m11）：3 张题卡（desktopOnly 的 q4「社交」不渲染）、无横向滚动、
//    tab 三枚、左上返回 → 工具箱；
//  - 桌面 1440（d15）：4 张题卡（含 q4）、衬线大标题；
//  - 每题三选「会了 / 还没有 / 不确定」（单选，aria-checked）；
//  - 「看结果」→ 统计卡（会了 N / 待关注 M）+「返回首页」→ /parent；
//  - 本地 state：刷新后清空（参考稿「你的回答不会保存」）。

test.describe('C3 checklist · mobile 390 (m11)', () => {
  test.use({ viewport: { width: 390, height: 844 } })

  test('renders 3 cards (desktop-only q4 hidden), tabs switch, no horizontal overflow', async ({ page, request }) => {
    const { token } = await createConsentedParent(request)
    await setParentToken(page, token)
    await page.goto('/parent/checklist')
    await expect(page.getByTestId('cl-title')).toBeVisible()
    await expect(page.getByTestId('cl-title')).toContainText('孩子发展检查清单')

    // m11：只有 3 张卡（动作/语言/学前能力），q4「社交」不渲染。
    for (const id of ['q1', 'q2', 'q3']) {
      await expect(page.getByTestId(`cl-card-${id}`)).toBeVisible()
    }
    await expect(page.getByTestId('cl-card-q4')).toHaveCount(0)

    // 三个 tab 都在，切到 ASD 只换高亮（参考 replica：题组不随 tab 变）。
    await expect(page.getByTestId('cl-tab-development')).toContainText('发展里程碑')
    await expect(page.getByTestId('cl-tab-adhd')).toContainText('ADHD（专注力和活动量）')
    await expect(page.getByTestId('cl-tab-asd')).toContainText('ASD（社交和沟通）')
    await page.getByTestId('cl-tab-asd').click()
    await expect(page.getByTestId('cl-tab-asd')).toHaveAttribute('aria-selected', 'true')
    await expect(page.getByTestId('cl-card-q4')).toHaveCount(0)

    // fix round 1 钉死：390 下 ACTIVE tab 的标签不许溢出胶囊（溢出即奶油字落在
    // 奶油轨道上隐形）。逐个 tab 点过去，各自在选中态量 scrollWidth/clientWidth。
    for (const tab of ['development', 'adhd', 'asd']) {
      await page.getByTestId(`cl-tab-${tab}`).click()
      await expect(page.getByTestId(`cl-tab-${tab}`)).toHaveAttribute('aria-selected', 'true')
      const overflow = await page
        .getByTestId(`cl-tab-${tab}`)
        .evaluate((el) => el.scrollWidth - el.clientWidth)
      expect(overflow, `active tab ${tab} label overflows its pill`).toBeLessThanOrEqual(2)
    }

    // Review Focus 1：390 下整页不得横向滚动。
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390)

    // m11 左上返回 → 实用工具箱。
    await page.getByTestId('cl-back').click()
    await expect(page).toHaveURL(/\/parent\/toolbox$/)
  })
})

test.describe('C3 checklist · desktop 1440 (d15)', () => {
  test.use({ viewport: { width: 1440, height: 960 } })

  test('renders 4 cards in 2x2 (incl desktop-only q4 社交), no mobile back arrow', async ({ page, request }) => {
    const { token } = await createConsentedParent(request)
    await setParentToken(page, token)
    await page.goto('/parent/checklist')
    for (const id of ['q1', 'q2', 'q3', 'q4']) {
      await expect(page.getByTestId(`cl-card-${id}`)).toBeVisible()
    }
    await expect(page.getByTestId('cl-card-q4')).toContainText('孩子会注意其他孩子并一起玩')
    await expect(page.getByTestId('cl-back')).toHaveCount(0)
  })

  test('three-option single choice per question, then 看结果 stats card and 返回首页', async ({ page, request }) => {
    const { token } = await createConsentedParent(request)
    await setParentToken(page, token)
    await page.goto('/parent/checklist')

    // 每题三选：会了 / 还没有 / 不确定；单选互斥（aria-checked）。
    await page.getByTestId('cl-opt-q1-yes').click()
    await expect(page.getByTestId('cl-opt-q1-yes')).toHaveAttribute('aria-checked', 'true')
    await page.getByTestId('cl-opt-q2-no').click()
    await page.getByTestId('cl-opt-q3-unsure').click()
    await expect(page.getByTestId('cl-opt-q1-yes')).toHaveAttribute('aria-checked', 'true')
    await expect(page.getByTestId('cl-opt-q2-yes')).toHaveAttribute('aria-checked', 'false')

    // 看结果 → 统计卡：会了 1 / 待关注 2（还没有+不确定；q4 未答不计）。
    await page.getByTestId('cl-see-results').click()
    const result = page.getByTestId('cl-result')
    await expect(result).toBeVisible()
    await expect(page.getByTestId('cl-stat-done')).toContainText('会了 1')
    await expect(page.getByTestId('cl-stat-watch')).toContainText('待关注 2')

    // 返回首页 → /parent。
    await page.getByTestId('cl-back-home').click()
    await expect(page).toHaveURL(/\/parent$/)
  })

  test('answers stay local: reload clears selections (参考稿：回答不会保存)', async ({ page, request }) => {
    const { token } = await createConsentedParent(request)
    await setParentToken(page, token)
    await page.goto('/parent/checklist')
    await page.getByTestId('cl-opt-q1-yes').click()
    await expect(page.getByTestId('cl-opt-q1-yes')).toHaveAttribute('aria-checked', 'true')
    await page.reload()
    await expect(page.getByTestId('cl-opt-q1-yes')).toHaveAttribute('aria-checked', 'false')
    await expect(page.getByTestId('cl-result')).toHaveCount(0)
  })
})
