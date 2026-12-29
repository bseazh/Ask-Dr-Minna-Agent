// src/constants/disclaimerSections.ts
// C1（UI 对齐 07_WEBSITE）：家长知情与确认书（d20 / m14）的内容常量。
// zh-CN 原文来源 = 07_WEBSITE/src/texts/d20-disclaimer.json（与 m14-disclaimer.json
// 逐字节比对零漂移，20/20 条 SAME；出自客户文档《家长知情与确认书.docx》）。
// 现有命名导出（DISCLAIMER_INTRO / DISCLAIMER_SECTIONS / DISCLAIMER_ACKNOWLEDGMENTS）
// 保持 zh-CN 原稿以兼容既有调用与单测；新增 trilingual helper：
//   - getDisclaimerIntro(locale)
//   - getDisclaimerSections(locale)
//   - getDisclaimerCheckboxes(locale)（及别名 getDisclaimerAcknowledgments(locale)）
// 供 DisclaimerPage.vue 按当前 locale（zh-CN / zh-TW 繁體書面語 / en-US）响应渲染。

export type DisclaimerLocale = 'zh-CN' | 'zh-TW' | 'en-US'

export interface DisclaimerIntro {
  title: string
  to: string
  intro: string
}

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

function resolveDisclaimerLocale(locale: string): DisclaimerLocale {
  const lower = (locale || '').toLowerCase()
  if (lower.startsWith('en')) return 'en-US'
  if (/-tw|-hk|-mo|-hant|^zh_(tw|hk|mo|hant)/.test(lower)) return 'zh-TW'
  return 'zh-CN'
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

const DISCLAIMER_INTROS_BY_LOCALE: Record<DisclaimerLocale, DisclaimerIntro> = {
  'zh-CN': DISCLAIMER_INTRO,
  'zh-TW': {
    title: '家長知情與確認書——AI 育兒教育平台（試點）',
    to: '致家長：',
    intro:
      '在您開始使用 Ask Dr Minna AI（「本平台」）之前，請閱讀以下內容。本確認書的目的，是確保您理解本平台的性質、AI 數字人的角色，以及您的對話將被如何處理。',
  },
  'en-US': {
    title: 'Parent Notice & Confirmation — AI Parenting Education Platform (Pilot)',
    to: 'Dear Parents,',
    intro:
      'Before you begin using Ask Dr Minna AI ("the Platform"), please read the following notice carefully. Its purpose is to make sure you understand the nature of the Platform, the role of the AI avatar, and how your conversations are handled.',
  },
}

const DISCLAIMER_SECTIONS_BY_LOCALE: Record<DisclaimerLocale, DisclaimerSection[]> = {
  'zh-CN': DISCLAIMER_SECTIONS,
  'zh-TW': [
    {
      id: 's1',
      heading: '一、本平台是 AI 教育工具，不是醫生，也不是心理治療師',
      paragraphs: [
        '本平台由 AI 數字人 Dr Minna 提供服務。Dr Minna AI 不是真人，而是人工智能生成的虛擬形象。平台內容僅用於育兒知識教育和一般性指導，不構成醫療診斷、治療建議、心理治療、臨床評估或緊急干預。如果您對孩子的發展、行為、情緒或健康有具體擔憂，請諮詢兒科醫生、兒童心理或精神科專業人士。在緊急情況下，請立即聯繫當地急救服務或專業機構，不要等待 AI 回應。',
      ],
    },
    {
      id: 's2',
      heading: '二、您的對話將被儲存 60 天，用於緊急情況下的安全審查',
      paragraphs: [
        '為在出現緊急安全信號時能夠及時識別並採取適當行動，您與本平台的對話記錄（包括您輸入的關於孩子年齡、行為或家庭情況的描述）將被加密儲存 60 天。60 天期限的設計目的，僅限於緊急安全審查，不用於產品改進、模型訓練、商業分析或任何其他用途。60 天屆滿後，系統將自動啟動刪除程序。',
      ],
    },
    {
      id: 's3',
      heading: '三、周碧潾博士 Dr Minna 的審查範圍是有限的',
      paragraphs: [
        '在 60 天儲存期內，只有經明確授權的少數人員（包括周碧潾博士 Dr Minna 本人或指定的安全審查人員）可以在受控後台檢視經過技術處理的對話內容，目的是識別是否存在需要緊急轉介或干預的安全風險。審查人員不會主動聯繫您討論育兒問題，不會將您的對話內容用於任何教育、行銷或研究目的，也不會向學校提供您的個人對話記錄。審查權限受到嚴格的存取日誌記錄和權限分級控制。',
      ],
    },
    {
      id: 's4',
      heading: '四、您有權隨時要求刪除',
      paragraphs: [
        '您可以隨時要求刪除您的對話記錄和帳戶資訊。刪除請求將透過平台指定的管道受理，並在合理期限內完成（法律要求保留的特定記錄除外）。撤回同意不影響撤回前已進行的處理的效力。',
      ],
    },
    {
      id: 's5',
      heading: '五、AI 內容標識',
      paragraphs: [
        '本平台生成的所有文字、語音和數字人影片內容，均會以顯著方式標識為 AI 生成。請勿將 AI 輸出視為人類專業人士的判斷。',
      ],
    },
    {
      id: 's6',
      heading: '六、您的確認',
      paragraphs: [],
    },
  ],
  'en-US': [
    {
      id: 's1',
      heading: '1. This Platform is an AI educational tool, not a doctor or therapist',
      paragraphs: [
        'This Platform is powered by an AI avatar of Dr Minna. Dr Minna AI is not a real person, but a virtual figure generated by artificial intelligence. Content on this Platform is provided solely for parenting education and general guidance, and does not constitute medical diagnosis, treatment advice, psychotherapy, clinical assessment, or crisis intervention. If you have specific concerns about your child’s development, behaviour, emotions, or health, please consult a paediatrician, child psychologist, or psychiatrist. In an emergency, contact your local emergency services or a crisis agency immediately rather than waiting for an AI reply.',
      ],
    },
    {
      id: 's2',
      heading: '2. Your conversations are stored for 60 days for emergency safety review',
      paragraphs: [
        'To enable timely identification and appropriate response if an urgent safety signal arises, your conversation records with the Platform (including any descriptions you enter regarding your child’s age, behaviour, or family situation) are stored in encrypted form for 60 days. This 60-day retention period is solely for emergency safety review and is not used for product improvement, model training, commercial analytics, or any other purpose. Once 60 days have passed, the system automatically initiates deletion.',
      ],
    },
    {
      id: 's3',
      heading: '3. Dr Minna’s review scope is strictly limited',
      paragraphs: [
        'During the 60-day retention period, only a small number of explicitly authorised personnel (including Dr Minna Chau herself or designated safety reviewers) may view technically processed conversation records in a controlled back-office environment solely to identify safety risks that may require urgent referral or intervention. Reviewers will not proactively contact you to discuss parenting questions, will not use your conversations for educational, marketing, or research purposes, and will not share your personal conversation records with any school. Access is strictly governed by audit logging and tiered permission controls.',
      ],
    },
    {
      id: 's4',
      heading: '4. You have the right to request deletion at any time',
      paragraphs: [
        'You may request deletion of your conversation records and account information at any time. Deletion requests are handled through the Platform’s designated channel and completed within a reasonable period (except for specific records required by law to be retained). Withdrawing consent does not affect the lawfulness of processing carried out prior to withdrawal.',
      ],
    },
    {
      id: 's5',
      heading: '5. AI content labelling',
      paragraphs: [
        'All text, voice, and AI avatar video content generated by this Platform is clearly labelled as AI-generated. Please do not treat AI output as the professional judgement of a human clinician.',
      ],
    },
    {
      id: 's6',
      heading: '6. Your confirmation',
      paragraphs: [],
    },
  ],
}

const DISCLAIMER_ACKNOWLEDGMENTS_BY_LOCALE: Record<DisclaimerLocale, DisclaimerAcknowledgment[]> = {
  'zh-CN': DISCLAIMER_ACKNOWLEDGMENTS,
  'zh-TW': [
    {
      id: 'c1',
      sectionId: 's1',
      text: '我已閱讀並理解上述內容，知曉本平台僅為 AI 教育工具，不提供醫療或心理診斷治療。',
    },
    {
      id: 'c2',
      sectionId: 's2',
      text: '我理解並同意，我的對話將被儲存 60 天，僅用於緊急安全審查目的。',
    },
    {
      id: 'c3',
      sectionId: null,
      text: '我確認我是所提供資訊的兒童的父母或合法監護人，有權代表該兒童作出與本平台使用相關的同意。',
    },
    {
      id: 'c4',
      sectionId: 's4',
      text: '我知曉我有權隨時撤回同意並要求刪除我的資料。',
    },
  ],
  'en-US': [
    {
      id: 'c1',
      sectionId: 's1',
      text: 'I have read and understood the above, and acknowledge that this Platform is an AI educational tool only and does not provide medical or psychological diagnosis or treatment.',
    },
    {
      id: 'c2',
      sectionId: 's2',
      text: 'I understand and agree that my conversations will be stored for 60 days solely for emergency safety review.',
    },
    {
      id: 'c3',
      sectionId: null,
      text: 'I confirm that I am the parent or legal guardian of the child whose information is provided, and have the authority to give consent on their behalf for use of this Platform.',
    },
    {
      id: 'c4',
      sectionId: 's4',
      text: 'I understand that I have the right to withdraw consent and request deletion of my data at any time.',
    },
  ],
}

export function getDisclaimerIntro(locale: string): DisclaimerIntro {
  return DISCLAIMER_INTROS_BY_LOCALE[resolveDisclaimerLocale(locale)]
}

export function getDisclaimerSections(locale: string): DisclaimerSection[] {
  return DISCLAIMER_SECTIONS_BY_LOCALE[resolveDisclaimerLocale(locale)]
}

export function getDisclaimerCheckboxes(locale: string): DisclaimerAcknowledgment[] {
  return DISCLAIMER_ACKNOWLEDGMENTS_BY_LOCALE[resolveDisclaimerLocale(locale)]
}

export const getDisclaimerAcknowledgments = getDisclaimerCheckboxes
