// tests/unit/i18nKeys.test.ts
// F23 ①: the three locale blocks of baseMessages must carry IDENTICAL key
// sets — a missing (or extra) key in any locale shows up as a blank render or
// a raw vue-i18n key fallback at runtime, so parity is pinned structurally
// here instead of per-string spot checks. Values may differ freely (they are
// translations); only the key STRUCTURE is locked.
//
// Pinned leaf-key counts are the real numbers at the time of writing
// (1070/1070/1070 — the plan's 1032 estimate was stale): any locale gaining
// or losing a leaf key flips this test red, forcing all three blocks to be
// edited together.
import { describe, expect, it } from 'vitest'
import { baseMessages } from '../../src/i18n/messages'
import { detectInitialLocale } from '../../src/i18n/index'
import { isVoiceLanguage, storedVoiceLanguage, VOICE_LANGUAGE_STORAGE_KEY } from '../../src/constants/voiceLanguages'
import {
  getDisclaimerCheckboxes,
  getDisclaimerIntro,
  getDisclaimerSections,
} from '../../src/constants/disclaimerSections'
import { getToolboxTools } from '../../src/constants/toolboxTools'
import { getManual, getManuals, MANUAL_IDS } from '../../src/constants/manuals'

type MsgNode = Record<string, unknown>

const LOCALES = ['zh-CN', 'en-US', 'zh-TW'] as const
const PINNED_LEAF_COUNTS: Record<(typeof LOCALES)[number], number> = {
  // A2 (2026-12-24): -5 parent.bottomNav.*, -1 parent.header.minutesLeft,
  // +3 header nav/signOutAction keys, +2 drawer, +4 footer, +1 placeholder.
  // B1 (2026-12-24): +8 parent.home.cat* (library tiles) +3 parent.home.tool*
  // (toolbox teasers; the two placeholder pages reuse the same titles).
  // C4 (2026-12-24): +12 parent.manuals.* (how-to page chrome, three locales).
  // C3 (2026-12-24): +22 parent.checklist.*（页题/说明/年龄/tab×3/分类×4/
  // 题干×4/三选×3/看结果/统计×2/返回首页），三语同步。
  // C2 (2026-12-24): +17 parent.about.* (认识 Dr Minna page, d07/m04).
  //   merge: 1074 + 11 (B1) + 12 (C4) + 22 (C3) + 17 (C2) = 1136.
  // B2 (2026-12-24): +6 parent.login.* (methodA/methodB/wechatComing/wechatNote/
  //   accountLabel/registerAsk, ruling D2) -1 phoneLabel
  //   （账号 label 改「手机号 / 邮箱」）→ 1136 + 6 - 1 = 1141.
  // B3 (2026-12-24): +9 parent.consent.*（cardAiTitle/cardAiBody/cardDataTitle/
  //   cardDataBody/cardNamesTitle/cardNamesBody/nicknameLabel/acceptedTitle/
  //   acceptedCta，参考稿 d08/m05 三语同步；agreeCheckbox 改文案不计 key 数）
  // C5 (2026-12-24): +1 admin.review.minnaConfirmed（d19 发布面板确认框文案，
  //   三语同步）→ 1141 + 9 + 1 = 1151.
  // B4 (2026-12-24): +2 parent.avatarCall.minutesPill/captionIdle（d09/m06
  //   逐字文案「本月面对面聊天还剩 {time}」「我还在听，你可以接着说。」，
  //   三语同步；captionsShow/Hide/OffNote 仅改值不计 key 数）→ 1151 + 2 = 1153.
  // B5 (2026-12-24): +4 parent.summary.avatarLabel/bubbleAsk/detailsTitle/
  //   saveCta（d10/m07 逐字文案「Dr Minna 的 AI 分身」「记下来，下次接着聊」、
  //   参考气泡问句与「本次通话详情」折叠卡标题，三语同步）
  //   → 1153 + 4 = 1157.
  // B6 (2026-12-24): +3 parent.plan.minutesLeft/quotaPre/quotaPost（d13/m09
  //   逐字文案「本月面对面聊天还剩 N 分钟」整行 + 桌面 quota 条三段拆分，
  //   audio 页与 myplan 问候行共用，三语同步）→ 1157 + 3 = 1160.
  // B8 (2026-12-24): +7 parent.plan.greetNickname/greetPlain/lastSaved/
  //   editPill/deletePill/caption/allArchive（d16/m12 逐字文案「你好，{nickname}。」
  //   「上次保存的计划」「修改计划/删除计划」「你开始说话时才计时。……」与
  //   「全部计划与复盘」折叠卡题；plan.title 改「我的计划」只改值不计 key 数，
  //   三语同步）→ 1160 + 7 = 1167.
  // B7 (2026-12-24): +3 parent.toolbox.draftBadge/hubHint/hubSection（d21/m15
  //   工具箱 hub：草稿胶囊/大照片提示行逐字文案 + 页尾「演示视频与打印卡」
  //   折叠区标题，三语同步；页题复用既有 parent.toolbox.title 不计 key 数）
  //   → 1157 + 3 = 1160.
  //   merge: 1157(B6批前基线) — B6 +3 + B8 +7 = 1167; +3 (B7) = 1170.
// B9 (2026-12-24): +6 parent.emergency.contactTitle/referralHk/referralMo/
  //   referralCn/markedLine/continueChat（d18/m13 逐字文案「可以联系」三条转介、
  //   「这段对话已经标记…」「继续聊」，三语同步）→ (B9) 1157+6=1163
  // B10 (2026-12-24): +4 parent.queue.waitLine/offlineMsg/reconnecting/
  //   reconnect（d17 大字等位行「等 {min} 分钟 · 前面还有 {ahead} 位」+ 离线卡
  //   断网文案/重新连接，三语同步）→ (B10) 1163+4=1167
  //   merge(B9+B10 onto B6/B8 mainline): 1170 + 6 (B9) + 4 (B10) = 1180.
// B11 (2026-12-24): +4 parent.library.promptGeneric/minutesLeft/backAria/
  //   nextVideoAria（d11/d12/m08 改版：提示卡通用提示 = texts/d12.prompt 逐字、
  //   分钟小字 = texts/d12.caption 逐字、返回/下一支无障碍标签，三语同步）
  //   → 1157 + 4 = 1161.
  //   merge(B11): 1180 + 4 = 1184.
// B12 (2026-12-24): +1 parent.textChat.titleShort（文字聊天页顶返回+短标题
  //   「文字」，plan B12 modern 对齐；无参考稿页沿用现有 zh 文案惯例，三语同步）
  //   → 1157 + 1 = 1158.
  //   merge(B12): 1184 + 1 = 1185.
// C1 (2026-12-24): +3 parent.disclaimer.*（确认书页外壳：docTitle 标签题/
//   print 下载打印/acceptedNotice 已同意只读提示；正文逐字在 constants，
//   不占 i18n key，三语同步）→ 1157 + 3 = 1160.
  //   merge(C1): 1185 + 3 = 1188.
  // B13 (2026-12-24): +3 parent.notFound.*（404 兜底页 title/copy/backHome，
  //   catch-all 路由 NotFoundPage；参考站无 404 屏，文案按现有惯例三语同步）
  //   → 1188 + 3 = 1191.（随后 B13 死 key 清扫单独减，见下一条日期注释。）
  // B13 sweep (2026-12-24): -14 死 key（每个都先 grep 全仓零引用才删）——
  //   parent.home.quickAskPlaceholder/quickAskButton/quickAskHint（D3 快捷提问条
  //   已移除）、parent.home.navAllVideos（B1 导航卡重排后无消费者）、
  //   parent.consent.versionLabel/withdrawNote（B3 参考稿改版后无消费者）、
  //   parent.avatarCall.minutesLeft（B4 用 minutesPill 替代）、
  //   parent.emergency.kicker/title/reportTitle（B9 d18/m13 重排后弃用）、
  //   admin.review.signInTitle/enterDesk 与 parent.contentReview.selfReviewKpi/
  //   colPending（B9 复核时点名的 4 个审核台死 key，复核后仍零引用）
  //   → 1191 - 14 = 1177.
  // final fix wave (2026-12-24): -1 parent.placeholder.title（死 key：B1 的
  //   ComingSoonPage 占位页下线后零引用，删除前全仓 grep 复核，三语同步；
  //   钉数为单 locale 计，故每个 locale 各减 1）
  //   → 1177 - 1 = 1176.
  // Talk-mode chooser (2026-12-25): +7 parent.talkMode.*（title/kicker/avatar/
  //   avatarSub/voice/voiceSub/usedUp，「想怎么和 Dr Minna 聊聊？」选择框三语同步）
  //   +1 u.cancel（ParentHeader 两处弹层一直在引用却从未入词典的公共「取消」，
  //   选择框的取消按钮复用它；实测三语 u 块都没有这个键）→ 1176 + 8 = 1184.
  // 访客入口 (2026-12-25): +7 parent.guest.*（/guest 页：标题/准备中/说明/未开放/
  //   名额已满/默认错误/用账号登录）+1 parent.header.guestLabel（顶栏访客胶囊），
  //   三语同步 → 1184 + 8 = 1192.
  // Trilingual UI & content pass (2026-12-29): +5 (parent.disclaimer.introAria,
  //   parent.prep.callLangAria, parent.prep.callLangLabel,
  //   parent.header.langSwitcherAria, parent.header.siteTitle),
  //   三语同步 → 1192 + 5 = 1197.
  // Post-call video recommendations (2026-12-30): +6 parent.summary.rec*
  //   (recTitle/recLoading/recWatch/recClose/recFallbackMandarin/recFallbackOther),
  //   三语同步 → 1197 + 6 = 1203.
  // Admin video S3 upload + ASR/MD/embedding + download/delete (2026-12-30):
  //   +10 admin.uploadCenter.video.* + 5 admin.uploadCenter.{actionDownload,
  //   actionDelete,actionDeleteConfirm,errDownload,errDelete} → 1203 + 15 = 1218.
  // Avatar call hangup button copy (2026-12-31): +1 parent.avatarCall.hangup
  //   (挂断 / 掛斷 / Hang up) → 1218 + 1 = 1219.
  'zh-CN': 1219,
  'en-US': 1219,
  'zh-TW': 1219,
}

/** Dot-joined paths of every leaf (non-object) value, e.g. `chat.task.status.running`. */
function leafPaths(node: MsgNode, prefix = ''): string[] {
  return Object.entries(node).flatMap(([key, value]) =>
    typeof value === 'object' && value !== null
      ? leafPaths(value as MsgNode, `${prefix}${key}.`)
      : [`${prefix}${key}`],
  )
}

function block(locale: (typeof LOCALES)[number]): MsgNode {
  return (baseMessages as Record<string, MsgNode>)[locale]
}

describe('i18n trilingual key parity (F23 ①)', () => {
  it('pins the exact leaf-key count of every locale', () => {
    for (const locale of LOCALES) {
      expect(leafPaths(block(locale)), locale).toHaveLength(PINNED_LEAF_COUNTS[locale])
    }
  })

  it('has byte-identical leaf key PATH SETS across all three locales', () => {
    const [zhCn, enUs, zhTw] = LOCALES.map((locale) => leafPaths(block(locale)).sort())
    // Same size AND same membership (sorted, so a one-by-one walk suffices).
    expect(zhCn).toEqual(enUs)
    expect(zhCn).toEqual(zhTw)
  })

  it('has an empty two-by-two diff for every locale pair', () => {
    const paths = new Map(LOCALES.map((locale) => [locale, new Set(leafPaths(block(locale)))]))
    for (let i = 0; i < LOCALES.length; i++) {
      for (let j = i + 1; j < LOCALES.length; j++) {
        const a = paths.get(LOCALES[i])!
        const b = paths.get(LOCALES[j])!
        const onlyInA = [...a].filter((key) => !b.has(key))
        const onlyInB = [...b].filter((key) => !a.has(key))
        expect(onlyInA, `keys only in ${LOCALES[i]}`).toEqual([])
        expect(onlyInB, `keys only in ${LOCALES[j]}`).toEqual([])
      }
    }
  })

  it('leaves no leaf empty or non-string in any locale', () => {
    for (const locale of LOCALES) {
      const node = block(locale)
      const empties = leafPaths(node).filter((path) => {
        let value: unknown = node
        for (const part of path.split('.')) value = (value as MsgNode)[part]
        return typeof value !== 'string' || value.trim().length === 0
      })
      expect(empties, locale).toEqual([])
    }
  })

  it('contains zero untranslated CJK characters in en-US messages', () => {
    const enNode = block('en-US')
    const cjk = /[\u4e00-\u9fff]/
    const leaks = leafPaths(enNode).filter((path) => {
      let value: unknown = enNode
      for (const part of path.split('.')) value = (value as MsgNode)[part]
      return typeof value === 'string' && cjk.test(value)
    })
    expect(leaks, 'en-US keys containing CJK characters').toEqual([])
  })
})

describe('yue speaker UI fallback vs voice pin (F23 ③, frontend half)', () => {
  it('maps a Cantonese browser locale to the zh-TW UI dictionary', () => {
    // No stored UI locale: detection falls through to navigator.language.
    window.localStorage.removeItem('cyberverse.locale')
    const original = window.navigator.language
    Object.defineProperty(window.navigator, 'language', {
      value: 'zh-HK',
      configurable: true,
    })
    try {
      // zh-HK (also zh-MO / zh-Hant-HK …) carries traditional characters, so
      // the UI dictionary resolves to zh-TW — the zh-CN dict would be wrong.
      expect(detectInitialLocale()).toBe('zh-TW')
    } finally {
      Object.defineProperty(window.navigator, 'language', {
        value: original,
        configurable: true,
      })
    }
  })

  it('keeps the voice session pin yue — independent of the UI locale', () => {
    window.localStorage.setItem(VOICE_LANGUAGE_STORAGE_KEY, 'yue')
    // The spoken-language axis only offers zh-CN | yue | en; yue survives as
    // its own value (it is never collapsed into a UI locale).
    expect(isVoiceLanguage('yue')).toBe(true)
    expect(storedVoiceLanguage()).toBe('yue')
    window.localStorage.removeItem(VOICE_LANGUAGE_STORAGE_KEY)
  })
})

describe('trilingual content constants (disclaimer, toolbox, manuals)', () => {
  it('returns distinct, non-empty zh-CN, zh-TW, and en-US disclaimer intro, sections, and checkboxes', () => {
    const intros = LOCALES.map((l) => getDisclaimerIntro(l))
    expect(new Set(intros.map((i) => i.title)).size).toBe(3)
    expect(new Set(intros.map((i) => i.intro)).size).toBe(3)

    const sectionsByLocale = LOCALES.map((l) => getDisclaimerSections(l))
    for (const sections of sectionsByLocale) {
      expect(sections).toHaveLength(6)
      for (const sec of sections) {
        expect(sec.heading.trim().length).toBeGreaterThan(0)
        if (sec.id !== 's6') expect(sec.paragraphs[0]?.trim().length).toBeGreaterThan(0)
      }
    }
    expect(new Set(sectionsByLocale.map((s) => s[0].heading)).size).toBe(3)
    expect(new Set(sectionsByLocale.map((s) => s[0].paragraphs[0])).size).toBe(3)

    const checksByLocale = LOCALES.map((l) => getDisclaimerCheckboxes(l))
    for (const checks of checksByLocale) {
      expect(checks).toHaveLength(4)
      for (const item of checks) expect(item.text.trim().length).toBeGreaterThan(0)
    }
    expect(new Set(checksByLocale.map((c) => c[0].text)).size).toBe(3)

    // zh-HK maps to zh-TW formal written Chinese
    expect(getDisclaimerIntro('zh-HK')).toEqual(getDisclaimerIntro('zh-TW'))
  })

  it('returns distinct, non-empty zh-CN, zh-TW, and en-US toolbox tools', () => {
    const byLocale = LOCALES.map((l) => getToolboxTools(l))
    for (const tools of byLocale) {
      expect(tools).toHaveLength(5)
      for (const tool of tools) {
        expect(tool.title.trim().length).toBeGreaterThan(0)
        expect(tool.blurb.trim().length).toBeGreaterThan(0)
      }
    }
    for (let i = 0; i < 5; i++) {
      expect(new Set(byLocale.map((list) => list[i].blurb)).size).toBe(3)
    }
    expect(getToolboxTools('zh-Hant-HK')).toEqual(getToolboxTools('zh-TW'))
  })

  it('returns distinct, non-empty zh-CN, zh-TW, and en-US manuals for all 5 tools', () => {
    for (const id of MANUAL_IDS) {
      const entries = LOCALES.map((l) => getManual(id, l))
      for (const m of entries) {
        expect(m.title.trim().length).toBeGreaterThan(0)
        expect(m.short.trim().length).toBeGreaterThan(0)
        expect(m.sections.what[0]?.trim().length).toBeGreaterThan(0)
        expect(m.sections.when[0]?.trim().length).toBeGreaterThan(0)
        expect(m.sections.steps.length).toBeGreaterThan(0)
        expect(m.sections.say.length).toBeGreaterThan(0)
        expect(m.sections.caution[0]?.trim().length).toBeGreaterThan(0)
        expect(m.sections.source.trim().length).toBeGreaterThan(0)
      }
      expect(new Set(entries.map((m) => m.sections.what[0])).size).toBe(3)
      expect(new Set(entries.map((m) => m.sections.steps[0])).size).toBe(3)
      expect(new Set(entries.map((m) => m.sections.source)).size).toBe(3)
    }
    expect(getManuals('zh-HK')).toEqual(getManuals('zh-TW'))
  })
})
