import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, expect, it } from 'vitest'
import { baseMessages } from '../../src/i18n/messages'

// C2 地基测试（UI 对齐 07_WEBSITE d07/m04「认识 Dr Minna」页）：
// ① 文案逐字 —— zh 的 parent.about.* 必须与客户 approved strings
//    （07_WEBSITE/src/texts/d07-about.json、m04-about.json）完全一致（约束 1）；
// ② 颜色纪律 —— 页面组件零十六进制字面量（约束 2，d07 采样的两色已入 tokens.css）；
// ③ 联系条与全站 Footer 同源 —— 电话/WhatsApp 号码逐字一致（d07.contact2/3 = d05）。
// 文件文本断言，不进 DOM —— 快且稳；页面级视觉由 e2e 截图对比兜底。
const frontendRoot = resolve(import.meta.dirname, '../..')
const pageSource = readFileSync(`${frontendRoot}/src/pages/parent/AboutPage.vue`, 'utf8')
const tokensCss = readFileSync(`${frontendRoot}/src/styles/tokens.css`, 'utf8')

type MsgNode = Record<string, unknown>

function aboutBlock(locale: string): MsgNode {
  const parent = (baseMessages as Record<string, MsgNode>)[locale]!.parent as MsgNode
  return parent.about as MsgNode
}

const ZH_ABOUT = {
  title: '认识 Dr Minna',
  name: 'Dr Minna Chau',
  sub: '临床儿童心理学家 · Sprout in Motion 创办人',
  para: 'Dr Minna 和孩子、青少年及家庭一起工作超过 20 年，服务过香港、澳门、内地和美国的家庭，也为大湾区超过 100 所国际学校的家长和老师办过讲座。',
  specialtyTitle: '专长',
  specialty1: 'ADHD、自闭症谱系（ASD）、特殊学习困难',
  specialty2: '儿童和青少年的焦虑、情绪和行为问题',
  specialty3: '亲子互动、家长辅导',
  credentialTitle: '资历',
  credential1: '美国俄亥俄大学临床心理学博士',
  credential2: '香港临床心理学家协会认可名册注册临床心理学家',
  credential3: '香港心理学会临床心理学部正式会员',
  credential4: '澳门注册心理治疗师',
  contactTitle: '联系 Dr Minna',
  contactPhone: '电话 +852 2563 4800',
  contactWhatsapp: 'WhatsApp +852 6022 9088',
  back: '返回',
} as const

describe('C2 about 页（d07/m04 逐字文案与 token 纪律）', () => {
  it('zh 文案与参考 approved strings（texts/d07-about.json、m04-about.json）逐字一致', () => {
    const zh = aboutBlock('zh-CN')
    for (const [key, value] of Object.entries(ZH_ABOUT)) {
      expect(zh[key], `parent.about.${key}`).toBe(value)
    }
  })

  it('三语 parent.about.* 键集合同构（缺一即白屏/裸 key）', () => {
    const keys = ['zh-CN', 'en-US', 'zh-TW'].map(aboutBlock).map(block => Object.keys(block).sort())
    expect(keys[0]).toEqual(keys[1])
    expect(keys[0]).toEqual(keys[2])
  })

  it('页面组件零十六进制字面量（颜色只走 token，约束 2）', () => {
    const hexLiterals = pageSource.match(/#[0-9a-fA-F]{6}\b/g) ?? []
    expect(hexLiterals, `AboutPage.vue 出现十六进制颜色 ${JSON.stringify(hexLiterals)}`).toEqual([])
  })

  it('d07 采样的联系条/返回钮两色已进 tokens.css（hex 只增在 token 文件一处）', () => {
    expect(tokensCss).toContain('--color-about-strip: #b4bfb0')
    expect(tokensCss).toContain('--color-about-back: #627361')
  })

  it('联系条电话/WhatsApp 与全站 Footer（d05/m02）同源逐字一致', () => {
    const zhFooter = (baseMessages as Record<string, MsgNode>)['zh-CN']!.parent as MsgNode
    const footerPhone = (zhFooter.footer as MsgNode).phone as string
    const zh = aboutBlock('zh-CN')
    for (const line of [zh.contactPhone, zh.contactWhatsapp]) {
      expect(footerPhone).toContain(line)
    }
  })
})
