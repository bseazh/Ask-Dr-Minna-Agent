// src/constants/disclaimerSections.ts
// C1（UI 对齐 07_WEBSITE）：家长知情与确认书（d20 / m14）的逐字内容常量。
// 文案唯一来源 = 07_WEBSITE/src/texts/d20-disclaimer.json（2026-12-24 已与
// m14-disclaimer.json 逐字节比对零漂移，20/20 条 SAME；原文出自客户文档
// 《家长知情与确认书.docx》，四项全部勾选后才能继续——见屏源码
// 07_WEBSITE/src/disclaimer.tsx）。与 C4 手册（constants/manuals.ts）同一
// 惯例：经客户校对的正文只下发中文原稿，不自造繁/EN 译文；页面外壳文案
// （打印按钮 / 只读提示 / 标签题）走 i18n parent.disclaimer.*（三语齐全）。
// 模板见 pages/parent/DisclaimerPage.vue。

/** 正文六节（{ id, heading, paragraphs[] }）。s6「您的确认」自身无段落，
 * 四条勾选项在 DISCLAIMER_ACKNOWLEDGMENTS，渲染进 s6 的卡（同参考屏）。 */
export interface DisclaimerSection {
  id: string
  heading: string
  paragraphs: string[]
}

/** 「六、您的确认」卡里的四条勾选声明。`sectionId` 指向它所确认的正文节；
 * c3（监护人身份确认）在六节中没有对应节，为 null——映射逐字对照
 * d20 屏源码的 checkbox 文案（c1→s1、c2→s2、c4→s4）。 */
export interface DisclaimerAcknowledgment {
  id: string
  sectionId: string | null
  text: string
}

/** 文档题 + 「致家长」引言卡（参考屏在六节之前的一张独立卡）。 */
export const DISCLAIMER_INTRO = {
  title: '家长知情与确认书——AI育儿教育平台（试点）',
  to: '致家长：',
  intro:
    '在您开始使用Ask Dr Minna AI（“本平台”）之前，请阅读以下内容。本确认书的目的，是确保您理解本平台的性质、AI数字人的角色，以及您的对话将被如何处理。',
} as const

export const DISCLAIMER_SECTIONS: DisclaimerSection[] = [
  {
    id: 's1',
    heading: '一、本平台是AI教育工具，不是医生，也不是心理治疗师',
    paragraphs: [
      '本平台由AI数字人Dr Minna提供服务。Dr Minna AI不是真人，是人工智能生成的虚拟形象。平台内容仅用于育儿知识教育和一般性指导，不构成医疗诊断、治疗建议、心理治疗、临床评估或紧急干预。如果您对孩子的发展、行为、情绪或健康有具体担忧，请咨询儿科医生、儿童心理或精神科专业人士。在紧急情况下，请立即联系当地急救服务或专业机构，不要等待AI回应。',
    ],
  },
  {
    id: 's2',
    heading: '二、您的对话将被存储60天，用于紧急情况下的安全审查',
    paragraphs: [
      '为在出现紧急安全信号时能够及时识别并采取适当行动，您与本平台的对话记录（包括您输入的关于孩子年龄、行为或家庭情况的描述）将被加密存储60天。60天期限的设计目的，仅限于紧急安全审查，不用于产品改进、模型训练、商业分析或任何其他用途。60天届满后，系统将自动启动删除程序。',
    ],
  },
  {
    id: 's3',
    heading: '三、周碧潾博士Dr Minna的审查范围是有限的',
    paragraphs: [
      '在60天存储期内，只有经明确授权的少数人员（包括周碧潾博士Dr Minna本人或指定的安全审查人员）可以在受控后台查看经过技术处理的对话内容，目的是识别是否存在需要紧急转介或干预的安全风险。审查人员不会主动联系您讨论育儿问题，不会将您的对话内容用于任何教育、营销或研究目的，也不会向学校提供您的个人对话记录。审查权限受到严格的访问日志记录和权限分级控制。',
    ],
  },
  {
    id: 's4',
    heading: '四、您有权随时要求删除',
    paragraphs: [
      '您可以随时要求删除您的对话记录和账户信息。删除请求将通过平台指定的渠道受理，并在合理期限内完成（法律要求保留的特定记录除外）。撤回同意不影响撤回前已进行的处理的效力。',
    ],
  },
  {
    id: 's5',
    heading: '五、AI内容标识',
    paragraphs: [
      '本平台生成的所有文字、语音和数字人视频内容，均会以显著方式标识为AI生成。请勿将AI输出视为人类专业人士的判断。',
    ],
  },
  {
    id: 's6',
    heading: '六、您的确认',
    paragraphs: [],
  },
]

/** d20 屏源码的四只 checkbox（全勾才能点「同意并继续」）。 */
export const DISCLAIMER_ACKNOWLEDGMENTS: DisclaimerAcknowledgment[] = [
  {
    id: 'c1',
    sectionId: 's1',
    text: '我已阅读并理解上述内容，知晓本平台仅为AI教育工具，不提供医疗或心理诊断治疗。',
  },
  {
    id: 'c2',
    sectionId: 's2',
    text: '我理解并同意，我的对话将被存储60天，仅用于紧急安全审查目的。',
  },
  {
    id: 'c3',
    sectionId: null,
    text: '我确认我是所提供信息的儿童的父母或合法监护人，有权代表该儿童作出与本平台使用相关的同意。',
  },
  {
    id: 'c4',
    sectionId: 's4',
    text: '我知晓我有权随时撤回同意并要求删除我的数据。',
  },
]
