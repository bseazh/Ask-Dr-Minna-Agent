// WP6.1 (Spec MEM-1 / DATA-2 / OPS-3): the parent account-data page and the
// schools workbench additions.
// - the memory switch reads the real per-parent flag, persists a flip, and
//   honestly says the deployment master switch is off (G-18 wording);
// - a delete request submits into the ops queue, shows in the history, a
//   double click still yields exactly one request (D-F14-1), and a same-type
//   open request disables the button (no duplicate submissions);
// - the header account menu carries the entry point;
// - the schools table gains the threshold input (blank = default 3), the
//   over-threshold badge, and a real CSV download.
import { expect, test } from '@playwright/test'
import { createConsentedParent, setParentToken, staffLogin } from './helpers'

test.use({ locale: 'zh-CN' })

async function gotoAccountData(page: Parameters<typeof setParentToken>[0], token: string): Promise<void> {
  await setParentToken(page, token)
  await page.goto('/parent/account-data')
  await expect(page.getByTestId('ad-memory-card')).toBeVisible({ timeout: 15_000 })
}

test('memory switch reads, flips and persists the per-parent choice', async ({ page, request }) => {
  const { token } = await createConsentedParent(request)
  await gotoAccountData(page, token)

  // Fresh account: missing row = ON, and the master-off note is honest.
  const card = page.getByTestId('ad-memory-card')
  await expect(card).toContainText('已开启')
  await expect(page.getByTestId('ad-memory-master-off')).toBeVisible()

  // Flip off -> the knob text and the aria state follow.
  await page.getByTestId('ad-memory-switch').click()
  await expect(page.getByTestId('ad-memory-switch')).toContainText('已关闭')
  await expect(page.getByTestId('ad-memory-switch')).toHaveAttribute('aria-pressed', 'false')

  // The choice survives a reload (PUT persisted server-side).
  await page.reload()
  await expect(page.getByTestId('ad-memory-switch')).toContainText('已关闭', { timeout: 15_000 })

  // Flip back on for a clean exit state.
  await page.getByTestId('ad-memory-switch').click()
  await expect(page.getByTestId('ad-memory-switch')).toContainText('已开启')
})

test('delete request submits, lands in history and blocks duplicates', async ({ page, request }) => {
  const { token } = await createConsentedParent(request)
  await gotoAccountData(page, token)

  // D-F14-1 manual acceptance #2 (double click): an impatient double click on
  // 申请删除我的数据 must still yield exactly ONE request.
  await page.getByTestId('ad-request-delete').dblclick()
  await expect(page.getByTestId('ad-request-note')).toContainText('申请删除我的数据')
  await expect(page.getByTestId('ad-request-note')).toContainText('已提交')
  await expect(page.getByTestId('ad-request-list')).toContainText('待受理')

  // The open request disables its own button; the export one stays usable.
  await expect(page.getByTestId('ad-request-delete')).toBeDisabled()
  await expect(page.getByTestId('ad-request-export')).toBeEnabled()

  // And the block survives a reload — it comes from the server, not local state.
  await page.reload()
  await expect(page.getByTestId('ad-request-delete')).toBeDisabled({ timeout: 15_000 })
  const list = page.getByTestId('ad-request-list')
  await expect(list).toContainText('待受理')
  // Exactly one 待受理 row: the double click never became a second request.
  expect(await list.locator('text=待受理').count()).toBe(1)
})

test('header account menu links to the account-data page', async ({ page, request }) => {
  const { token } = await createConsentedParent(request)
  await setParentToken(page, token)
  await page.goto('/parent')
  await page.getByTestId('ph-account').click()
  await page.getByTestId('ph-account-data').click()
  await expect(page).toHaveURL(/\/parent\/account-data$/)
  await expect(page.getByTestId('ad-memory-card')).toBeVisible({ timeout: 15_000 })
})

test('schools workbench edits the threshold and exports the CSV', async ({ page, request }) => {
  const opsToken = await staffLogin(request, 'ops')
  await page.addInitScript(
    ([key, value]) => window.localStorage.setItem(key, value),
    ['minna_admin_token', opsToken],
  )
  await page.addInitScript(
    ([key, value]) => window.localStorage.setItem(key, value),
    ['cyberverse.locale', 'zh-CN'],
  )
  await page.goto('/admin/schools')
  const input = page.getByTestId('schools-threshold-sz_pilot')
  await expect(input).toBeVisible({ timeout: 15_000 })

  // Raise the threshold: the note names the school and the effective value.
  await input.fill('10')
  await input.press('Enter')
  await page.getByRole('button', { name: '保存' }).first().click()
  await expect(page.getByTestId('schools-threshold-note')).toContainText('sz_pilot')
  await expect(page.getByTestId('schools-threshold-note')).toContainText('10')

  // Reset to the default 3: blank input means reset, value reflects 3 after refresh.
  await input.fill('')
  await page.getByRole('button', { name: '保存' }).first().click()
  await expect(page.getByTestId('schools-threshold-note')).toContainText('默认 3')
  await expect(page.getByTestId('schools-threshold-sz_pilot')).toHaveValue('3')

  // The export button downloads a real CSV file.
  const downloadPromise = page.waitForEvent('download')
  await page.getByTestId('schools-export-csv').click()
  const download = await downloadPromise
  expect(download.suggestedFilename()).toBe('school-summary.csv')
})
