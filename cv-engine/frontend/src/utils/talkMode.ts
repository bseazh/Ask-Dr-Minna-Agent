// 「和 Dr Minna 聊聊」模式选择框的纯逻辑（产品负责人定案，2026-12-25）。
// 全站四个同名「和 Dr Minna 聊聊」按钮（首页分钟卡 / 视频库提示卡与看完引导卡 /
// 我的计划人像卡 / 音频页 quota 条与听完引导卡）不再直接跳转，先弹同一个选择框，
// 选完再由 talkModeTarget 决定去向。
// 首页 / 视频库原来的「有分钟去数字人、0 分钟直接去语音」分支随之下线：分钟用完时
// 选择框照常弹出，数字人视频通话置灰并写明原因，语音对话（免费）始终可点。
// 这里只放判定与映射，不碰 router / i18n 实例，方便单测直接测。

export type TalkMode = 'avatar' | 'voice'

export interface TalkModeOption {
  mode: TalkMode
  /** 选项标题的词典键。 */
  labelKey: string
  /** 选项副标题（一句话说明）的词典键。 */
  subKey: string
  /** true = 置灰不可点；目前只有「本月面对面分钟已用完」会让数字人视频通话置灰。 */
  disabled: boolean
}

const TALK_MODE_TARGETS: Record<TalkMode, string> = {
  avatar: '/parent/call-prep',
  voice: '/parent/voice',
}

// 选项顺序固定：数字人视频通话（实心主按钮）在前，语音对话（描边次按钮）在后。
// 不放文字聊天（定案：只两种）。
const TALK_MODE_ORDER: ReadonlyArray<{ mode: TalkMode; labelKey: string; subKey: string }> = [
  { mode: 'avatar', labelKey: 'parent.talkMode.avatar', subKey: 'parent.talkMode.avatarSub' },
  { mode: 'voice', labelKey: 'parent.talkMode.voice', subKey: 'parent.talkMode.voiceSub' },
]

/**
 * 选择框的两个选项。
 * @param remainingSeconds 本月面对面剩余秒数；null = 未知（不置灰）。
 * 只有「已知且 ≤ 0」才把数字人视频通话置灰——分钟数未知时宁可让家长进通话准备页，
 * 由那里按真实账本给出降级，也不要凭 null 误伤。
 */
export function talkModeOptions(remainingSeconds: number | null): TalkModeOption[] {
  const usedUp = remainingSeconds !== null && remainingSeconds <= 0
  return TALK_MODE_ORDER.map(entry => ({
    ...entry,
    // 语音对话免费、不扣分钟，任何情况下都可点。
    disabled: entry.mode === 'avatar' && usedUp,
  }))
}

/** 选项 → 去向：数字人视频通话先进通话准备页，语音对话直接进语音页。 */
export function talkModeTarget(mode: TalkMode): string {
  return TALK_MODE_TARGETS[mode]
}
