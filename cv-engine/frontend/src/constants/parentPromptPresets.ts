/**
 * Wave 8-B shared preset prompt library (Spec 14 track 2, T2.2).
 *
 * The eight high-frequency parenting concerns from the spec, each carrying a
 * trilingual short title and a full starter question. The pages consume them
 * differently (centered cards on /parent/chat, a horizontal chip rail on
 * /parent/voice, optional topic tags on /parent/call-prep) but share one
 * source of truth so the wording never drifts between pages or locales.
 */

export interface PresetCopy {
  zh: string
  zhHant: string
  en: string
}

export interface ParentPromptPreset {
  id: string
  /** Short label shown on cards and chips. */
  title: PresetCopy
  /** Full starter question filled into the input or sent as-is. */
  question: PresetCopy
}

type PresetLocaleKey = 'zh' | 'zhHant' | 'en'

function localeKey(locale: string): PresetLocaleKey {
  const lower = locale.toLowerCase()
  if (!lower.startsWith('zh')) return 'en'
  return /-tw|-hk|-mo|-hant/.test(lower) ? 'zhHant' : 'zh'
}

export function presetTitle(preset: ParentPromptPreset, locale: string): string {
  return preset.title[localeKey(locale)]
}

export function presetQuestion(preset: ParentPromptPreset, locale: string): string {
  return preset.question[localeKey(locale)]
}

export const PARENT_PROMPT_PRESETS: ParentPromptPreset[] = [
  {
    id: 'morning_routine',
    title: { zh: '早上叫起床磨蹭发脾气', zhHant: '早上叫起床磨蹭發脾氣', en: 'Morning wake-up battles' },
    question: {
      zh: '孩子每天早上赖床磨蹭，一催就哭闹发脾气，我该怎么陪他顺利出门？',
      zhHant: '孩子每天早上賴床磨蹭，一催就哭鬧發脾氣，我該怎麼陪他順利出門？',
      en: 'My child dawdles every morning and melts down the moment I hurry them along. How can I get us out the door smoothly?',
    },
  },
  {
    id: 'homework_focus',
    title: { zh: '写作业坐不住分心', zhHant: '寫作業坐不住分心', en: 'Homework focus struggles' },
    question: {
      zh: '孩子一写作业就东张西望、五分钟喝一次水，怎么帮他建立专注习惯？',
      zhHant: '孩子一寫作業就東張西望、五分鐘喝一次水，怎麼幫他建立專注習慣？',
      en: 'My child fidgets and drinks water every five minutes during homework. How do I help them build a focus habit?',
    },
  },
  {
    id: 'screen_rules',
    title: { zh: '收手机平板大哭摔东西', zhHant: '收手機平板大哭摔東西', en: 'Screen-time tantrums' },
    question: {
      zh: '一到约定时间收平板孩子就大喊大叫，怎么温和而坚定地守住规矩？',
      zhHant: '一到約定時間收平板孩子就大喊大叫，怎麼溫和而堅定地守住規矩？',
      en: 'When screen time ends my child screams and throws things. How do I hold the boundary gently but firmly?',
    },
  },
  {
    id: 'public_tantrum',
    title: { zh: '公共场合躺地哭闹', zhHant: '公共場合躺地哭鬧', en: 'Public meltdowns' },
    question: {
      zh: '孩子需求没被满足就当众哭闹，我当下第一步应该先做什么？',
      zhHant: '孩子需求沒被滿足就當眾哭鬧，我當下第一步應該先做什麼？',
      en: 'When my child does not get what they want, they cry on the floor in public. What should my very first step be?',
    },
  },
  {
    id: 'sibling_rivalry',
    title: { zh: '二胎手足争抢嫉妒', zhHant: '二胎手足爭搶嫉妒', en: 'Sibling rivalry' },
    question: {
      zh: '老大总觉得我们偏心弟弟妹妹，经常故意抢玩具，怎么跟老大连心？',
      zhHant: '老大總覺得我們偏心弟弟妹妹，經常故意搶玩具，怎麼跟老大連心？',
      en: 'My older child thinks we favor the younger one and keeps grabbing toys on purpose. How do I stay connected with them?',
    },
  },
  {
    id: 'school_social',
    title: { zh: '在学校害羞被孤立', zhHant: '在學校害羞被孤立', en: 'School shyness' },
    question: {
      zh: '孩子回来说在学校没朋友、被抢东西也不敢说，怎么帮他练习社交？',
      zhHant: '孩子回來說在學校沒朋友、被搶東西也不敢說，怎麼幫他練習社交？',
      en: 'My child says they have no friends at school and stays quiet when others take their things. How can I help them practice social skills?',
    },
  },
  {
    id: 'teen_boundary',
    title: { zh: '青春期关门顶嘴', zhHant: '青春期關門頂嘴', en: 'Teen door-slamming' },
    question: {
      zh: '孩子进青春期后一回家就锁门，说两句就嫌烦顶嘴，怎么打开话匣子？',
      zhHant: '孩子進青春期後一回家就鎖門，說兩句就嫌煩頂嘴，怎麼打開話匣子？',
      en: 'Since becoming a teenager my child locks their door and snaps back at everything I say. How do I reopen the conversation?',
    },
  },
  {
    id: 'parent_repair',
    title: { zh: '吼完孩子后悔自责', zhHant: '吼完孩子後悔自責', en: 'Repairing after yelling' },
    question: {
      zh: '今天没忍住朝孩子发了大火，现在特别内疚，怎么跟孩子修复关系？',
      zhHant: '今天沒忍住朝孩子發了大火，現在特別內疚，怎麼跟孩子修復關係？',
      en: 'I lost my temper at my child today and feel very guilty now. How do I repair our relationship?',
    },
  },
]

/** sessionStorage key carrying the topic picked on /parent/call-prep. */
export const PREP_TOPIC_STORAGE_KEY = 'minna_prep_topic'

export function savePrepTopic(topic: string | null): void {
  if (typeof window === 'undefined') return
  if (topic) window.sessionStorage.setItem(PREP_TOPIC_STORAGE_KEY, topic)
  else window.sessionStorage.removeItem(PREP_TOPIC_STORAGE_KEY)
}

export function loadPrepTopic(): string {
  if (typeof window === 'undefined') return ''
  return window.sessionStorage.getItem(PREP_TOPIC_STORAGE_KEY) ?? ''
}
