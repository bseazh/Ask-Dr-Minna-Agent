// A2：家长端导航唯一来源（桌面 Header 与移动抽屉共用，D1/R3）。
// 顺序与文案对齐参考站 d01 顶栏：首页/认识 Dr Minna/育儿视频库/给疲惫的你/实用工具箱/我的计划。
// 「认识 Dr Minna」指向 C2 真页 /parent/about，「给疲惫的你」对齐现有 /parent/audio。
export interface KeyedNavItem {
  path: string
  labelKey: string
}

export const PARENT_NAV_ITEMS: KeyedNavItem[] = [
  { path: '/parent', labelKey: 'parent.header.navHome' },
  { path: '/parent/about', labelKey: 'parent.header.navAbout' },
  { path: '/parent/library', labelKey: 'parent.header.navLibrary' },
  { path: '/parent/audio', labelKey: 'parent.header.navTired' },
  { path: '/parent/toolbox', labelKey: 'parent.header.navToolbox' },
  { path: '/parent/plan', labelKey: 'parent.header.navPlan' },
] as const
