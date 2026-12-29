// src/constants/manuals.ts
// C4（UI 对齐 07_WEBSITE）：五份工具使用说明的内容常量。
// zh-CN 原文来源 = 07_WEBSITE/src/texts/ 的 d22…d26 + m16…m20 对应 JSON。
// 现有命名导出 MANUALS 保持 zh-CN 原稿以兼容既有单测；新增 getManuals(locale) /
// getManual(id, locale) 提供三语（zh-CN / zh-TW 繁體書面語 / en-US）支持，
// 供 pages/parent/ManualPage.vue 响应式渲染。
import toolZonesImg from '../assets/ref/tool-zones.jpg'
import toolPrideImg from '../assets/ref/tool-pride.jpg'
import toolPlanbImg from '../assets/ref/tool-planb.jpg'
import toolThermometerImg from '../assets/ref/tool-thermometer.jpg'
import toolScheduleImg from '../assets/ref/tool-schedule.jpg'

export type ManualId = 'zones' | 'pride' | 'planb' | 'thermometer' | 'schedule'
export type ManualLocale = 'zh-CN' | 'zh-TW' | 'en-US'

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

function resolveManualLocale(locale: string): ManualLocale {
  const lower = (locale || '').toLowerCase()
  if (lower.startsWith('en')) return 'en-US'
  if (/-tw|-hk|-mo|-hant|^zh_(tw|hk|mo|hant)/.test(lower)) return 'zh-TW'
  return 'zh-CN'
}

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

const MANUALS_ZH_TW: Record<ManualId, ManualContent> = {
  zones: {
    title: '情緒調節區',
    short: '用四種顏色，幫助孩子說出自己現在的狀態。',
    image: toolZonesImg,
    draftBadge: true,
    sections: {
      what: [
        '把感受和身體的狀態分成四個區，用顏色來代表：藍色區是能量低，例如疲倦、難過、無聊；綠色區是平靜、專注、準備好；黃色區是能量升高，例如煩躁、緊張、過度興奮；紅色區是非常強烈、快要失控，例如暴怒、驚慌。沒有哪個區是「壞」的，每個區都很正常。重點是先認出自己在哪個區，再選一個方法幫助自己回到合適的狀態。',
      ],
      when: [
        '孩子說不清自己怎麼了；情緒來得又快又強；想在平靜的時候教孩子認識自己的感受。',
      ],
      steps: [
        '在平靜的時候介紹四個區，可以用您自己的經歷舉例。',
        '每天找一兩個時刻問：「你現在在哪個區？」大人也說出自己的區。',
        '和孩子一起列出每個區可以用的方法，例如深呼吸、喝水、擁抱、到安靜的角落坐一會兒。',
        '孩子情緒升高時，先陪伴他，再提醒：「我們可以用哪個方法？」',
        '事後再一起回顧，不在情緒最強烈的時候講道理。',
      ],
      say: [
        '「我看到你的拳頭握得很緊，你現在是不是在黃色區？」',
        '「媽媽現在有點累，我在藍色區，我想先喝口水。」',
        '「你想用哪個方法，讓自己舒服一點？」',
      ],
      caution: [
        '不要把紅色區當成懲罰，也不要說「你又在紅色區了」。孩子年紀小的時候，可以先只用兩三種顏色。',
      ],
      source: '概念參考 Leah Kuypers 的 The Zones of Regulation。本頁為家長簡介，並非官方教材。',
    },
  },
  pride: {
    title: 'PRIDE 技巧（PCIT）',
    short: '每天五分鐘特別遊戲時間，用五個技巧陪伴孩子玩耍。',
    image: toolPrideImg,
    draftBadge: true,
    sections: {
      what: [
        'PRIDE 是親子互動治療（PCIT）裡的五個陪玩技巧。每天安排約五分鐘的「特別遊戲時間」，讓孩子主導遊戲，大人用這五個技巧回應。這樣可以讓親子關係更親近，孩子也更願意合作。',
      ],
      when: ['每天固定一個時間，最好在孩子心情平穩的時候。選擇積木、畫畫、黏土這類具創造性的玩具。'],
      steps: [
        'P 具體表揚（Praise）：清楚說出您喜歡的行為。',
        'R 複述（Reflect）：重複或稍微擴展孩子說的話。',
        'I 模仿（Imitate）：跟著孩子的玩法一起玩。',
        'D 描述（Describe）：像旁白一樣，說出孩子正在做什麼。',
        'E 投入享受（Enjoy）：用語氣和表情讓孩子知道您玩得很開心。',
      ],
      say: [
        '「謝謝你把積木分給我，你很懂得分享。」（具體表揚）',
        '孩子：「這是大房子。」您：「你搭了一座大房子。」（複述）',
        '「你把紅色積木放在最上面。」（描述）',
      ],
      caution: [
        '特別遊戲時間裡，盡量少用三種說話方式：指令（「放這裡」）、提問（「這是什麼顏色？」）和批評（「不是這樣」）。孩子出現危險或破壞行為時，可以平靜地結束這次遊戲。',
      ],
      source:
        '源自親子互動治療（Parent-Child Interaction Therapy，PCIT），由 Sheila Eyberg 博士發展。本頁為家長簡介，不能代替由受訓治療師進行的 PCIT。',
    },
  },
  planb: {
    title: '協作解決問題 · B 計畫',
    short: '平靜的時候，和孩子一起想辦法解決反覆出現的難題。',
    image: toolPlanbImg,
    draftBadge: true,
    sections: {
      what: [
        '當孩子總在同一件事上卡住，例如早上出門、做功課、關電視，B 計畫是在雙方都平靜的時候，和孩子一起想出彼此都能接受的方法。背後的理念是：孩子做不到，往往是因為還缺少某些能力，而不是故意不聽話。大人面對難題時通常有三種做法：A 計畫是大人決定、孩子照做；B 計畫是和孩子一起解決；C 計畫是先把這件事放一放。',
      ],
      when: ['同一個問題一再發生的時候。最好提前談，在雙方都平靜時進行，不在衝突當下。'],
      steps: [
        '同理：先了解孩子的想法。例如「我注意到早上穿衣服的時候有點困難，發生了什麼事？」然後多聽、多問。',
        '說出大人的擔心：例如「我擔心的是，太晚出門你會遲到。」',
        '邀請一起想辦法：「我們能不能想個辦法，既照顧到你的想法，也照顧到我的擔心？」選一個雙方都覺得做得到的方法，試一段時間，再一起檢討。',
      ],
      say: ['「我不是要你馬上改，我是想先聽聽你怎麼想。」', '「這個辦法，你覺得做得到嗎？」'],
      caution: [
        '第一步最花時間，也最重要。第一次想出的辦法不成功，不代表失敗，回到第一步再談即可。',
      ],
      source: '參考 Ross W. Greene 博士的協作主動解決模式（Collaborative & Proactive Solutions）。本頁為家長簡介。',
    },
  },
  thermometer: {
    title: '情緒溫度計',
    short: '用 0 到 5 級，看見情緒有多強，提前準備應對的方法。',
    image: toolThermometerImg,
    draftBadge: true,
    sections: {
      what: [
        '情緒溫度計用一根從冷到熱的溫度計，把情緒的強弱分成 0 到 5 級。0 級是很平靜，5 級是非常強烈、快要失控。它幫助孩子看見情緒是一點一點升高的，也讓孩子在升高之前先做點什麼。',
      ],
      when: ['孩子常常「一下子就爆發」；想讓孩子學會說出情緒有多強。也可以和情緒調節區一起使用。'],
      steps: [
        '在平靜的時候，和孩子一起製作一個溫度計，每一級可以配上顏色或表情。',
        '一起寫下每一級時身體的感覺，例如 3 級：臉發熱、說話變大聲。',
        '為每一級選一個方法：1 到 2 級可以說出來，3 級去喝水或深呼吸，4 到 5 級先到安全的地方，由大人陪伴。',
        '平時多練習問：「你現在幾級？」',
        '情緒過後一起回顧：「剛才最高到幾級？哪個方法有幫助？」',
      ],
      say: ['「我看你現在大概是 3 級，要不要先去喝口水？」', '「爸爸剛才也到了 4 級，我先深呼吸了幾次。」'],
      caution: [
        '溫度計是幫助孩子認識自己，不是打分，也不是比較。孩子在 4 到 5 級時，先確保安全、少說話，等平靜下來再談。',
      ],
      source: '情緒溫度計是兒童心理工作中常用的視覺工具。本頁為家長簡介。',
    },
  },
  schedule: {
    title: '視覺時間表',
    short: '用圖片排好接下來要做的事，減少催促和爭執。',
    image: toolScheduleImg,
    draftBadge: true,
    sections: {
      what: [
        '視覺時間表用圖片按順序排出接下來要做的事。孩子不用一直靠大人提醒，看圖就知道現在做什麼、接下來做什麼，可以減少催促和爭執。對注意力不足、或需要提前知道流程的孩子特別有幫助。',
      ],
      when: ['早上出門、睡前、週末一天的安排；有新的或改變了的行程時。'],
      steps: [
        '選一個固定的流程，例如睡前：刷牙、吃點心、看書、睡覺。',
        '每一步配一張簡單的圖片或照片，按順序排好，放在孩子看得到的高度。',
        '一開始陪孩子一起看：「先刷牙，然後看書。」',
        '每完成一步，讓孩子自己翻面或打勾。',
        '行程有變化時，提前換卡，並告訴孩子。',
      ],
      say: ['「我們看看時間表，下一張是什麼？」', '「先刷牙，然後就可以看書了。」'],
      caution: [
        '步驟不要太多，年紀小的孩子先用三到四步。完成後給予具體的表揚，不要把時間表變成懲罰的工具。',
      ],
      source: '視覺時間表是兒童發展和特殊教育中常用的支援方法。本頁為家長簡介。',
    },
  },
}

const MANUALS_EN_US: Record<ManualId, ManualContent> = {
  zones: {
    title: 'The Zones of Regulation',
    short: 'Use four colours to help your child name how they are feeling right now.',
    image: toolZonesImg,
    draftBadge: true,
    sections: {
      what: [
        'This tool sorts feelings and body states into four colour zones: the Blue Zone is low energy (tired, sad, bored); the Green Zone is calm, focused, and ready; the Yellow Zone is heightened energy (frustrated, anxious, overly excited); and the Red Zone is very intense and close to losing control (furious, panicked). No zone is "bad" — every zone is normal. The goal is to notice which zone you are in first, then choose a tool to help yourself return to a comfortable state.',
      ],
      when: [
        'When your child struggles to explain what is wrong, when emotions escalate quickly, or during calm moments when you want to teach emotional awareness.',
      ],
      steps: [
        'Introduce the four zones during a calm moment, using examples from your own day.',
        'Check in once or twice a day by asking, "Which zone are you in right now?" and share your own zone too.',
        'Make a list together of helpful tools for each zone — such as deep breaths, a glass of water, a hug, or sitting in a quiet corner.',
        'When feelings rise, stay beside your child first, then gently prompt: "Which tool could we try?"',
        'Reflect together afterwards rather than lecturing at the peak of an emotional storm.',
      ],
      say: [
        '"I notice your fists are clenched tight — are you in the Yellow Zone right now?"',
        '"Mum is feeling a bit tired in the Blue Zone, so I am going to have a sip of water first."',
        '"Which tool would you like to try so your body feels a little better?"',
      ],
      caution: [
        'Never treat the Red Zone as a punishment or say "You are in the Red Zone again." For younger children, start with just two or three colours.',
      ],
      source:
        'Inspired by The Zones of Regulation by Leah Kuypers. This page is a parent overview and not official curriculum material.',
    },
  },
  pride: {
    title: 'PRIDE Skills (PCIT)',
    short: 'Spend five minutes of special playtime each day using five simple skills.',
    image: toolPrideImg,
    draftBadge: true,
    sections: {
      what: [
        'PRIDE is a set of five play skills from Parent-Child Interaction Therapy (PCIT). Set aside about five minutes of "special playtime" each day where your child leads the play and you respond using these five skills. Over time, this strengthens warmth and makes cooperation easier.',
      ],
      when: [
        'At a consistent time each day, ideally when your child is relatively calm. Choose open-ended toys like blocks, drawing materials, or clay.',
      ],
      steps: [
        'P — Praise (labelled): Name the exact behaviour you appreciate.',
        'R — Reflect: Repeat or gently expand on what your child says.',
        'I — Imitate: Join in and play the way your child is playing.',
        'D — Describe: Narrate what your child is doing like a warm sportscaster.',
        'E — Enjoy: Show through your voice and face that you genuinely enjoy playing together.',
      ],
      say: [
        '"Thank you for sharing the blocks with me — you are being so kind." (Praise)',
        'Child: "This is a big house." You: "You built a big house." (Reflect)',
        '"You put the red block right on top." (Describe)',
      ],
      caution: [
        'During special playtime, avoid three habits: commands ("Put it here"), questions ("What colour is that?"), and criticism ("Not like that"). If dangerous or destructive behaviour happens, calmly end the playtime.',
      ],
      source:
        'From Parent-Child Interaction Therapy (PCIT), developed by Dr Sheila Eyberg. This page is a parent overview and does not replace PCIT with a trained therapist.',
    },
  },
  planb: {
    title: 'Collaborative Problem Solving · Plan B',
    short: 'When everyone is calm, work together with your child to solve recurring hurdles.',
    image: toolPlanbImg,
    draftBadge: true,
    sections: {
      what: [
        'When your child gets stuck on the same routine again and again — getting out the door, homework, turning off the TV — Plan B invites you both, while calm, to find a solution you can both live with. The core idea is that children struggle because they are still building skills, not because they want to be difficult. Adults usually have three options: Plan A (adult decides unilaterally), Plan B (solve it together), and Plan C (set the expectation aside for now).',
      ],
      when: [
        'When the same problem keeps repeating. Talk ahead of time while both of you are calm, not in the heat of a conflict.',
      ],
      steps: [
        'Empathy: Gather your child’s perspective first. For example: "I’ve noticed getting dressed in the morning has been tough — what’s up?" Listen closely and ask curious questions.',
        'Define the adult’s concern: Share your side simply, e.g., "My concern is that leaving late means you miss the start of school."',
        'Invitation: Ask, "Could we think of a plan that works for both your concern and mine?" Pick one realistic idea, try it for a few days, and review together.',
      ],
      say: [
        '"I’m not asking you to change right this second — I want to hear how it feels from your side first."',
        '"Does this plan feel like something you can actually do?"',
      ],
      caution: [
        'The first step takes the most time and matters most. If your first solution does not work, it is not a failure — simply return to step one and adjust.',
      ],
      source:
        'Based on Dr Ross W. Greene’s Collaborative & Proactive Solutions (CPS) model. This page is a parent overview.',
    },
  },
  thermometer: {
    title: 'Feelings Thermometer',
    short: 'Use a 0-to-5 scale to notice how strong feelings are and plan ahead.',
    image: toolThermometerImg,
    draftBadge: true,
    sections: {
      what: [
        'A Feelings Thermometer uses a cool-to-hot scale from 0 to 5 to show how intense an emotion is. Level 0 is completely calm, while Level 5 is overwhelming and close to boiling over. It helps children see that emotions build gradually — giving them a chance to act before things explode.',
      ],
      when: [
        'When your child seems to "explode out of nowhere", or when you want to help them gauge how big a feeling is. Works well alongside The Zones of Regulation.',
      ],
      steps: [
        'During a calm moment, draw a thermometer together and match each level with a colour or facial expression.',
        'Write down body clues for each level — for example, Level 3 might mean a hot face or a louder voice.',
        'Pick one coping step for each level: talk it out at 1–2, drink water or breathe at 3, move to a safe space with an adult nearby at 4–5.',
        'Practise asking during ordinary moments: "What number are you at right now?"',
        'After big feelings pass, look back together: "What was the highest number? Which step helped?"',
      ],
      say: [
        '"It looks like you might be around a 3 right now — shall we grab a drink of water first?"',
        '"Dad hit a 4 earlier too, so I took a few slow breaths."',
      ],
      caution: [
        'The thermometer is for self-awareness, not grading or comparing. At levels 4 and 5, focus on safety, keep words brief, and talk only once everyone is calm.',
      ],
      source:
        'The Feelings Thermometer is a widely used visual tool in child psychology. This page is a parent overview.',
    },
  },
  schedule: {
    title: 'Visual Schedule',
    short: 'Line up what comes next with simple pictures to reduce nagging and power struggles.',
    image: toolScheduleImg,
    draftBadge: true,
    sections: {
      what: [
        'A Visual Schedule lays out upcoming steps in order using simple pictures. Instead of relying on repeated adult reminders, your child can see what is happening now and what comes next — cutting down on nagging and arguments. It is especially helpful for children with attention differences or children who feel calmer when transitions are predictable.',
      ],
      when: [
        'Morning routines, bedtime, weekend plans, or whenever a new or changed schedule is coming up.',
      ],
      steps: [
        'Choose one predictable routine, such as bedtime: brush teeth, light snack, story, sleep.',
        'Pair each step with a simple drawing or photo, arrange them in order, and place the board at your child’s eye level.',
        'Walk through it together at first: "First brush teeth, then storytime."',
        'Let your child flip the card or tick off each step as it is finished.',
        'When plans change, swap the card ahead of time and let your child know.',
      ],
      say: [
        '"Let’s check the schedule — what is the next picture?"',
        '"First we brush teeth, and then it’s time for a book."',
      ],
      caution: [
        'Keep the list short — three to four steps for younger children. Give specific praise when steps are completed, and never use the schedule as a punishment.',
      ],
      source:
        'Visual schedules are a standard support tool in child development and special education. This page is a parent overview.',
    },
  },
}

const MANUALS_BY_LOCALE: Record<ManualLocale, Record<ManualId, ManualContent>> = {
  'zh-CN': MANUALS,
  'zh-TW': MANUALS_ZH_TW,
  'en-US': MANUALS_EN_US,
}

export function getManuals(locale: string): Record<ManualId, ManualContent> {
  return MANUALS_BY_LOCALE[resolveManualLocale(locale)]
}

export function getManual(id: ManualId, locale: string): ManualContent {
  return getManuals(locale)[id]
}
