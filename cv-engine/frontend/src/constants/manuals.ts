// src/constants/manuals.ts
// C4（UI 对齐 07_WEBSITE）：五份工具使用说明的逐字内容常量。文案唯一来源是
// 07_WEBSITE/src/texts/ 的 d22…d26 + m16…m20 对应 JSON（桌面稿为基准；
// 2026-12-24 与五份移动稿逐字比对，零漂移，详见 task-C4-report）。
// 正文为「草稿 · 待 Dr Minna 审核」的家长简介（参考站原文即如此标注），
// 因此暂只下发中文原稿，不另造繁/EN 译文；界面文案（节标题/按钮/胶囊）
// 走 i18n parent.manuals.*（三语齐全）。共享模板见 pages/parent/ManualPage.vue。
import toolZonesImg from '../assets/ref/tool-zones.jpg'
import toolPrideImg from '../assets/ref/tool-pride.jpg'
import toolPlanbImg from '../assets/ref/tool-planb.jpg'
import toolThermometerImg from '../assets/ref/tool-thermometer.jpg'
import toolScheduleImg from '../assets/ref/tool-schedule.jpg'

export type ManualId = 'zones' | 'pride' | 'planb' | 'thermometer' | 'schedule'

export interface ManualSections {
  /** 「是什么」段落（参考稿为单段文字）。 */
  what: string[]
  /** 「什么时候用」段落（参考稿为单段文字）。 */
  when: string[]
  /** 「怎么做」编号步骤（鼠尾草圆点，参考屏参数 5/5/3/5/5）。 */
  steps: string[]
  /** 「可以这样说」对话块（薄荷底，参考屏参数 3/3/2/2/2）。 */
  say: string[]
  /** 「要留意」段落（参考稿为单段文字）。 */
  caution: string[]
  /** 「出处」小字。 */
  source: string
}

export interface ManualContent {
  title: string
  short: string
  /** 插图（src/assets/ref/tool-<id>.jpg，A1 拷入的客户参考资产）。 */
  image: string
  /** 参考稿每页顶部都有「草稿 · 待 Dr Minna 审核」胶囊。 */
  draftBadge: true
  sections: ManualSections
}

/** 参考稿顺序（d21/m15 工具箱 hub 的 TOOLS 表同序）。 */
export const MANUAL_IDS: ManualId[] = ['zones', 'pride', 'planb', 'thermometer', 'schedule']

export const MANUALS: Record<ManualId, ManualContent> = {
  zones: {
    title: '情绪调节区',
    short: '用四种颜色，帮孩子说出自己现在的状态。',
    image: toolZonesImg,
    draftBadge: true,
    sections: {
      what: [
        '把感受和身体的状态分成四个区，用颜色来代表：蓝色区是能量低，比如累、难过、无聊；绿色区是平静、专注、准备好；黄色区是能量升高，比如烦躁、紧张、兴奋过头；红色区是非常强烈、快要失控，比如暴怒、惊慌。没有哪个区是“坏”的，每个区都很正常。重点是先认出自己在哪个区，再选一个办法帮自己回到合适的状态。',
      ],
      when: [
        '孩子说不清自己怎么了；情绪来得又快又强；想在平静的时候教孩子认识自己的感受。',
      ],
      steps: [
        '在平静的时候介绍四个区，可以用你自己的经历举例。',
        '每天找一两个时刻问：“你现在在哪个区？”大人也说出自己的区。',
        '和孩子一起列出每个区可以用的办法，比如深呼吸、喝水、抱一抱、到安静的角落坐一会儿。',
        '孩子情绪升高时，先陪着他，再提醒：“我们可以用哪个办法？”',
        '事后再一起回顾，不在情绪最强的时候讲道理。',
      ],
      say: [
        '「我看到你的拳头握得很紧，你现在是不是在黄色区？」',
        '「妈妈现在有点累，我在蓝色区，我想先喝口水。」',
        '「你想用哪个办法，让自己舒服一点？」',
      ],
      caution: [
        '不要把红色区当成惩罚，也不要说“你又在红色区了”。孩子年纪小的时候，可以先只用两三种颜色。',
      ],
      source: '概念参考 Leah Kuypers 的 The Zones of Regulation。本页是家长简介，不是官方教材。',
    },
  },
  pride: {
    title: 'PRIDE 技巧（PCIT）',
    short: '每天五分钟特别游戏时间，用五个技巧陪孩子玩。',
    image: toolPrideImg,
    draftBadge: true,
    sections: {
      what: [
        'PRIDE 是亲子互动治疗（PCIT）里的五个陪玩技巧。每天安排大约五分钟的“特别游戏时间”，让孩子主导游戏，大人用这五个技巧回应。这样可以让亲子关系更亲近，孩子也更愿意合作。',
      ],
      when: ['每天固定一个时间，最好在孩子心情平稳的时候。选积木、画画、黏土这类有创造性的玩具。'],
      steps: [
        'P 具体表扬（Praise）：清楚说出你喜欢的行为。',
        'R 复述（Reflect）：重复或稍微扩展孩子说的话。',
        'I 模仿（Imitate）：跟着孩子的玩法一起玩。',
        'D 描述（Describe）：像旁白一样，说出孩子正在做什么。',
        'E 投入享受（Enjoy）：用语气和表情让孩子知道你玩得很开心。',
      ],
      say: [
        '「谢谢你把积木分给我，你很会分享。」（具体表扬）',
        '孩子：「这是大房子。」你：「你搭了一座大房子。」（复述）',
        '「你把红色积木放在最上面。」（描述）',
      ],
      caution: [
        '特别游戏时间里，尽量少用三种说话方式：指令（“放这里”）、提问（“这是什么颜色？”）和批评（“不是这样”）。孩子出现危险或破坏行为时，可以平静地结束这次游戏。',
      ],
      source:
        '来自亲子互动治疗（Parent-Child Interaction Therapy，PCIT），由 Sheila Eyberg 博士发展。本页是家长简介，不能代替由受训治疗师进行的 PCIT。',
    },
  },
  planb: {
    title: '协作解决问题 · B 计划',
    short: '平静的时候，和孩子一起想办法解决反复出现的难题。',
    image: toolPlanbImg,
    draftBadge: true,
    sections: {
      what: [
        '当孩子总在同一件事上卡住，比如早上出门、做功课、关电视，B 计划是在双方都平静的时候，和孩子一起想出彼此都能接受的办法。背后的想法是：孩子做不到，往往是因为还缺少某些能力，而不是故意不听话。大人面对难题时通常有三种做法：A 计划是大人决定、孩子照做；B 计划是和孩子一起解决；C 计划是先把这件事放一放。',
      ],
      when: ['同一个问题一再发生的时候。最好提前谈，在双方都平静时进行，不在冲突当下。'],
      steps: [
        '同理：先了解孩子的想法。比如“我注意到早上穿衣服的时候有点难，怎么了？”然后多听、多问。',
        '说出大人的担心：比如“我担心的是，太晚出门你会迟到。”',
        '邀请一起想办法：“我们能不能想个办法，既照顾到你的想法，也照顾到我的担心？”选一个双方都觉得做得到的办法，试一段时间，再一起检讨。',
      ],
      say: ['「我不是要你马上改，我是想先听听你怎么想。」', '「这个办法，你觉得做得到吗？」'],
      caution: [
        '第一步最花时间，也最重要。第一次想出的办法不成功，不代表失败，回到第一步再谈就好。',
      ],
      source: '参考 Ross W. Greene 博士的协作主动解决模式（Collaborative & Proactive Solutions）。本页是家长简介。',
    },
  },
  thermometer: {
    title: '情绪温度计',
    short: '用 0 到 5 级，看见情绪有多强，提前准备应对的办法。',
    image: toolThermometerImg,
    draftBadge: true,
    sections: {
      what: [
        '情绪温度计用一根从冷到热的温度计，把情绪的强弱分成 0 到 5 级。0 级是很平静，5 级是非常强烈、快要失控。它帮助孩子看见情绪是一点一点升高的，也让孩子在升高之前先做点什么。',
      ],
      when: ['孩子常常“一下子就爆发”；想让孩子学会说出情绪有多强。也可以和情绪调节区一起用。'],
      steps: [
        '在平静的时候，和孩子一起做一个温度计，每一级可以配上颜色或表情。',
        '一起写下每一级时身体的感觉，比如 3 级：脸发热、说话变大声。',
        '为每一级选一个办法：1 到 2 级可以说出来，3 级去喝水或深呼吸，4 到 5 级先到安全的地方，大人陪着。',
        '平时多练习问：“你现在几级？”',
        '情绪过后一起回顾：“刚才最高到几级？哪个办法有帮助？”',
      ],
      say: ['「我看你现在大概是 3 级，要不要先去喝口水？」', '「爸爸刚才也到了 4 级，我先深呼吸了几次。」'],
      caution: [
        '温度计是帮孩子认识自己，不是打分，也不是比较。孩子在 4 到 5 级时，先确保安全、少说话，等平静下来再谈。',
      ],
      source: '情绪温度计是儿童心理工作中常用的视觉工具。本页是家长简介。',
    },
  },
  schedule: {
    title: '视觉时间表',
    short: '用图片排好接下来要做的事，减少催促和争执。',
    image: toolScheduleImg,
    draftBadge: true,
    sections: {
      what: [
        '视觉时间表用图片按顺序排出接下来要做的事。孩子不用一直靠大人提醒，看图就知道现在做什么、接下来做什么，可以减少催促和争执。对注意力不足、或需要提前知道流程的孩子特别有帮助。',
      ],
      when: ['早上出门、睡前、周末一天的安排；有新的或改变了的行程时。'],
      steps: [
        '选一个固定的流程，比如睡前：刷牙、吃点心、看书、睡觉。',
        '每一步配一张简单的图片或照片，按顺序排好，放在孩子看得到的高度。',
        '一开始陪孩子一起看：“先刷牙，然后看书。”',
        '每完成一步，让孩子自己翻面或打勾。',
        '行程有变化时，提前换卡，并告诉孩子。',
      ],
      say: ['「我们看看时间表，下一张是什么？」', '「先刷牙，然后就可以看书了。」'],
      caution: [
        '步骤不要太多，年纪小的孩子先用三到四步。完成后给具体的表扬，不要把时间表变成惩罚的工具。',
      ],
      source: '视觉时间表是儿童发展和特殊教育中常用的支持方法。本页是家长简介。',
    },
  },
}
