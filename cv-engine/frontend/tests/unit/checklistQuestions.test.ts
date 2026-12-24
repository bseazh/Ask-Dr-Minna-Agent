// tests/unit/checklistQuestions.test.ts
// C3 题库与统计测试（UI 对齐 07_WEBSITE，参考屏 d15 桌面 / m11 移动）。
// 仓库没有 @vue/test-utils，沿用 A1/A2 的做法：纯逻辑模块直接 import 测，
// 页面/路由接线读源码文本断言，页面级视觉由 e2e（15-checklist.spec.ts，
// 控制台合并后跑）兜底。
// 覆盖任务接口的四条硬要求：
//  1) TABS 三个 tab，顺序 = 参考 d15.tab1-3 / m11.tab1-3；
//  2) 桌面 4 题 / 移动 3 题 —— desktopOnly 的题在移动不渲染，多出的那题是
//     第 4 题「社交：孩子会注意其他孩子并一起玩」（m11 只有 3 张卡）；
//  3) 题干逐字 = texts/d15-checklist.json q1-q4（客户校对稿，不自造）；
//  4) 每题三选「会了 / 还没有 / 不确定」，「看结果」统计 = 会了 N / 待关注 M
//    （「还没有」「不确定」都算待关注，未答不计）。
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, expect, it } from 'vitest'
import {
  OPTIONS,
  QUESTIONS,
  TABS,
  TAB_TITLE_KEYS,
  summarizeChecklist,
  visibleQuestions,
  type ChecklistOptionId,
} from '../../src/constants/checklistQuestions'
import { baseMessages } from '../../src/i18n/messages'

const frontendRoot = resolve(import.meta.dirname, '../..')
const routerSrc = readFileSync(`${frontendRoot}/src/router/index.ts`, 'utf8')
const pageSrc = readFileSync(`${frontendRoot}/src/pages/parent/ChecklistPage.vue`, 'utf8')

type MsgNode = Record<string, unknown>

const LOCALES = ['zh-CN', 'en-US', 'zh-TW'] as const

function deepGet(node: MsgNode, path: string): unknown {
  let value: unknown = node
  for (const part of path.split('.')) value = (value as MsgNode)[part]
  return value
}

/** 任意 locale 下的 i18n 词值（缺 key 直接红）。 */
function msg(locale: (typeof LOCALES)[number], path: string): string {
  const value = deepGet((baseMessages as Record<string, MsgNode>)[locale], path)
  expect(value, `messages[${locale}] missing ${path}`).toBeTypeOf('string')
  return value as string
}

describe('C3 tab 结构（d15.tab1-3 / m11.tab1-3）', () => {
  it('TABS 三个 tab，顺序 = 发展里程碑 / ADHD / ASD', () => {
    expect(TABS).toEqual(['development', 'adhd', 'asd'])
  })

  it('tab 标题逐字 = 参考稿（zh-CN）', () => {
    expect(msg('zh-CN', TAB_TITLE_KEYS.development)).toBe('发展里程碑')
    expect(msg('zh-CN', TAB_TITLE_KEYS.adhd)).toBe('ADHD（专注力和活动量）')
    expect(msg('zh-CN', TAB_TITLE_KEYS.asd)).toBe('ASD（社交和沟通）')
  })

  it('三个 tab 共享同一题组（参考 replica：换 tab 只换高亮，不换题）', () => {
    const texts = TABS.map((tab) => QUESTIONS[tab].map((q) => q.text))
    expect(texts[0]).toEqual(texts[1])
    expect(texts[0]).toEqual(texts[2])
  })
})

describe('C3 题数：桌面 4 题 / 移动 3 题', () => {
  it('每个 tab 桌面渲染 4 题（visibleQuestions(isMobile=false)）', () => {
    for (const tab of TABS) {
      expect(QUESTIONS[tab], tab).toHaveLength(4)
      expect(visibleQuestions(tab, false), tab).toHaveLength(4)
    }
  })

  it('移动过滤 desktopOnly 后剩 3 题，且每个 tab 都如此', () => {
    for (const tab of TABS) {
      const mobile = visibleQuestions(tab, true)
      expect(mobile, tab).toHaveLength(3)
      expect(mobile.some((q) => q.desktopOnly), tab).toBe(false)
    }
  })

  it('桌面多出的一题是第 4 题「社交」（m11 没有这张卡）', () => {
    for (const tab of TABS) {
      const desktopOnly = QUESTIONS[tab].filter((q) => q.desktopOnly)
      expect(desktopOnly, tab).toEqual([
        {
          id: 'q4',
          text: '孩子会注意其他孩子并一起玩',
          textKey: 'parent.checklist.q4',
          categoryKey: 'parent.checklist.catSocial',
          desktopOnly: true,
        },
      ])
      expect(visibleQuestions(tab, true).map((q) => q.id), tab).toEqual(['q1', 'q2', 'q3'])
    }
  })
})

describe('C3 题干逐字（texts/d15-checklist.json q1-q4）', () => {
  it('题干与分类胶囊 = 客户校对稿原文', () => {
    expect(QUESTIONS.development.map((q) => q.text)).toEqual([
      '孩子会把大珠子串起来',
      '孩子和您交谈时至少来回两次',
      '您教过后，孩子会画圆圈',
      '孩子会注意其他孩子并一起玩',
    ])
    expect(QUESTIONS.development.map((q) => q.categoryKey)).toEqual([
      'parent.checklist.catMotor',
      'parent.checklist.catLanguage',
      'parent.checklist.catPreschool',
      'parent.checklist.catSocial',
    ])
    expect(msg('zh-CN', 'parent.checklist.catMotor')).toBe('动作')
    expect(msg('zh-CN', 'parent.checklist.catLanguage')).toBe('语言')
    expect(msg('zh-CN', 'parent.checklist.catPreschool')).toBe('学前能力')
    expect(msg('zh-CN', 'parent.checklist.catSocial')).toBe('社交')
  })

  it('题干的 i18n key 三语齐全（zh-CN 值 = 逐字稿）', () => {
    for (const question of QUESTIONS.development) {
      expect(msg('zh-CN', question.textKey)).toBe(question.text)
      for (const locale of LOCALES) {
        expect(msg(locale, question.textKey).length, `${locale} ${question.textKey}`).toBeGreaterThan(0)
      }
    }
  })
})

describe('C3 三选与「看结果」统计', () => {
  it('每题三选：会了 / 还没有 / 不确定（d15.opt-*-1/2/3 = m11 yes/no/unsure）', () => {
    expect(OPTIONS.map((option) => option.id)).toEqual(['yes', 'no', 'unsure'])
    expect(msg('zh-CN', 'parent.checklist.optYes')).toBe('会了')
    expect(msg('zh-CN', 'parent.checklist.optNo')).toBe('还没有')
    expect(msg('zh-CN', 'parent.checklist.optUnsure')).toBe('不确定')
  })

  it('统计：全答「会了」→ 会了 4 / 待关注 0', () => {
    expect(summarizeChecklist({ q1: 'yes', q2: 'yes', q3: 'yes', q4: 'yes' })).toEqual({
      done: 4,
      watch: 0,
    })
  })

  it('统计：「还没有」「不确定」都算待关注，未答不计', () => {
    const answers: Record<string, ChecklistOptionId> = {
      q1: 'yes',
      q2: 'no',
      q3: 'unsure',
    }
    // q2「还没有」+ q3「不确定」→ 待关注 2；q4 未答不计入任何一边。
    expect(summarizeChecklist(answers)).toEqual({ done: 1, watch: 2 })
    expect(summarizeChecklist({})).toEqual({ done: 0, watch: 0 })
  })

  it('统计只看答案映射本身（不随 tab / 版式变化）', () => {
    const answers: Record<string, ChecklistOptionId> = { q4: 'no' }
    expect(summarizeChecklist(answers)).toEqual({ done: 0, watch: 1 })
  })
})

describe('C3 页面接线（源码文本断言，e2e 由控制台合并后跑）', () => {
  it('路由注册 /parent/checklist → ChecklistPage，并进家长路由守卫与标题表', () => {
    expect(routerSrc).toContain("path: '/parent/checklist'")
    expect(routerSrc).toContain("import('../pages/parent/ChecklistPage.vue')")
    expect(routerSrc).toContain("'/parent/checklist',")
    expect(routerSrc).toContain("'/parent/checklist':")
  })

  it('页面渲染 tab / 题干 / 三选都走 i18n key，不硬编码文案', () => {
    expect(pageSrc).toContain('visibleQuestions(')
    expect(pageSrc).toContain('summarizeChecklist(')
    expect(pageSrc).toContain('TAB_TITLE_KEYS')
    expect(pageSrc).toContain('t(option.labelKey)')
    expect(pageSrc).toContain('t(question.textKey)')
  })

  it('约束 2：新页面不写十六进制颜色字面量（只准用 tokens.css 变量）', () => {
    const hexMatches = pageSrc.match(/#[0-9a-fA-F]{6}/g) ?? []
    expect(hexMatches, `ChecklistPage.vue 里出现 hex：${hexMatches.join(', ')}`).toEqual([])
  })

  it('desktopOnly 在移动真的不渲染（computed 过滤 + v-for，而非 CSS 藏）', () => {
    expect(pageSrc).toContain('visibleQuestions(activeTab.value, isMobileViewport.value)')
    expect(pageSrc).not.toContain('display: none')
  })
})
