// 「和 Dr Minna 聊聊」模式选择框的纯逻辑（产品负责人定案 2026-12-25）。
// 全站四个同名「和 Dr Minna 聊聊」按钮不再直接跳转，先弹同一个选择框，再由
// 选项决定去向；首页/视频库原来的「有分钟去数字人、0 分钟直接去语音」分支随之
// 退役，「分钟用完」改由选择框承担：数字人视频通话置灰，语音对话恒可点。
// 这里直接测纯函数；页面接入与组件源码由 talkModePages.test.ts 钉。
import { describe, expect, it } from 'vitest'
import { baseMessages } from '../../src/i18n/messages'
import { talkModeOptions, talkModeTarget } from '../../src/utils/talkMode'

type MsgNode = Record<string, unknown>

function deepGet(node: MsgNode, path: string): unknown {
  let value: unknown = node
  for (const part of path.split('.')) value = (value as MsgNode)[part]
  return value
}

function modes(remainingSeconds: number | null): string[] {
  return talkModeOptions(remainingSeconds).map(option => option.mode)
}

function disabledOf(remainingSeconds: number | null, mode: string): boolean | undefined {
  return talkModeOptions(remainingSeconds).find(option => option.mode === mode)?.disabled
}

describe('talkModeOptions：恰好两个选项（数字人视频通话 / 语音对话）', () => {
  it('有分钟：顺序固定 avatar → voice，两项都可点', () => {
    expect(modes(20 * 60)).toEqual(['avatar', 'voice'])
    for (const option of talkModeOptions(20 * 60)) expect(option.disabled).toBe(false)
  })

  it('不足一分钟（剩 1 秒）也算有分钟：数字人不置灰', () => {
    expect(disabledOf(1, 'avatar')).toBe(false)
  })

  it('0 分钟：数字人 disabled，语音仍可点（选择框照常弹出，不替用户跳语音）', () => {
    expect(disabledOf(0, 'avatar')).toBe(true)
    expect(disabledOf(0, 'voice')).toBe(false)
    // 用完时仍是两个选项——不是只剩语音一项。
    expect(modes(0)).toEqual(['avatar', 'voice'])
  })

  it('账面为负（透支）同样视为用完', () => {
    expect(disabledOf(-30, 'avatar')).toBe(true)
  })

  it('null（分钟未知）：不置灰', () => {
    expect(disabledOf(null, 'avatar')).toBe(false)
  })

  it('语音对话免费：任何分钟数下都不置灰', () => {
    for (const seconds of [null, -30, 0, 1, 20 * 60]) {
      expect(disabledOf(seconds, 'voice'), `voice at ${seconds}`).toBe(false)
    }
  })

  it('每个选项带自己的标题 / 副标题词典键，且三语都有非空文案', () => {
    const keys = talkModeOptions(0).flatMap(option => [option.labelKey, option.subKey])
    expect(keys).toEqual([
      'parent.talkMode.avatar',
      'parent.talkMode.avatarSub',
      'parent.talkMode.voice',
      'parent.talkMode.voiceSub',
    ])
    for (const locale of ['zh-CN', 'en-US', 'zh-TW'] as const) {
      for (const key of keys) {
        const value = deepGet((baseMessages as Record<string, MsgNode>)[locale], key)
        expect(typeof value === 'string' && value.trim().length > 0, `${locale} ${key}`).toBe(true)
      }
    }
  })
})

describe('talkModeTarget：模式 → 去向', () => {
  it('avatar（数字人视频通话）→ /parent/call-prep，voice（语音对话）→ /parent/voice', () => {
    expect(talkModeTarget('avatar')).toBe('/parent/call-prep')
    expect(talkModeTarget('voice')).toBe('/parent/voice')
  })
})
