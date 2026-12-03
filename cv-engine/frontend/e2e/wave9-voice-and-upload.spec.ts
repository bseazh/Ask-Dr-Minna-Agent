import { chromium, expect, test, type Page } from '@playwright/test'
import fs from 'node:fs'
import path from 'node:path'
import {
  BUSINESS,
  adminLoginApi,
  cleanupParent,
  createConsentedParent,
  randomPhone,
  setAdminRole,
  setAdminToken,
  setParentToken,
} from './helpers'

// Wave 9 acceptance (Spec 15 track 2):
//  1. /parent/voice renders the free-realtime badge, the ASR transcript log is
//     expanded by default with a hide/show toggle, the 8 preset chips still
//     send, and the face-to-face ledger is never deducted (zero-cost red line).
//  2. /admin/upload "universal intake" lane auto-detects AV files (kind /
//     duration / size), shows the three default-on switches (whitelist switch
//     ops-only), drives the four-stage pipeline card with real XHR progress,
//     keeps the transcript reader + inline media replay, and the retrieval
//     meta line reads 检索通道 <backend> · 延迟 <n> ms · 命中 <n> 条.
//     The ingest stage + viking:// URI depend on worker-be's /pipeline
//     endpoint which is not merged into this branch yet: those assertions run
//     conditionally (annotation note) instead of failing, per the task brief.
//  3. /parent/chat wears the cream + deep-green skin (no dark grid, no
//     internal "ASK DR MINNA · L1" header, no terminal-style send button).
// Screenshots land in docs/reports/screenshots/ as w9_*.png.
const OUT_DIR = path.resolve(new URL('.', import.meta.url).pathname, '../../../docs/reports/screenshots')
const FIXTURE_DIR = path.resolve(new URL('.', import.meta.url).pathname, 'fixtures')
const TTS_PROBE_WAV = path.resolve(FIXTURE_DIR, 'w10_tts_probe.wav')

test.use({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: 2 })

/** Unique-per-run titles so reruns append rows instead of colliding. */
const RUN = new Date().toISOString().replace(/[-:TZ.]/g, '').slice(8, 14)

async function openUploadCenter(page: Page, role = 'uploader'): Promise<void> {
  const token = await adminLoginApi(page.request, randomPhone(), role)
  await setAdminToken(page, token)
  await setAdminRole(page, role)
  await page.goto('/admin/upload')
  // Vite HMR keeps networkidle from firing; the renamed lane cards are the
  // readiness signal (Wave 9: 知识库文档 -> 全能入库).
  await expect(page.getByRole('tab', { name: /全能入库/ })).toBeVisible({ timeout: 20_000 })
}

test('voice page: free realtime badge, ASR log expanded with toggle, presets, zero deduction', async ({
  page,
  request,
}) => {
  const { token } = await createConsentedParent(page.request)
  await setParentToken(page, token)
  await page.goto('/parent/voice')

  // 温润绿色免费徽章 + 面对面额度行（不写死具体数值，结束前后对比即可）。
  // Wave 11 renames the line to month-scoped whole minutes.
  await expect(page.getByTestId('voice-free-badge')).toHaveText(
    '免费实时语音 · 不消耗每月 20 分钟面对面额度',
  )
  const balanceLine = page.locator('.voice-balance')
  await expect(balanceLine).toHaveText(/本月面对面剩余约 \d+ 分钟/, { timeout: 15_000 })
  const balanceBefore = await balanceLine.textContent()

  // 实时状态条 + 声波球 + mic 就绪。
  await expect(page.locator('.voice-status')).toBeVisible()
  await expect(page.getByTestId('voice-mic')).toBeEnabled({ timeout: 20_000 })

  // ASR 识别文字默认展开；「隐藏文字 / 显示文字」可切换。
  // Wave 10 M-D2: the toggle is a two-state pill (aria-pressed), expanded
  // by default, with 收起/展开实时文字 copy instead of a checkbox.
  const asrToggle = page.getByTestId('voice-asr-toggle')
  await expect(asrToggle).toHaveAttribute('aria-pressed', 'true')
  await expect(asrToggle).toContainText('收起实时文字')
  await asrToggle.click()
  await expect(asrToggle).toHaveAttribute('aria-pressed', 'false')
  await expect(page.locator('.voice-log--dimmed')).toBeVisible()
  await asrToggle.click()
  await expect(asrToggle).toHaveAttribute('aria-pressed', 'true')

  // Headless Chromium 没有麦克风：点「开始实时语音通话」走 getUserMedia 拒绝
  // 路径，授权提示卡必须出现（真实浏览器里这里是 WebRTC 全双工通道）。
  await page.getByTestId('voice-mic').click()
  await expect(page.locator('.mic-note')).toBeVisible({ timeout: 15_000 })

  // 8 个常见困扰快捷气泡仍可一键发送。
  await expect(page.locator('.rail-chip')).toHaveCount(8)
  await page.locator('.rail-chip').first().click()
  await expect(page.locator('.bubble-parent').first()).toBeVisible({ timeout: 20_000 })

  // 零扣费红线：realtime 从未建立成功、VAD 从未计费，面对面额度分文不动。
  const balanceAfter = (await balanceLine.textContent()) ?? ''
  expect(balanceAfter, 'voice page must not spend face-to-face minutes').toBe(balanceBefore)
  const ledger = await request.get(`${BUSINESS}/ledger/me`, {
    headers: { Authorization: `Bearer ${token}` },
  })
  const remaining = ((await ledger.json()) as { remaining_seconds: number }).remaining_seconds
  expect(remaining, 'ledger untouched by the realtime voice page').toBeGreaterThan(0)
  // The balance line reads whole minutes since Wave 11 — compare in the same
  // unit instead of raw seconds.
  expect(Math.ceil(remaining / 60).toString(), 'no seconds spent').toBe(
    (balanceBefore ?? '').replace(/\D+/g, ''),
  )

  fs.mkdirSync(OUT_DIR, { recursive: true })
  await page.screenshot({ path: `${OUT_DIR}/w9_voice_realtime.png` })
  await cleanupParent(request, token)
})

test('upload center: universal intake drives the 4-stage pipeline for an AV file', async ({ page }) => {
  await openUploadCenter(page, 'ops')

  // 四品类切换卡（Wave 9 改名）。
  await expect(page.getByRole('tab', { name: /全能入库/ })).toContainText('全能入库')
  await expect(page.getByRole('tab', { name: /仅发育儿视频/ })).toBeVisible()
  await expect(page.getByRole('tab', { name: /仅发放松音频/ })).toBeVisible()
  await expect(page.getByRole('tab', { name: /实用工具箱/ })).toBeVisible()

  // ops 可见白名单开关且默认勾选（3 开关默认全勾）。
  const autoPublish = page.getByTestId('kb-auto-publish')
  await expect(autoPublish).toBeChecked()
  await expect(page.getByText('直接发布入白名单，家长端立即可问')).toBeVisible()
  await expect(page.getByText('自动抽取音轨，百炼 ASR 转写并写入知识库')).toBeVisible()
  await expect(page.getByText('同步发布到家长端内容库')).toBeVisible()

  // 主模式拖入 mp4：自动识别类型 / 时长 / 大小。
  const kbPanel = page.getByTestId('kb-panel')
  await kbPanel
    .locator('.dropzone input[type="file"]')
    .setInputFiles(path.join(FIXTURE_DIR, 'w8_tiny_video.mp4'))
  await expect(kbPanel.locator('.picked-meta').first()).toHaveText('视频')
  await expect(kbPanel.locator('.picked-meta').nth(1)).toContainText(/时长 \d+:\d\d/)
  await expect(kbPanel.locator('.picked-size')).toContainText(/MB/)

  // 右侧 4 阶段流水线卡常显。
  const pipe = page.getByTestId('kb-pipeline')
  await expect(pipe.locator('.pipe-step')).toHaveCount(4)

  await kbPanel.getByLabel('标题').fill(`W9 实时语音示范课 ${RUN}`)
  await kbPanel.getByPlaceholder('例如：Dr Minna 官方教学包 2026').fill('E2E 内部测试授权 2026')
  await kbPanel.getByRole('button', { name: /上传并进入解析/ }).click()

  // ① XHR 真实字节进度停 100%。
  await expect(page.locator('.progress-label').first()).toHaveText(/100%/, { timeout: 30_000 })
  await expect(pipe.locator('.pipe-stage--upload.pipe-step--done')).toBeVisible({ timeout: 20_000 })

  // 转写 Markdown 阅读区 + 原视频当场回放。
  await expect(page.locator('.transcript-box')).toBeVisible()
  await expect(kbPanel.locator('video.preview-player')).toBeVisible({ timeout: 20_000 })

  // 检索统计语序（Wave 9 修复）：检索通道 <backend> · 延迟 <n> ms · 命中 <n> 条。
  await page.getByRole('button', { name: /用这段内容立即试检索/ }).click()
  await page.getByTestId('upload-center-probe-input').fill('孩子半夜哭闹怎么办')
  await page.getByTestId('upload-center-probe-run').click()
  const meta = page.locator('.probe-box .search-meta')
  await expect(meta).toBeVisible({ timeout: 20_000 })
  await expect(meta).toContainText(/检索通道 \S+ · 延迟 \d+ ms · 命中 \d+ 条/)
  await expect(meta).not.toContainText('延迟 ms')
  await expect(meta).not.toContainText('命中 条')

  // 条件断言：② 转写与 ④ 入库依赖 worker-be 的 ffmpeg+ASR /pipeline 端点，
  // 尚未合入当前分支；降级路径下仅当 OpenViking 在线且解析完成才会到 ④。
  const ingested = await pipe
    .locator('.pipe-stage--ingest.pipe-step--done')
    .waitFor({ state: 'visible', timeout: 30_000 })
    .then(() => true)
    .catch(() => false)
  if (ingested) {
    await expect(page.locator('.pipe-uri')).toContainText('viking://')
  } else {
    test.info().annotations.push({
      type: 'issue',
      description:
        'ingest stage not reached: worker-be /pipeline + AV transcription not merged on this branch; degraded preview polling stays below stage ④',
    })
  }

  fs.mkdirSync(OUT_DIR, { recursive: true })
  await page.screenshot({ path: `${OUT_DIR}/w9_upload_center_av.png` })
})

test('upload center: non-ops uploader hides the whitelist switch and docs skip transcription', async ({
  page,
}) => {
  await openUploadCenter(page, 'uploader')

  // 非 ops：白名单开关不渲染，显示自动进审核队列说明。
  await expect(page.getByTestId('kb-auto-publish')).toHaveCount(0)
  await expect(page.getByText('普通上传员上传后自动进入审核队列，由 ops 审核发布。')).toBeVisible()

  const kbPanel = page.getByTestId('kb-panel')
  await kbPanel
    .locator('.dropzone input[type="file"]')
    .setInputFiles(path.join(FIXTURE_DIR, 'w8_knowledge_doc.txt'))
  // 文档无音轨：媒体类型标记为文档，同步发布开关禁用。
  await expect(kbPanel.locator('.picked-meta').first()).toHaveText('文档')
  await expect(kbPanel.locator('.switch-item--off')).toBeVisible()

  await kbPanel.getByLabel('标题').fill(`W9 知识文档 ${RUN}`)
  await kbPanel.getByPlaceholder('例如：Dr Minna 官方教学包 2026').fill('E2E 内部测试授权 2026')
  await kbPanel.getByRole('button', { name: /上传并进入解析/ }).click()
  await expect(page.locator('.progress-label').first()).toHaveText(/100%/, { timeout: 30_000 })

  // ② 对无音轨文档标记跳过；③ 结构化是否完成取决于解析 worker（条件断言，
  // 与 ④ 同理待 worker-be 的 pipeline 端点合入后转硬断言）。
  await expect(page.locator('.pipe-stage--transcribe.pipe-step--skipped')).toBeVisible({
    timeout: 30_000,
  })
  const structured = await page
    .locator('.pipe-stage--structure.pipe-step--done')
    .waitFor({ state: 'visible', timeout: 30_000 })
    .then(() => true)
    .catch(() => false)
  if (!structured) {
    test.info().annotations.push({
      type: 'issue',
      description: 'structuring stage not confirmed: degraded preview polling did not surface extracted text in time',
    })
  }
})

test('text chat: cream + deep-green skin, no dark grid, no internal L1 header', async ({
  page,
  request,
}) => {
  const { token } = await createConsentedParent(page.request)
  await setParentToken(page, token)
  await page.goto('/parent/chat')

  const shell = page.locator('.chat-page')
  await expect(shell).toBeVisible()
  // 奶油白底 #f6f4ec（不再是深黑网格）。
  expect(await shell.evaluate(el => getComputedStyle(el).backgroundColor)).toBe('rgb(246, 244, 236)')
  // 内部技术标头已移除。
  // Wave 10 M-A2 adds the cream ParentHeader brand; only the old uppercase
  // tech kicker must stay gone (exact case-sensitive match).
  await expect(page.getByText('ASK DR MINNA', { exact: true })).toHaveCount(0)
  await expect(shell).not.toContainText('L1')
  // 圆角深绿发送按钮（#3f7a5e，替代终端风 [ 发送 ]）。
  const send = page.locator('.chat-send')
  await expect(send).toBeVisible()
  expect(await send.evaluate(el => getComputedStyle(el).backgroundColor)).toBe('rgb(63, 122, 94)')
  // 8 大高频预设卡与 0 / 500 字数统计保留。
  await expect(page.locator('.preset-card')).toHaveCount(8)
  await expect(page.locator('.chat-count')).toHaveText('0 / 500')

  fs.mkdirSync(OUT_DIR, { recursive: true })
  await page.screenshot({ path: `${OUT_DIR}/w9_text_chat_cream.png` })
  await cleanupParent(request, token)
})

// ---------------------------------------------------------------------------
// TTS fallback regression (client_tts_fallback contract): a degraded voice
// turn must never come back silent — the reply text is read aloud by the
// device and a soft notice says so. speechSynthesis has no engine under
// headless Chromium (onend never fires), so the assertion is the notice UI,
// not the actual audio.
//
// The fake mic needs chromium launch flags (--use-file-for-fake-audio-capture
// looping w10_tts_probe.wav: 0.8s of tone, then silence past vadSilenceMs —
// exactly what a real parent does when speaking). WebAudio-synthesised
// streams are not an option: headless MediaRecorder silently fails to record
// them. Because launchOptions cannot be scoped to one test, this case boots
// its own browser so the rest of the file keeps its denied-mic behaviour.
// ---------------------------------------------------------------------------

test.describe('voice turn tts fallback', () => {
  test('client_tts_fallback reply surfaces the on-device TTS notice', async ({ request }) => {
    const { token } = await createConsentedParent(request)

    const browser = await chromium.launch({
      args: [
        '--use-fake-ui-for-media-stream',
        '--use-fake-device-for-media-stream',
        `--use-file-for-fake-audio-capture=${TTS_PROBE_WAV}`,
      ],
    })
    try {
      const page = await browser.newPage({ locale: 'zh-CN' })
      await setParentToken(page, token)

      // The E2E box has no realtime engine to dial: kill RTCPeerConnection so
      // the composable picks the VAD engine and the turn loop actually runs.
      await page.addInitScript(() => {
        ;(window as unknown as Record<string, unknown>).RTCPeerConnection = undefined
      })

      // Mock the current voice-turn contract: degraded synthesis, text only.
      await page.route('**/api/v1/voice/session/turn', route =>
        route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify({
            audio_b64: '',
            tts_backend: 'client_tts_fallback',
            reply_text: '测试兜底朗读',
            parent_text: '你好',
            session_id: 'e2e_tts_fallback',
            remaining_seconds: 900,
          }),
        }),
      )

      // Same origin as baseURL in playwright.config.ts (manual launch bypasses
      // the baseURL fixture).
      await page.goto('http://127.0.0.1:5199/parent/voice')
      await expect(page.getByTestId('voice-mic')).toBeEnabled({ timeout: 20_000 })
      await page.getByTestId('voice-mic').click()

      // VAD timeline: 0.8s loud tone starts capture, 1.3s into the silence the
      // auto-stop submits the turn; the mocked response lands right after.
      const notice = page.getByTestId('voice-tts-notice')
      await expect(notice).toBeVisible({ timeout: 20_000 })
      await expect(notice).toContainText('设备朗读')

      // The reply text still reaches the transcript while the audio is absent.
      await expect(page.getByText('测试兜底朗读').first()).toBeVisible({ timeout: 10_000 })
    } finally {
      await browser.close()
    }

    await cleanupParent(request, token)
  })
})
