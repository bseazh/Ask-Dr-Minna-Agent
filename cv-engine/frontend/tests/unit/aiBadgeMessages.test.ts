// tests/unit/aiBadgeMessages.test.ts
import { describe, expect, it } from 'vitest'
import { baseMessages } from '../../src/i18n/messages'

const LOCALES = ['zh-CN', 'zh-TW', 'en-US'] as const
const KEYS = ['label', 'generated', 'note'] as const
const BARE_KEY = /^[a-z]+\.[a-zA-Z.]+$/

describe('parent.aiBadge copy', () => {
  for (const locale of LOCALES) {
    it(`has every aiBadge string filled in for ${locale}`, () => {
      const block = (baseMessages as Record<string, Record<string, unknown>>)[locale] as {
        parent: { aiBadge: Record<string, unknown> }
      }
      for (const key of KEYS) {
        const value = block.parent.aiBadge[key]
        expect(typeof value).toBe('string')
        expect((value as string).trim().length).toBeGreaterThan(0)
        expect(value).not.toMatch(BARE_KEY)
      }
    })
  }

  it('keeps the three locales distinct where the languages differ', () => {
    const pick = (locale: string, key: string) =>
      ((baseMessages as Record<string, unknown>)[locale] as { parent: { aiBadge: Record<string, string> } }).parent.aiBadge[key]
    expect(pick('zh-CN', 'label')).not.toBe(pick('en-US', 'label'))
    expect(pick('zh-CN', 'label')).not.toBe(pick('zh-TW', 'label'))
    expect(pick('en-US', 'generated')).toBe('AI-generated')
  })
})
