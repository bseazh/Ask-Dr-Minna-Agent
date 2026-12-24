// src/constants/checklistQuestions.ts
// C3 孩子发展检查清单（UI 对齐 07_WEBSITE，参考屏 d15 桌面 / m11 移动）——
// 题库、tab 结构与「看结果」统计的纯逻辑层（无 Vue 依赖，单测直接覆盖）。
//
// 文案来源（Global Constraint 1，不自造）：
//  - tab 标题 / 题干 / 分类 / 三选逐字 = 07_WEBSITE/src/texts/d15-checklist.json
//    （d15.tab1-3、d15.q1-4、d15.cat1-4、d15.opt-*-1/2/3；m11-checklist.json 同文）。
//  - zh-CN 的 i18n 值即逐字稿本身（tests/unit/checklistQuestions.test.ts 钉死）；
//    繁/EN 在 src/i18n/messages.ts 的 parent.checklist.* 按现有翻译惯例同步补。
//
// 结构还原参考 replica 的两个事实：
//  - 三个 tab 显示同一组题：d15/m11 的 CARDS 数组不随 tab state 变化（换 tab
//    只换高亮），故 QUESTIONS 三个键共享同一题组 —— 1:1 还原参考行为。
//  - 桌面 4 题 / 移动 3 题：m11 只有 3 张卡（动作/语言/学前能力），桌面 d15
//    多出第 4 题「社交」——该题带 desktopOnly: true，移动版式不渲染
//    （ChecklistPage 用 visibleQuestions 过滤，不是 CSS 藏）。

/** 三个 tab 的稳定 id（参考 d15.tab1-3 / m11.tab1-3 的顺序）。 */
export type ChecklistTabId = 'development' | 'adhd' | 'asd'

/** 每题三选（d15.opt-*-1/2/3，即 m11 的 yes/no/unsure 三组文案）。 */
export type ChecklistOptionId = 'yes' | 'no' | 'unsure'

export interface ChecklistQuestion {
  /** 稳定 id：答案映射的键 + i18n key 后缀（q1-q4）。 */
  id: string
  /** 题干逐字（zh-CN，texts/d15 q* 原文）。 */
  text: string
  /** 题干的 i18n key（parent.checklist.q*）。 */
  textKey: string
  /** 分类胶囊的 i18n key（parent.checklist.cat*：动作/语言/学前能力/社交）。 */
  categoryKey: string
  /** 桌面专属题：移动版式不渲染（参考：桌面 4 题 / 移动 3 题）。 */
  desktopOnly?: boolean
}

/** TABS：三个 tab，顺序 = 参考稿（发展里程碑 / ADHD（专注力和活动量）/ ASD（社交和沟通））。 */
export const TABS: ChecklistTabId[] = ['development', 'adhd', 'asd']

/** tab 标题的 i18n key（parent.checklist.tab*）。 */
export const TAB_TITLE_KEYS: Record<ChecklistTabId, string> = {
  development: 'parent.checklist.tabDevelopment',
  adhd: 'parent.checklist.tabAdhd',
  asd: 'parent.checklist.tabAsd',
}

/** 基础题组（q4「社交」为桌面专属；三个 tab 共享，见文件头说明）。 */
const BASE_QUESTIONS: ChecklistQuestion[] = [
  {
    id: 'q1',
    text: '孩子会把大珠子串起来',
    textKey: 'parent.checklist.q1',
    categoryKey: 'parent.checklist.catMotor',
  },
  {
    id: 'q2',
    text: '孩子和您交谈时至少来回两次',
    textKey: 'parent.checklist.q2',
    categoryKey: 'parent.checklist.catLanguage',
  },
  {
    id: 'q3',
    text: '您教过后，孩子会画圆圈',
    textKey: 'parent.checklist.q3',
    categoryKey: 'parent.checklist.catPreschool',
  },
  {
    id: 'q4',
    text: '孩子会注意其他孩子并一起玩',
    textKey: 'parent.checklist.q4',
    categoryKey: 'parent.checklist.catSocial',
    desktopOnly: true,
  },
]

/** QUESTIONS：每个 tab 的题组（Record 全键覆盖，三个 tab 同组 = 参考 replica 行为）。 */
export const QUESTIONS: Record<ChecklistTabId, ChecklistQuestion[]> = {
  development: BASE_QUESTIONS,
  adhd: BASE_QUESTIONS,
  asd: BASE_QUESTIONS,
}

/** 每题三选的顺序与 i18n key（会了 / 还没有 / 不确定）。 */
export const OPTIONS: { id: ChecklistOptionId; labelKey: string }[] = [
  { id: 'yes', labelKey: 'parent.checklist.optYes' },
  { id: 'no', labelKey: 'parent.checklist.optNo' },
  { id: 'unsure', labelKey: 'parent.checklist.optUnsure' },
]

/** 家长的作答：题 id → 选项（本地 state，参考稿明确「不会保存」，不入库）。 */
export type ChecklistAnswers = Record<string, ChecklistOptionId>

/** 「看结果」统计卡的两个数：会了 N / 待关注 M。 */
export interface ChecklistSummary {
  /** 答「会了」的题数。 */
  done: number
  /** 答「还没有」或「不确定」的题数（两类都值得跟进关注）。 */
  watch: number
}

/**
 * 当前版式应渲染的题：desktopOnly 的题在移动被过滤掉（真不渲染，非 CSS 隐藏）。
 * @param tab 当前 tab（三个 tab 同题组，取哪个都走同一过滤）
 * @param isMobile 移动版式（与壳同源：<1280px）
 */
export function visibleQuestions(tab: ChecklistTabId, isMobile: boolean): ChecklistQuestion[] {
  const questions = QUESTIONS[tab] ?? []
  return isMobile ? questions.filter((question) => !question.desktopOnly) : [...questions]
}

/**
 * 「看结果」统计：会了 N / 待关注 M。
 * 「还没有」「不确定」都算待关注（家长该跟进的题）；未作答的题不计入任何一边。
 */
export function summarizeChecklist(answers: ChecklistAnswers): ChecklistSummary {
  let done = 0
  let watch = 0
  for (const answer of Object.values(answers)) {
    if (answer === 'yes') {
      done += 1
    } else if (answer === 'no' || answer === 'unsure') {
      watch += 1
    }
  }
  return { done, watch }
}
