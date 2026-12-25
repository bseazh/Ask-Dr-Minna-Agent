// A2：家长端导航唯一来源（桌面 Header 与移动抽屉共用，D1/R3）。
// 顺序与文案对齐参考站 d01 顶栏：首页/认识 Dr Minna/育儿视频库/给疲惫的你/实用工具箱/我的计划。
// 「认识 Dr Minna」指向 C2 真页 /parent/about，「给疲惫的你」对齐现有 /parent/audio。
//
// PARENT_NAV_SOURCE 是完整来源表（六项都在，数据不删）；hidden 标记表示「先从导航里
// 隐藏」——2026-12-25 产品负责人：顶部的「给疲惫的你」「我的计划」先不展示。
// 只是摘掉导航入口：路由、页面、守卫、首页通向 /parent/audio（听一听）与
// /parent/plan（我的计划 →）的页内链接全部保留，i18n 文案也保留。恢复时只把对应项的
// hidden 翻回 false，桌面顶栏与移动抽屉读的都是过滤后的可见列表。
export interface KeyedNavItem {
  path: string
  labelKey: string
  /** true = 先从顶栏 / 抽屉隐藏（数据保留）；false = 显示。恢复时只翻这个标记。 */
  hidden: boolean
}

export const PARENT_NAV_SOURCE: KeyedNavItem[] = [
  { path: '/parent', labelKey: 'parent.header.navHome', hidden: false },
  { path: '/parent/about', labelKey: 'parent.header.navAbout', hidden: false },
  { path: '/parent/library', labelKey: 'parent.header.navLibrary', hidden: false },
  { path: '/parent/audio', labelKey: 'parent.header.navTired', hidden: true },
  { path: '/parent/toolbox', labelKey: 'parent.header.navToolbox', hidden: false },
  { path: '/parent/plan', labelKey: 'parent.header.navPlan', hidden: true },
]

/** 桌面顶栏与移动抽屉实际渲染的可见导航项（= 来源表去掉 hidden）。 */
export const PARENT_NAV_ITEMS: KeyedNavItem[] = PARENT_NAV_SOURCE.filter(item => !item.hidden)
