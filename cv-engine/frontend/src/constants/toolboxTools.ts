// src/constants/toolboxTools.ts
// B7（UI 对齐 07_WEBSITE）：工具箱 hub（参考 07_WEBSITE/src/toolbox.tsx 的
// ToolboxHub 组件，桌面 d21 / 移动 m15）的五张固定工具卡常量。
// 文案唯一来源是 07_WEBSITE/src/texts/d21-toolbox.json（2026-12-24 与 m15 移动稿
// 逐字比对零漂移）；顺序同参考站 toolbox.tsx 的 TOOLS 表。与 C4 的 MANUALS 同一
// 取材口径：草稿正文只下发中文原稿，不另造繁/EN 译文（参考站原文即「草稿 · 待
// Dr Minna 审核」）；界面文案走 i18n parent.toolbox.*（三语齐全）。
// 照片是 A1 拷入的 src/assets/ref/ 资产；manualRoute 指向 C4 建成的使用说明页。
import toolZonesImg from '../assets/ref/tool-zones.jpg'
import toolPrideImg from '../assets/ref/tool-pride.jpg'
import toolPlanbImg from '../assets/ref/tool-planb.jpg'
import toolThermometerImg from '../assets/ref/tool-thermometer.jpg'
import toolScheduleImg from '../assets/ref/tool-schedule.jpg'

export type ToolboxToolId = 'zones' | 'pride' | 'planb' | 'thermometer' | 'schedule'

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

/** 大照片 toolbox-open.jpg 里五件工具的点击热区，百分比 x/y/w/h（参考站 HOTSPOTS 表逐值）。 */
export const TOOLBOX_HOTSPOTS: Record<ToolboxToolId, [number, number, number, number]> = {
  zones: [19.3, 22.6, 24.4, 17.5],
  pride: [47.5, 19.4, 13, 17.9],
  planb: [26, 42.5, 36.5, 18.6],
  thermometer: [62.9, 17.9, 18.5, 49.8],
  schedule: [24.1, 61.1, 38.4, 15.3],
}
