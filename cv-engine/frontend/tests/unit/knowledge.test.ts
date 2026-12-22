import { describe, expect, it } from 'vitest'
import {
  buildHistoryWindow,
  containsEmoji,
  containsTechnicalLeak,
  isDeepRead,
  isDrMinnaCitations,
  parseEngineKnowledgeEvent,
  parseSseKnowledgeMeta,
  sanitizeCitations,
} from '../../src/services/knowledge'

// The sanitation red lines (Spec 18): no viking:// URIs, no .md filenames, no
// raw English slugs and no emoji ever reach the rendered parent surfaces.
describe('sanitizeCitations', () => {
  it('keeps clean citations and normalizes fields', () => {
    const out = sanitizeCitations([
      { title: '正面管教', section: '第三章', excerpt: '先连接，再纠正。', depth: 'L1', is_dr_minna: true },
    ])
    expect(out).toHaveLength(1)
    expect(out[0]).toEqual({
      title: '正面管教',
      section: '第三章',
      excerpt: '先连接，再纠正。',
      depth: 'L1',
      is_dr_minna: true,
    })
  })

  it('drops entries whose title carries technical leakage', () => {
    const out = sanitizeCitations([
      { title: 'viking://books/x.md', excerpt: '干净的摘要' },
      { title: 'some-english-slug-here', excerpt: '干净' },
    ])
    expect(out).toHaveLength(0)
  })

  it('strips emoji from section/excerpt instead of dropping the entry', () => {
    const out = sanitizeCitations([{ title: '好的标题', excerpt: '带 emoji 🙂 的摘要' }])
    expect(out).toHaveLength(1)
    expect(out[0].excerpt).toBe('带 emoji 的摘要')
    expect(out[0].title).toBe('好的标题')
  })

  it('drops short 2-3 segment kebab slugs like iy-ignore (D-F09-3)', () => {
    // The boundary ruling: ANY kebab slug in a citation is an internal leak.
    // `iy-*` book slugs are rejected at any segment count; generic slugs
    // stay at 3+ segments so real vocabulary like "time-out" survives.
    const out = sanitizeCitations([{ title: '好的标题', excerpt: '试试 iy-ignore 这个方法，孩子会平静下来。' }])
    expect(out).toHaveLength(1)
    expect(out[0].excerpt).toBeUndefined()
    expect(out[0].title).toBe('好的标题')
    // Non-iy two-segment words are ordinary parenting vocabulary.
    const keep = sanitizeCitations([{ title: '好的标题', excerpt: '给孩子一个 time-out 的冷静角。' }])
    expect(keep[0].excerpt).toContain('time-out')
  })

  it('caps the excerpt at 220 chars and tolerates non-arrays', () => {
    const long = '长'.repeat(400)
    const out = sanitizeCitations([{ title: 't', excerpt: long }])
    expect(out[0].excerpt!.length).toBeLessThanOrEqual(221) // 220 + ellipsis
    expect(out[0].excerpt!.endsWith('…')).toBe(true)
    expect(sanitizeCitations('not an array')).toEqual([])
    expect(sanitizeCitations([null, 42, 'x'])).toEqual([])
  })

  it('strips markdown noise and html from excerpts', () => {
    const out = sanitizeCitations([{ title: 't', excerpt: '# 标题\n**加粗** 内容' }])
    expect(out[0].excerpt).toBe('标题 加粗 内容')
  })
})

describe('leak detectors', () => {
  it.each([
    ['viking://books/x', true],
    ['第三章.md', true],
    ['parenting-sleep-training-guide', true],
    ['正常中文句子', false],
  ])('containsTechnicalLeak(%j) -> %j', (text, expected) => {
    expect(containsTechnicalLeak(text)).toBe(expected)
  })

  it('detects emoji including variation selectors', () => {
    expect(containsEmoji('🙂')).toBe(true)
    expect(containsEmoji('文字️')).toBe(true) // FE0F variation selector
    expect(containsEmoji('纯文字')).toBe(false)
  })
})

describe('parseSseKnowledgeMeta', () => {
  it('parses the bare brain frame (stage searching)', () => {
    expect(parseSseKnowledgeMeta({ minna_meta: { stage: 'searching', label: '检索育儿资料' } })).toEqual({
      stage: 'searching',
      label: '检索育儿资料',
    })
  })

  it('parses citations inside an OpenAI-style delta chunk', () => {
    const out = parseSseKnowledgeMeta({
      choices: [{ delta: { minna_meta: { stage: 'citations', citations: [{ title: '书名', depth: 'L2' }], latency_ms: 812, rewritten_query: true } } }],
    })
    expect(out?.stage).toBe('citations')
    expect(out?.citations).toHaveLength(1)
    expect(out?.latency_ms).toBe(812)
    expect(out?.rewritten_query).toBe(true)
  })

  it('resolves unknown stages and non-objects to null', () => {
    expect(parseSseKnowledgeMeta({ minna_meta: { stage: 'weird' } })).toBeNull()
    expect(parseSseKnowledgeMeta('text')).toBeNull()
    expect(parseSseKnowledgeMeta(null)).toBeNull()
  })
})

describe('parseEngineKnowledgeEvent', () => {
  it('maps kb_status to a searching event and sanitizes the label', () => {
    expect(parseEngineKnowledgeEvent({ type: 'kb_status', stage: 'searching', label: '育儿资料库' })).toEqual({
      kind: 'kb_status',
      stage: 'searching',
      label: '育儿资料库',
      citations: [],
    })
    expect(parseEngineKnowledgeEvent({ type: 'kb_status', label: 'viking://x.md' })?.label).toBe('')
  })

  it('maps citations events through the sanitation pass', () => {
    const out = parseEngineKnowledgeEvent({ type: 'citations', citations: [{ title: 't🙂', excerpt: 'x' }] })
    expect(out?.kind).toBe('citations')
    // The sanitizer STRIPS emoji (it does not drop the entry): title survives clean.
    expect(out?.citations).toEqual([{ title: 't', excerpt: 'x' }])
  })

  it('returns null for unknown types', () => {
    expect(parseEngineKnowledgeEvent({ type: 'transcript', text: 'hi' })).toBeNull()
  })
})

describe('buildHistoryWindow', () => {
  it('maps parent→user, everything else→assistant, caps length and content', () => {
    const turns = [
      { role: 'parent' as const, content: '一' },
      { role: 'minna' as const, content: '二' },
      { role: 'doctor' as const, content: '三' },
      { role: 'parent' as const, content: '  '.repeat(1) + '四' },
      { role: 'parent' as const, content: '五'.repeat(600) },
    ]
    const out = buildHistoryWindow(turns, 4)
    expect(out).toHaveLength(4) // keeps the last 4 of the non-blank turns
    expect(out[0]).toEqual({ role: 'assistant', content: '二' }) // minna -> assistant
    expect(out[1].role).toBe('assistant') // doctor -> assistant too
    expect(out[3].content.length).toBe(500)
  })
})

describe('depth helpers', () => {
  it('L2 is the deep read; the pill headline follows is_dr_minna', () => {
    expect(isDeepRead('L2')).toBe(true)
    expect(isDeepRead('L1')).toBe(false)
    expect(isDrMinnaCitations([{ title: 'a' }])).toBe(false)
    expect(isDrMinnaCitations([{ title: 'a', is_dr_minna: true }])).toBe(true)
  })
})
