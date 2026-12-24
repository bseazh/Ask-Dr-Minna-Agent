// tests/unit/disclaimerSections.test.ts
// C1（UI 对齐 07_WEBSITE d20/m14）：家长知情与确认书的内容常量钉。
// 文案唯一来源 = 07_WEBSITE/src/texts/d20-disclaimer.json（2026-12-24 已与
// m14-disclaimer.json 逐字节比对零漂移，20/20 条 SAME）；四条勾选项的
// 定义以 d20 屏源码（07_WEBSITE/src/disclaimer.tsx）为准：四只 checkbox
// 全部渲染在「六、您的确认」卡内，文案 c1→第一节（AI 工具非医疗）、
// c2→第二节（60 天存储）、c3→监护人身份确认（正文六节中没有对应节）、
// c4→第四节（删除权利）——全勾才能点「同意并继续」。
import { describe, expect, it } from 'vitest'
import {
  DISCLAIMER_ACKNOWLEDGMENTS,
  DISCLAIMER_INTRO,
  DISCLAIMER_SECTIONS,
} from '../../src/constants/disclaimerSections'

describe('disclaimerSections (C1, d20/m14 verbatim)', () => {
  it('exports exactly six sections s1..s6 in document order', () => {
    expect(DISCLAIMER_SECTIONS).toHaveLength(6)
    expect(DISCLAIMER_SECTIONS.map((section) => section.id)).toEqual([
      's1',
      's2',
      's3',
      's4',
      's5',
      's6',
    ])
  })

  it('keeps the six headings verbatim from texts/d20', () => {
    expect(DISCLAIMER_SECTIONS.map((section) => section.heading)).toEqual([
      '一、本平台是AI教育工具，不是医生，也不是心理治疗师',
      '二、您的对话将被存储60天，用于紧急情况下的安全审查',
      '三、周碧潾博士Dr Minna的审查范围是有限的',
      '四、您有权随时要求删除',
      '五、AI内容标识',
      '六、您的确认',
    ])
  })

  it('matches the reference paragraph counts (1 body per section, s6 is checkboxes only)', () => {
    const counts = DISCLAIMER_SECTIONS.map((section) => section.paragraphs.length)
    expect(counts).toEqual([1, 1, 1, 1, 1, 0])
    // d20 逐字正文的精确长度（字符数），漂移一字即红：
    const lengths = DISCLAIMER_SECTIONS.flatMap((section) =>
      section.paragraphs.map((paragraph) => paragraph.length),
    )
    expect(lengths).toEqual([177, 135, 177, 83, 56])
    for (const paragraph of DISCLAIMER_SECTIONS.flatMap((section) => section.paragraphs)) {
      expect(paragraph.trim().length).toBeGreaterThan(0)
    }
  })

  it('pins the opening fragment of every body verbatim (catches silent rewording)', () => {
    const bodies = DISCLAIMER_SECTIONS.flatMap((section) => section.paragraphs)
    const openings = [
      '本平台由AI数字人Dr Minna提供服务',
      '为在出现紧急安全信号时能够及时识别',
      '在60天存储期内，只有经明确授权的少数人员',
      '您可以随时要求删除您的对话记录和账户信息',
      '本平台生成的所有文字、语音和数字人视频内容',
    ]
    bodies.forEach((body, index) => {
      expect(body.startsWith(openings[index]), `body #${index + 1} opening`).toBe(true)
    })
  })

  it('gates exactly the four d20 checkboxes c1..c4, mapped per the d20 screen source', () => {
    expect(DISCLAIMER_ACKNOWLEDGMENTS.map((item) => item.id)).toEqual(['c1', 'c2', 'c3', 'c4'])
    // d20 source: checkboxes sit in the s6 card; c1→s1, c2→s2,
    // c3 = guardian-of-the-child confirmation (no numbered section), c4→s4.
    expect(DISCLAIMER_ACKNOWLEDGMENTS.map((item) => item.sectionId)).toEqual([
      's1',
      's2',
      null,
      's4',
    ])
  })

  it('keeps the four checkbox lines verbatim from texts/d20', () => {
    expect(DISCLAIMER_ACKNOWLEDGMENTS.map((item) => item.text)).toEqual([
      '我已阅读并理解上述内容，知晓本平台仅为AI教育工具，不提供医疗或心理诊断治疗。',
      '我理解并同意，我的对话将被存储60天，仅用于紧急安全审查目的。',
      '我确认我是所提供信息的儿童的父母或合法监护人，有权代表该儿童作出与本平台使用相关的同意。',
      '我知晓我有权随时撤回同意并要求删除我的数据。',
    ])
  })

  it('keeps the document title and the 致家长 intro card verbatim from texts/d20', () => {
    expect(DISCLAIMER_INTRO.title).toBe('家长知情与确认书——AI育儿教育平台（试点）')
    expect(DISCLAIMER_INTRO.to).toBe('致家长：')
    expect(DISCLAIMER_INTRO.intro).toBe(
      '在您开始使用Ask Dr Minna AI（“本平台”）之前，请阅读以下内容。本确认书的目的，是确保您理解本平台的性质、AI数字人的角色，以及您的对话将被如何处理。',
    )
  })
})
