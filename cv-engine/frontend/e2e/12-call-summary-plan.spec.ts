import { expect, test, type Page } from '@playwright/test'
import { createConsentedParent, setParentToken } from './helpers'

// ---------------------------------------------------------------------------
// B5 · call-summary → 参考版「记下计划」（d10 / m07）钉死三条：
//   1) 沉浸式版式：无站点 header（参考稿 d10/m07 无导航），人像卡 +
//      对话气泡 + 一句话计划卡 + 主/描边双按钮 + 「本次通话详情」折叠卡。
//   2) 保存红线：计划只在家长显式点击「记下来」时写入——本 spec 拦截
//      /plans 的 POST 并断言请求体（opt_in_confirmed: true、detail=计划行）；
//      「这次不保存」绝不发任何 /plans 请求。
//   3) AI 镜像：复盘报告就绪后，气泡显示 summary_zh 首句、计划行预填
//      next_step_try（后台异步生成，页面用 404→轮询兜底）。
// 保存成功 → /parent/plan；不保存 → /parent（replace，返回键不回小结页）。
// 报告/计划接口用路由拦截合成（真实报文格式），账本走真实 e2e 后端。
// ---------------------------------------------------------------------------

const REPORT_FIXTURE = {
  report_id: 'rep_b5',
  session_id: 'sess_b5',
  status: 'ready',
  report_status: 'ready',
  created_at: '2026-12-24T12:00:00Z',
  style_check_passed: true,
  core_concern: '孩子睡前总是拖拖拉拉。',
  empathy_affirmation: '你已经很用心地在找办法了。',
  next_step_try: '明早和孩子玩五分钟猜动物叫声的游戏',
  summary_zh: '这次妈妈聊到孩子睡前的拖拉问题，我们约好明天早上先玩五分钟猜动物叫声的小游戏。',
  style_reasons: [],
}

const SUMMARY_URL = '/parent/call-summary?session_id=sess_b5&duration_seconds=120'

let planPostCount = 0
/** 最近一次拦截到的 POST /plans 请求体（红线断言用）。 */
let lastPlanPost: Record<string, unknown> | null = null

/** 合成报告接口（GET pending→ready / POST queued）与 /plans 保存计数。
 * 只拦这两条窄路径，账本等其他请求照走真实 e2e 后端。 */
function stubReportAndPlans(page: Page, { reportReady = true } = {}) {
  planPostCount = 0
  lastPlanPost = null
  const json = (body: unknown) => ({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify(body),
  })
  void page.route('**/sessions/sess_b5/report', (route) => {
    if (route.request().method() === 'POST') {
      return route.fulfill(json({ queued: true, report_id: 'rep_b5', session_id: 'sess_b5', report_status: 'ready' }))
    }
    if (!reportReady) {
      return route.fulfill({ status: 404, contentType: 'application/json', body: '{"detail":{"code":"REPORT_NOT_FOUND"}}' })
    }
    return route.fulfill(json(REPORT_FIXTURE))
  })
  void page.route('**/business-api/api/v1/plans', (route) => {
    if (route.request().method() !== 'POST') return route.continue()
    planPostCount += 1
    lastPlanPost = route.request().postDataJSON() as Record<string, unknown>
    return route.fulfill(json({
      saved: true,
      plan: {
        id: 'plan_b5', session_id: 'sess_b5', title: '明早和孩子玩五分钟猜动物叫',
        detail: REPORT_FIXTURE.next_step_try, status: 'active', opt_in_confirmed: true,
        created_at: '2026-12-24T12:00:00Z', updated_at: null,
      },
    }))
  })
}

test.describe('B5 call-summary 记下计划', () => {
  let token = ''
  test.beforeAll(async ({ request }) => {
    const session = await createConsentedParent(request)
    token = session.token
  })

  test('沉浸式版式：无 header、气泡兜底文案、折叠详情、空计划校验', async ({ page }) => {
    // 报告未就绪（404）：轮询兜底走参考问句，且后台轮询不会中途预填计划行。
    await stubReportAndPlans(page, { reportReady: false })
    await setParentToken(page, token)
    await page.goto(SUMMARY_URL, { waitUntil: 'load' })

    // d10/m07 无站点导航；plan-capture 版式元素齐全。
    await expect(page.locator('.ph-root')).toHaveCount(0)
    await expect(page.locator('.avatar-label')).toHaveText('Dr Minna 的 AI 分身')
    await expect(page.locator('.bubble-text')).toContainText('你想让我把这个计划记下来吗')
    await expect(page.locator('.save-button')).toHaveText('记下来，下次接着聊')
    await expect(page.locator('.nosave-button')).toHaveText('这次不保存')
    await expect(page.locator('.plan-input')).toHaveValue('')

    // 旧指标折叠为「本次通话详情」，默认收起；展开后时长来自 duration_seconds=120。
    const details = page.locator('.details-card')
    await expect(details.locator('summary')).toHaveText(/本次通话详情/)
    await expect(details).not.toHaveAttribute('open')
    await details.locator('summary').click()
    await expect(details).toHaveAttribute('open')
    await expect(details.locator('.metric-value').first()).toHaveText('2:00')

    // 空计划直接点保存 → 只给提示，不发请求（红线：默认不写）。
    await page.locator('.save-button').click()
    await expect(page.locator('.notice.warn')).toHaveText('给方案起个名字。')
    expect(planPostCount).toBe(0)
  })

  test('报告就绪：气泡=summary 首句、计划预填 next_step_try、保存跳 /parent/plan', async ({ page }) => {
    await setParentToken(page, token)
    await stubReportAndPlans(page)
    await page.goto(SUMMARY_URL, { waitUntil: 'load' })

    await expect(page.locator('.bubble-text')).toContainText('这次妈妈聊到孩子睡前的拖拉问题')
    await expect(page.locator('.plan-input')).toHaveValue('明早和孩子玩五分钟猜动物叫声的游戏')

    await page.locator('.save-button').click()
    await page.waitForURL('**/parent/plan')
    expect(planPostCount).toBe(1)
    // 红线逐字断言：显式 opt-in 的请求体。
    expect(lastPlanPost?.opt_in_confirmed).toBe(true)
    expect(lastPlanPost?.detail).toBe(REPORT_FIXTURE.next_step_try)
    expect(lastPlanPost?.session_id).toBe('sess_b5')
  })

  test('「这次不保存」→ /parent，且绝不写 /plans', async ({ page }) => {
    await setParentToken(page, token)
    await stubReportAndPlans(page)
    await page.goto(SUMMARY_URL, { waitUntil: 'load' })

    await expect(page.locator('.plan-input')).toHaveValue('明早和孩子玩五分钟猜动物叫声的游戏')
    await page.locator('.nosave-button').click()
    await page.waitForURL('**/parent')
    expect(planPostCount).toBe(0)
  })

  test('报告未就绪（404 轮询）也照常可用：气泡兜底、计划可手填', async ({ page }) => {
    await setParentToken(page, token)
    await stubReportAndPlans(page, { reportReady: false })
    await page.goto(SUMMARY_URL, { waitUntil: 'load' })

    await expect(page.locator('.bubble-text')).toContainText('你想让我把这个计划记下来吗')
    await page.locator('.plan-input').fill('睡前先讲一本绘本')
    await page.locator('.save-button').click()
    await page.waitForURL('**/parent/plan')
    expect(planPostCount).toBe(1)
    // 手填路径同样必须显式 opt-in，且写入的正是家长敲的那句话。
    expect(lastPlanPost?.opt_in_confirmed).toBe(true)
    expect(lastPlanPost?.detail).toBe('睡前先讲一本绘本')
  })
})
