// src/constants/toolboxTools.ts
// B7（UI 对齐 07_WEBSITE）：工具箱 hub（参考 07_WEBSITE/src/toolbox.tsx 的
// ToolboxHub 组件，桌面 d21 / 移动 m15）的五张固定工具卡常量。
// zh-CN 原文来自 07_WEBSITE/src/texts/d21-toolbox.json；TOOLBOX_TOOLS 保持
// zh-CN 导出以兼容既有单测与调用；新增 getToolboxTools(locale) 返回三语版本
// （zh-CN / zh-TW 繁體書面語 / en-US）供 ToolboxPage.vue 响应式渲染。
import toolZonesImg from '../assets/ref/tool-zones.jpg'
import toolPrideImg from '../assets/ref/tool-pride.jpg'
import toolPlanbImg from '../assets/ref/tool-planb.jpg'
import toolThermometerImg from '../assets/ref/tool-thermometer.jpg'
import toolScheduleImg from '../assets/ref/tool-schedule.jpg'

export type ToolboxToolId = 'zones' | 'pride' | 'planb' | 'thermometer' | 'schedule'
export type ToolboxLocale = 'zh-CN' | 'zh-TW' | 'en-US'

export interface ToolboxTool {
  id: ToolboxToolId
  /** 卡片标题（texts/d21 `<id>-name` 逐字）。 */
  title: string
  /** 一句话简介（texts/d21 `<id>-short` 逐字）。 */
  blurb: string
  /** 卡片插图（src/assets/ref/tool-<id>.jpg，A1 拷入的客户参考资产）。 */
  photo: string
  /** 对应使用说明页路由（C4 已建成的 /parent/manual-:id 具体路径）。 */
  manualRoute: string
}

function resolveToolboxLocale(locale: string): ToolboxLocale {
  const lower = (locale || '').toLowerCase()
  if (lower.startsWith('en')) return 'en-US'
  if (/-tw|-hk|-mo|-hant|^zh_(tw|hk|mo|hant)/.test(lower)) return 'zh-TW'
  return 'zh-CN'
}

export const TOOLBOX_TOOLS: ToolboxTool[] = [
  {
    id: 'zones',
    title: '情绪调节区',
    blurb: '用四种颜色，帮孩子说出自己现在的状态。',
    photo: toolZonesImg,
    manualRoute: '/parent/manual-zones',
  },
  {
    id: 'pride',
    title: 'PRIDE 技巧（PCIT）',
    blurb: '每天五分钟特别游戏时间，用五个技巧陪孩子玩。',
    photo: toolPrideImg,
    manualRoute: '/parent/manual-pride',
  },
  {
    id: 'planb',
    title: '协作解决问题 · B 计划',
    blurb: '平静的时候，和孩子一起想办法解决反复出现的难题。',
    photo: toolPlanbImg,
    manualRoute: '/parent/manual-planb',
  },
  {
    id: 'thermometer',
    title: '情绪温度计',
    blurb: '用 0 到 5 级，看见情绪有多强，提前准备应对的办法。',
    photo: toolThermometerImg,
    manualRoute: '/parent/manual-thermometer',
  },
  {
    id: 'schedule',
    title: '视觉时间表',
    blurb: '用图片排好接下来要做的事，减少催促和争执。',
    photo: toolScheduleImg,
    manualRoute: '/parent/manual-schedule',
  },
]

const TOOLBOX_COPY_BY_LOCALE: Record<ToolboxLocale, Record<ToolboxToolId, { title: string; blurb: string }>> = {
  'zh-CN': {
    zones: {
      title: '情绪调节区',
      blurb: '用四种颜色，帮孩子说出自己现在的状态。',
    },
    pride: {
      title: 'PRIDE 技巧（PCIT）',
      blurb: '每天五分钟特别游戏时间，用五个技巧陪孩子玩。',
    },
    planb: {
      title: '协作解决问题 · B 计划',
      blurb: '平静的时候，和孩子一起想办法解决反复出现的难题。',
    },
    thermometer: {
      title: '情绪温度计',
      blurb: '用 0 到 5 级，看见情绪有多强，提前准备应对的办法。',
    },
    schedule: {
      title: '视觉时间表',
      blurb: '用图片排好接下来要做的事，减少催促和争执。',
    },
  },
  'zh-TW': {
    zones: {
      title: '情緒調節區',
      blurb: '用四種顏色，幫助孩子說出自己現在的狀態。',
    },
    pride: {
      title: 'PRIDE 技巧（PCIT）',
      blurb: '每天五分鐘特別遊戲時間，用五個技巧陪伴孩子玩耍。',
    },
    planb: {
      title: '協作解決問題 · B 計畫',
      blurb: '平靜的時候，和孩子一起想辦法解決反覆出現的難題。',
    },
    thermometer: {
      title: '情緒溫度計',
      blurb: '用 0 到 5 級，看見情緒有多強，提前準備應對的方法。',
    },
    schedule: {
      title: '視覺時間表',
      blurb: '用圖片排好接下來要做的事，減少催促和爭執。',
    },
  },
  'en-US': {
    zones: {
      title: 'The Zones of Regulation',
      blurb: 'Use four colours to help your child name how they are feeling right now.',
    },
    pride: {
      title: 'PRIDE Skills (PCIT)',
      blurb: 'Spend five minutes of special playtime each day using five simple skills.',
    },
    planb: {
      title: 'Collaborative Problem Solving · Plan B',
      blurb: 'When everyone is calm, work together with your child to solve recurring hurdles.',
    },
    thermometer: {
      title: 'Feelings Thermometer',
      blurb: 'Use a 0-to-5 scale to notice how strong feelings are and plan ahead.',
    },
    schedule: {
      title: 'Visual Schedule',
      blurb: 'Line up what comes next with simple pictures to reduce nagging and power struggles.',
    },
  },
}

export function getToolboxTools(locale: string): ToolboxTool[] {
  const copy = TOOLBOX_COPY_BY_LOCALE[resolveToolboxLocale(locale)]
  return TOOLBOX_TOOLS.map((tool) => ({
    ...tool,
    title: copy[tool.id].title,
    blurb: copy[tool.id].blurb,
  }))
}

/** 大照片 toolbox-open.jpg 里五件工具的点击热区，百分比 x/y/w/h（参考站 HOTSPOTS 表逐值）。 */
export const TOOLBOX_HOTSPOTS: Record<ToolboxToolId, [number, number, number, number]> = {
  zones: [19.3, 22.6, 24.4, 17.5],
  pride: [47.5, 19.4, 13, 17.9],
  planb: [26, 42.5, 36.5, 18.6],
  thermometer: [62.9, 17.9, 18.5, 49.8],
  schedule: [24.1, 61.1, 38.4, 15.3],
}
