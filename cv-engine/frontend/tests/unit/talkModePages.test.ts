// 「和 Dr Minna 聊聊」模式选择框——页面接入 + 组件源码 + 词典钉。
// 仓库没有 @vue/test-utils（见 headerNav.test.ts / consentPage.test.ts），沿用
// 「读源码 + 词典」的做法不进 DOM；真正的点击 / 关闭 / 跳转行为由
// e2e/17-talk-mode-chooser.spec.ts 兜底。
//
// 定案要点（产品负责人，2026-12-25）：
//   - 全站四个同名「和 Dr Minna 聊聊」按钮弹同一个选择框（首页分钟卡 / 视频库
//     提示卡与看完引导卡 / 我的计划人像卡 / 音频页 quota 条与听完引导卡）；
//   - 首页 / 视频库原来的「有分钟去数字人、0 分钟直接去语音」分支下线，统一由
//     选择框承担：0 分钟时数字人置灰并写明原因，语音恒可点；
//   - 不是「聊聊」的按钮不动：通话准备页降级后的「继续语音聊天」、排队页按钮仍
//     直接去 /parent/voice。
import { existsSync, readFileSync } from 'node:fs'
import { join, resolve } from 'node:path'
import { describe, expect, it } from 'vitest'
import { baseMessages } from '../../src/i18n/messages'

const srcRoot = resolve(import.meta.dirname, '../../src')

/** 读源码；文件不存在时返回空串，让每条断言各自报红（RED 阶段的失败原因更具体）。 */
function src(relativePath: string): string {
  const file = join(srcRoot, relativePath)
  return existsSync(file) ? readFileSync(file, 'utf8') : ''
}

/** 取 `function name(...): void { ... }` 的函数体（单层缩进到收尾的顶格 `}`）。 */
function functionBody(source: string, name: string): string {
  const match = source.match(new RegExp(`\\nfunction ${name}\\([^)]*\\)[^\\n]*\\{([\\s\\S]*?)\\n\\}`))
  return match?.[1] ?? ''
}

type MsgNode = Record<string, unknown>

function deepGet(node: MsgNode, path: string): unknown {
  let value: unknown = node
  for (const part of path.split('.')) value = (value as MsgNode)[part]
  return value
}

function zh(path: string): unknown {
  return deepGet((baseMessages as Record<string, MsgNode>)['zh-CN'], path)
}

const CHOOSER_PATH = 'components/parent/TalkModeChooser.vue'
const chooserSrc = src(CHOOSER_PATH)
const tokensCss = src('styles/tokens.css')
const headerSrc = src('components/parent/ParentHeader.vue')
const routerSrc = src('router/index.ts')

// 四个页面 + 各自打开选择框的处理函数 + 页面上「和 Dr Minna 聊聊」按钮的个数
// （视频库：提示卡主按钮 + 看完引导卡按钮；音频页：quota 条按钮 + 听完引导卡按钮）。
const TALK_PAGES = [
  { page: 'HomePage', file: 'pages/parent/HomePage.vue', handlers: ['openTalk'], copyKey: 'parent.home.talkButton', buttons: 1 },
  { page: 'LibraryPage', file: 'pages/parent/LibraryPage.vue', handlers: ['openTalk'], copyKey: 'parent.library.guideTalk', buttons: 2 },
  { page: 'MyPlanPage', file: 'pages/parent/MyPlanPage.vue', handlers: ['openTalk'], copyKey: 'parent.audio.guideTalk', buttons: 1 },
  { page: 'AudioPage', file: 'pages/parent/AudioPage.vue', handlers: ['openTalk', 'guideTalk'], copyKey: 'parent.audio.guideTalk', buttons: 2 },
] as const

describe('TalkModeChooser 组件：居中卡片弹层（与 ParentHeader 弹层同款）', () => {
  it('组件文件存在', () => {
    expect(existsSync(join(srcRoot, CHOOSER_PATH)), CHOOSER_PATH).toBe(true)
  })

  it('role="dialog" + aria-modal="true"，标题有 id 并被 aria-labelledby 引用', () => {
    expect(chooserSrc).toContain('role="dialog"')
    expect(chooserSrc).toContain('aria-modal="true"')
    const titleId = chooserSrc.match(/aria-labelledby="([^"]+)"/)?.[1]
    expect(titleId, 'aria-labelledby 指向的 id').toBeTruthy()
    // 被引用的 id 落在标题元素上（标题文案取 parent.talkMode.title）。
    expect(chooserSrc).toMatch(new RegExp(`id="${titleId}"[^>]*>\\{\\{ t\\('parent\\.talkMode\\.title'\\) \\}\\}`))
  })

  it('按 Esc 关闭', () => {
    expect(chooserSrc).toContain(`'Escape'`)
  })

  it('点遮罩关闭', () => {
    expect(chooserSrc).toContain('@click.self')
  })

  it('取消按钮复用词典键 u.cancel（不另造键）', () => {
    expect(chooserSrc).toContain(`t('u.cancel')`)
  })

  it('组件里没有十六进制色值（颜色一律走 tokens.css）', () => {
    expect(chooserSrc).not.toMatch(/#[0-9a-fA-F]{3,8}\b/)
  })

  it('遮罩色取新令牌 --color-veil，值 = ParentHeader 弹层现用的那个 rgba（不复制字面量）', () => {
    const headerVeil = headerSrc.match(/\.ph-sheet-backdrop\s*\{[^}]*?background:\s*([^;]+);/)?.[1]?.trim()
    expect(headerVeil, 'ParentHeader .ph-sheet-backdrop background').toBeTruthy()
    expect(tokensCss).toContain(`--color-veil: ${headerVeil}`)
    expect(chooserSrc).toContain('background: var(--color-veil)')
    expect(chooserSrc).not.toContain(headerVeil as string)
  })

  it('卡片投影沿用 ParentHeader 弹层同款（经令牌 --shadow-sheet）', () => {
    const headerShadow = headerSrc.match(/\.ph-sheet\s*\{[^}]*?box-shadow:\s*([^;]+);/)?.[1]?.trim()
    expect(headerShadow, 'ParentHeader .ph-sheet box-shadow').toBeTruthy()
    expect(tokensCss).toContain(`--shadow-sheet: ${headerShadow}`)
    expect(chooserSrc).toContain('box-shadow: var(--shadow-sheet)')
  })

  it('卡片：底 --color-card、边框 --color-border、圆角 20px、最大宽 380–420px', () => {
    expect(chooserSrc).toContain('background: var(--color-card)')
    expect(chooserSrc).toContain('border: 1px solid var(--color-border)')
    expect(chooserSrc).toContain('border-radius: 20px')
    expect(chooserSrc).toMatch(/max-width:\s*(3[89]\d|4[01]\d|420)px/)
  })

  it('视觉主次：数字人实心（--color-primary / 字 --color-card），语音描边（1.5px --color-primary / 字 --color-primary-active）', () => {
    expect(chooserSrc).toContain('background: var(--color-primary)')
    expect(chooserSrc).toContain('border: 1.5px solid var(--color-primary)')
    expect(chooserSrc).toContain('color: var(--color-primary-active)')
  })

  it('置灰原因文字用 --color-warn', () => {
    expect(chooserSrc).toContain(`t('parent.talkMode.usedUp')`)
    expect(chooserSrc).toContain('color: var(--color-warn)')
  })
})

describe('四个页面：「和 Dr Minna 聊聊」先弹选择框，选择后再跳转', () => {
  for (const { page, file, handlers, copyKey, buttons } of TALK_PAGES) {
    const pageSrc = src(file)

    it(`${page}：挂了 TalkModeChooser，并把自己的剩余分钟传进去`, () => {
      expect(pageSrc, `${page} 引入 TalkModeChooser`).toContain(
        `import TalkModeChooser from '../../components/parent/TalkModeChooser.vue'`,
      )
      expect(pageSrc, `${page} 模板挂载`).toContain('<TalkModeChooser')
      expect(pageSrc, `${page} 传 open`).toContain(':open="talkOpen"')
      expect(pageSrc, `${page} 传剩余秒数`).toMatch(/:remaining-seconds="[a-zA-Z]+"/)
      expect(pageSrc, `${page} 关闭事件`).toContain('@close="talkOpen = false"')
    })

    it(`${page}：${buttons} 个「和 Dr Minna 聊聊」按钮全部只打开选择框`, () => {
      // 页面上渲染这句文案的按钮个数 = 绑定到「打开选择框」处理函数的按钮个数。
      expect(pageSrc.split(`{{ t('${copyKey}') }}`).length - 1, `${page} 聊聊按钮个数`).toBe(buttons)
      let bound = 0
      for (const handler of handlers) {
        bound += pageSrc.split(`@click="${handler}"`).length - 1
        // 处理函数只翻开关，不再直接 router.push。
        const body = functionBody(pageSrc, handler)
        expect(body, `${page}.${handler} 函数体`).toContain('talkOpen.value = true')
        expect(body, `${page}.${handler} 不得直接跳转`).not.toContain('router.push')
      }
      expect(bound, `${page} 绑定到打开函数的按钮个数`).toBe(buttons)
    })

    it(`${page}：选择后 router.push(talkModeTarget(mode))`, () => {
      expect(pageSrc).toContain(`import { talkModeTarget`)
      expect(pageSrc).toMatch(/router\.push\(talkModeTarget\(/)
      expect(pageSrc).toContain('@select="onTalkSelect"')
    })

    it(`${page}：不再有直接去 /parent/call-prep 或 /parent/voice 的跳转`, () => {
      expect(pageSrc).not.toMatch(/push\(\s*(\{ path: )?['"]\/parent\/(call-prep|voice)['"]/)
    })
  }

  it('首页 / 视频库的「有分钟去数字人、0 分钟直接去语音」分支已下线', () => {
    for (const file of ['pages/parent/HomePage.vue', 'pages/parent/LibraryPage.vue']) {
      const pageSrc = src(file)
      expect(pageSrc, file).not.toContain("remaining.value > 0 ? '/parent/call-prep' : '/parent/voice'")
      expect(pageSrc, file).not.toMatch(/remaining\.value\s*>\s*0/)
    }
  })

  it('不是「聊聊」的按钮不动：通话准备页降级后的「继续语音聊天」、排队页按钮仍直接去 /parent/voice', () => {
    for (const file of ['pages/parent/CallPrepPage.vue', 'pages/parent/QueuePage.vue']) {
      const pageSrc = src(file)
      expect(pageSrc, file).toContain(`router.push('/parent/voice')`)
      expect(pageSrc, file).not.toContain('TalkModeChooser')
    }
  })
})

describe('顶部导航只是隐藏两项：路由、页面、首页页内链接全部保留', () => {
  it('router 仍注册 /parent/audio 与 /parent/plan', () => {
    expect(routerSrc).toContain("path: '/parent/audio'")
    expect(routerSrc).toContain("path: '/parent/plan'")
  })

  it('首页通向听一听（/parent/audio）与我的计划（/parent/plan）的页内链接保留', () => {
    const homeSrc = src('pages/parent/HomePage.vue')
    expect(homeSrc).toContain("path: '/parent/audio'")
    expect(homeSrc).toContain("router.push('/parent/plan')")
    expect(homeSrc).toContain("t('parent.home.myPlan')")
    expect(homeSrc).toContain("t('parent.audio.listen')")
  })
})

describe('词典：parent.talkMode.* 三语齐全，zh-CN 逐字', () => {
  it('zh-CN 逐字取自定案原文', () => {
    expect(zh('parent.talkMode.title')).toBe('想怎么和 Dr Minna 聊聊？')
    expect(zh('parent.talkMode.kicker')).toBe('数字人视频通话用面对面分钟 · 语音对话免费')
    expect(zh('parent.talkMode.avatar')).toBe('数字人视频通话')
    expect(zh('parent.talkMode.avatarSub')).toBe('看得到 Dr Minna · 用面对面分钟')
    expect(zh('parent.talkMode.voice')).toBe('语音对话')
    expect(zh('parent.talkMode.voiceSub')).toBe('免费 · 不扣分钟')
    expect(zh('parent.talkMode.usedUp')).toBe('本月面对面分钟已用完')
  })

  it('en-US / zh-TW 七个键都有非空译文', () => {
    const KEYS = ['title', 'kicker', 'avatar', 'avatarSub', 'voice', 'voiceSub', 'usedUp']
    for (const locale of ['en-US', 'zh-TW'] as const) {
      for (const key of KEYS) {
        const value = deepGet((baseMessages as Record<string, MsgNode>)[locale], `parent.talkMode.${key}`)
        expect(typeof value === 'string' && value.trim().length > 0, `${locale} parent.talkMode.${key}`).toBe(true)
      }
    }
  })

  it('取消按钮复用的 u.cancel 三语都存在（ParentHeader 两处弹层也靠它）', () => {
    expect(zh('u.cancel')).toBe('取消')
    expect(deepGet((baseMessages as Record<string, MsgNode>)['en-US'], 'u.cancel')).toBe('Cancel')
    expect(deepGet((baseMessages as Record<string, MsgNode>)['zh-TW'], 'u.cancel')).toBe('取消')
  })
})
