// tests/unit/consentPage.test.ts
// B3 fix round 1 (2026-12-24 review Important): the consent H1 must follow
// the ACTIVE locale even after the policy payload has loaded. The first B3
// cut computed the H1 from policy.title_zh unconditionally, so en-US /
// zh-TW parents read a simplified-Chinese heading once /consent/latest
// resolved. The repo has no @vue/test-utils (see headerNav.test.ts), so the
// rule is pinned by source read + i18n dictionary, page behavior by the
// en-US e2e pin in e2e/03-consent-accept.spec.ts.
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, expect, it } from 'vitest'
import { baseMessages } from '../../src/i18n/messages'

const frontendRoot = resolve(import.meta.dirname, '../..')
// minna-core sits at the repo root, next to cv-engine/.
const repoRoot = resolve(frontendRoot, '../..')
const pageSrc = readFileSync(`${frontendRoot}/src/pages/parent/ConsentPage.vue`, 'utf8')
// The backend policy constants are the source the i18n values must mirror
// (the H1 is page chrome; the backend owns the approved policy wording).
const consentRouterSrc = readFileSync(
  `${repoRoot}/minna-core/minna/domains/auth_consent/router.py`,
  'utf8',
)

type MsgNode = Record<string, unknown>

function deepGet(node: MsgNode, path: string): unknown {
  let value: unknown = node
  for (const part of path.split('.')) value = (value as MsgNode)[part]
  return value
}

function title(locale: 'zh-CN' | 'en-US' | 'zh-TW'): string {
  const value = deepGet((baseMessages as Record<string, MsgNode>)[locale], 'parent.consent.title')
  expect(value, `messages missing parent.consent.title for ${locale}`).toBeTypeOf('string')
  return value as string
}

describe('B3 consent H1 locale rule (fix round 1)', () => {
  it('the page never renders the policy payload titles (locale must win)', () => {
    // The regression: a computed reading policy.title_zh / policy.title_en.
    expect(pageSrc).not.toMatch(/title_(zh|en)/)
    // Loading state AND loaded state both render the i18n title directly.
    const h1Count = pageSrc.match(/class="consent-title">\{\{ t\('parent\.consent\.title'\) \}\}/g)?.length ?? 0
    expect(h1Count, 'both h1 states must use the i18n title').toBe(2)
  })

  it('the three locale titles mirror the backend policy constants (drift guard)', () => {
    const zhConst = consentRouterSrc.match(/_CONSENT_TITLE_ZH = "([^"]+)"/)?.[1]
    const enConst = consentRouterSrc.match(/_CONSENT_TITLE_EN = "([^"]+)"/)?.[1]
    expect(zhConst, 'backend zh constant not found').toBeTruthy()
    expect(enConst, 'backend en constant not found').toBeTruthy()
    expect(title('zh-CN')).toBe(zhConst)
    expect(title('en-US')).toBe(enConst)
    // zh-TW is a real localization of its own (the backend payload has no
    // zh-TW field — one more reason the H1 must come from i18n).
    expect(title('zh-TW')).toBe('開始之前，請先讀一讀')
  })
})
