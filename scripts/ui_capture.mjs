#!/usr/bin/env node
// ui_capture.mjs — UI 对齐计划的截图对比工具（A3 入库版）。
// 前身：/tmp/minna_ui_audit/capture.mjs（审计一次性脚本）；本脚本只保留
// 「截我们站点」与「截客户参考站」两条路径，作为逐页前后对照的证据来源
// （实施计划约束 11）。
//
// 用法（在仓库根目录）：
//   # 我们站点（需要 vite dev server，默认 :5299，proxy 指向一个活着的 minna-core）
//   node scripts/ui_capture.mjs --out docs/plans/ui-align-20261224/evidence/task-A3/
//   # 指定别的站点/端口/已有 token：
//   node scripts/ui_capture.mjs --base http://localhost:5299 --token <jwt> --out screenshots/
//   # 客户参考站（07_WEBSITE replica dev server，默认 http://127.0.0.1:5173）：
//   node scripts/ui_capture.mjs --ref --out /tmp/ref_shots
//
// 输出：我们站点 → <out>/<route>-<desktop|mobile>.png（16 路由 × 2 视口）；
//       参考站   → <out>/ref-<page>-<desktop|mobile>.png。
// --out 默认为当前工作目录下的 screenshots/（建议总是显式传 --out）。
// 依赖：只依赖 cv-engine/frontend/node_modules 里的 playwright（createRequire
// 解析，无其他第三方依赖）。任何一页截图失败 → 退出码 1（summary 里可见）。
import { createRequire } from 'node:module'
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const HERE = path.dirname(fileURLToPath(import.meta.url))
const FE_DIR = path.resolve(HERE, '../cv-engine/frontend')
const FE_PKG = path.join(FE_DIR, 'package.json')
const STAFF_CREDENTIALS = path.join(FE_DIR, 'e2e/.staff-credentials.json')

const req = createRequire(FE_PKG)
const { chromium } = req('playwright')

// ---- CLI ----
const argv = process.argv.slice(2)
function flag(name) {
  const i = argv.indexOf(`--${name}`)
  return i >= 0 && argv[i + 1] && !argv[i + 1].startsWith('--') ? argv[i + 1] : undefined
}
const REF_MODE = argv.includes('--ref')
const BASE = flag('base') ?? 'http://localhost:5299'
const REF_BASE = flag('ref-base') ?? 'http://127.0.0.1:5173'
const TOKEN = flag('token')
const OUT = path.resolve(flag('out') ?? 'screenshots')

if (argv.includes('--help') || argv.includes('-h')) {
  console.log(fs.readFileSync(new URL(import.meta.url), 'utf8').split('\n').slice(0, 22).join('\n'))
  process.exit(0)
}

// ---- 路由表（与 e2e/11-mobile-overflow.spec.ts 保持同一份清单） ----
// parent = 家长首页；login/consent 在 /login、/consent；其余在 /parent/<name>。
const OUR_ROUTES = [
  { name: 'login', path: '/login', auth: false },
  { name: 'consent', path: '/consent', auth: true },
  { name: 'parent', path: '/parent', auth: true },
  { name: 'chat', path: '/parent/chat', auth: true },
  { name: 'library', path: '/parent/library', auth: true },
  { name: 'articles', path: '/parent/articles', auth: true },
  { name: 'audio', path: '/parent/audio', auth: true },
  { name: 'toolbox', path: '/parent/toolbox', auth: true },
  { name: 'voice', path: '/parent/voice', auth: true },
  { name: 'call-prep', path: '/parent/call-prep', auth: true },
  { name: 'queue', path: '/parent/queue', auth: true },
  { name: 'call-summary', path: '/parent/call-summary', auth: true },
  { name: 'plan', path: '/parent/plan', auth: true },
  { name: 'emergency', path: '/parent/emergency', auth: true },
  { name: 'billing', path: '/parent/billing', auth: true },
  { name: 'account-data', path: '/parent/account-data', auth: true },
]

// 客户参考站（07_WEBSITE replica）的 hash 页面清单。
const REF_PAGES = [
  'home', 'signin', 'disclaimer', 'about', 'consent', 'chat', 'plan', 'category', 'video',
  'recordings', 'toolbox', 'manual-zones', 'manual-pride', 'manual-planb', 'manual-thermometer',
  'manual-schedule', 'tool', 'checklist', 'myplan', 'connection', 'help', 'admin',
]

const DESKTOP = { viewport: { width: 1440, height: 900 }, deviceScaleFactor: 1 }
const MOBILE = { viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, isMobile: true, hasTouch: true }
const VIEWPORTS = [['desktop', DESKTOP], ['mobile', MOBILE]]

async function assertReachable(url, hint) {
  try {
    await fetch(url, { signal: AbortSignal.timeout(5000) })
  } catch {
    console.error(`\n[ui_capture] 站点不可达：${url}`)
    console.error(hint)
    process.exit(1)
  }
}

async function provisionParent(base) {
  if (!fs.existsSync(STAFF_CREDENTIALS)) {
    console.error(`\n[ui_capture] 找不到 ops 凭据 ${STAFF_CREDENTIALS}；先跑一次 playwright e2e global-setup，或用 --token 直接给家长 JWT。`)
    process.exit(1)
  }
  const staff = JSON.parse(fs.readFileSync(STAFF_CREDENTIALS, 'utf8'))
  const api = `${base}/business-api/api/v1`
  const login = await fetch(`${api}/auth/password/login`, {
    method: 'POST',
    headers: { 'content-type': 'application/json' },
    body: JSON.stringify({ account: staff.ops.phone, password: staff.ops.password }),
  })
  if (!login.ok) throw new Error(`ops login failed ${login.status}`)
  const opsToken = (await login.json()).access_token
  const inv = await fetch(`${api}/admin/invites`, {
    method: 'POST',
    headers: { 'content-type': 'application/json', authorization: `Bearer ${opsToken}` },
    body: JSON.stringify({ school_id: 'sz_pilot', max_uses: 1, ttl_days: 1 }),
  })
  if (!inv.ok) throw new Error(`admin/invites failed ${inv.status}`)
  const code = (await inv.json()).code
  const phone = '17' + String(Math.floor(Math.random() * 1e9)).padStart(9, '0')
  const password = 'Aa' + String(Math.floor(Math.random() * 1e10)).padStart(10, '0')
  const reg = await fetch(`${api}/auth/register`, {
    method: 'POST',
    headers: { 'content-type': 'application/json' },
    body: JSON.stringify({ phone, country_code: '+86', password, invite_code: code }),
  })
  if (!reg.ok) throw new Error(`register failed ${reg.status}: ${await reg.text()}`)
  const { access_token: token } = await reg.json()
  const cons = await fetch(`${api}/consent/accept`, {
    method: 'POST',
    headers: { 'content-type': 'application/json', authorization: `Bearer ${token}` },
    body: JSON.stringify({}),
  })
  if (!cons.ok) throw new Error(`consent/accept failed ${cons.status}`)
  return token
}

async function shootOurs(page, url, file) {
  await page.goto(url, { waitUntil: 'load', timeout: 30000 })
  try {
    await page.waitForLoadState('networkidle', { timeout: 8000 })
  } catch {}
  await page.waitForTimeout(1500)
  await page.screenshot({ path: file, fullPage: true })
}

async function shootRef(page, pageName, file) {
  // replica 的页面是异步渲染完再挂 window.__SCREENS_LOADED__；先回 home 把
  // 标记立起来、清掉，再进目标页等标记重新出现（等不到则退回网络空闲兜底）。
  await page.goto(`${REF_BASE}/#/home`, { waitUntil: 'load' }).catch(() => {})
  try {
    await page.waitForFunction('window.__SCREENS_LOADED__ !== undefined', { timeout: 8000 })
  } catch {}
  await page.evaluate(() => { window.__SCREENS_LOADED__ = undefined })
  await page.goto(`${REF_BASE}/#/${pageName}`, { waitUntil: 'load', timeout: 30000 })
  try {
    await page.waitForFunction('window.__SCREENS_LOADED__ !== undefined', { timeout: 8000 })
  } catch {}
  try {
    await page.waitForLoadState('networkidle', { timeout: 8000 })
  } catch {}
  await page.waitForTimeout(1500)
  await page.screenshot({ path: file, fullPage: true })
}

const failed = []

// ---- 我们站点 ----
if (!REF_MODE) {
  await assertReachable(
    BASE,
    '先起前端 dev server，例如：cd cv-engine/frontend && MINNA_CORE_PROXY_TARGET=http://127.0.0.1:18118 npm run dev -- --host 127.0.0.1 --port 5299 --strictPort',
  )
  const token = TOKEN ?? (await provisionParent(BASE))
  console.log(`[ui_capture] parent token ready (${TOKEN ? 'provided' : 'provisioned via ops credentials'})`)

  fs.mkdirSync(OUT, { recursive: true })
  const browser = await chromium.launch()
  for (const [vpName, vpOptions] of VIEWPORTS) {
    const ctx = await browser.newContext(vpOptions)
    const page = await ctx.newPage()
    await page.addInitScript(
      ([k, v]) => window.localStorage.setItem(k, v),
      ['cyberverse.locale', 'zh-CN'],
    )
    for (const route of OUR_ROUTES) {
      // 登录页按「未登录」截（才是家长看到的样子）；其余路由 seed token。
      const file = path.join(OUT, `${route.name}-${vpName}.png`)
      try {
        if (route.auth) {
          await page.addInitScript(
            ([k, v]) => window.localStorage.setItem(k, v),
            ['minna_parent_token', token],
          )
        }
        await shootOurs(page, `${BASE}${route.path}`, file)
        console.log('OK', file)
      } catch (e) {
        failed.push(file)
        console.log('FAIL', `${BASE}${route.path}`, String(e).slice(0, 160))
      }
    }
    await ctx.close()
  }
  await browser.close()
}

// ---- 客户参考站 ----
if (REF_MODE) {
  await assertReachable(
    REF_BASE,
    '先起客户参考站 dev server（07_WEBSITE replica，默认 http://127.0.0.1:5173）',
  )
  fs.mkdirSync(OUT, { recursive: true })
  const browser = await chromium.launch()
  for (const [vpName, vpOptions] of VIEWPORTS) {
    const ctx = await browser.newContext(vpOptions)
    const page = await ctx.newPage()
    for (const p of REF_PAGES) {
      const file = path.join(OUT, `ref-${p}-${vpName}.png`)
      try {
        await shootRef(page, p, file)
        console.log('OK', file)
      } catch (e) {
        failed.push(file)
        console.log('FAIL', `${REF_BASE}/#/${p}`, String(e).slice(0, 160))
      }
    }
    await ctx.close()
  }
  await browser.close()
}

console.log(`\n[ui_capture] done: ${REF_MODE ? REF_PAGES.length * 2 : OUR_ROUTES.length * 2} shots -> ${OUT}`)
if (failed.length) {
  console.error(`[ui_capture] ${failed.length} shot(s) FAILED:`)
  for (const f of failed) console.error(`  - ${f}`)
  process.exit(1)
}
