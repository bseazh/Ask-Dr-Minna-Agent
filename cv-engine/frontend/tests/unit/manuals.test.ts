// tests/unit/manuals.test.ts
// C4（UI 对齐 07_WEBSITE）：五份工具使用说明共用一个模板（参考
// 07_WEBSITE/src/toolbox.tsx 的 Manual 组件；桌面 d22–d26 / 移动 m16–m20）。
// 本测试钉住内容常量的结构（恰好 5 个 id、每页「怎么做」步骤数与「可以说」
// 条数）与逐字文案。文案唯一来源是 07_WEBSITE/src/texts/ 的 d22…d26 + m16…m20
// 对应 JSON（桌面稿为基准；2026-12-24 与五份移动稿逐字比对，零漂移）。
import { existsSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, expect, it } from 'vitest'
import { MANUALS, MANUAL_IDS, type ManualId } from '../../src/constants/manuals'

// vitest 以 frontend/ 为工作目录运行（package.json scripts.test）。
const REF_ASSET_DIR = resolve(process.cwd(), 'src/assets/ref')

// 参考稿各屏的 steps/says 参数（d22–d26 屏文件的 <Manual steps=…/> 逐值）。
const STEP_COUNTS: Record<ManualId, number> = {
  zones: 5,
  pride: 5,
  planb: 3,
  thermometer: 5,
  schedule: 5,
}
const SAY_COUNTS: Record<ManualId, number> = {
  zones: 3,
  pride: 3,
  planb: 2,
  thermometer: 2,
  schedule: 2,
}

// 逐字文案（07_WEBSITE/src/texts/*.json 的 value 原文，含标点）。
const TITLES: Record<ManualId, string> = {
  zones: '情绪调节区',
  pride: 'PRIDE 技巧（PCIT）',
  planb: '协作解决问题 · B 计划',
  thermometer: '情绪温度计',
  schedule: '视觉时间表',
}
const SHORTS: Record<ManualId, string> = {
  zones: '用四种颜色，帮孩子说出自己现在的状态。',
  pride: '每天五分钟特别游戏时间，用五个技巧陪孩子玩。',
  planb: '平静的时候，和孩子一起想办法解决反复出现的难题。',
  thermometer: '用 0 到 5 级，看见情绪有多强，提前准备应对的办法。',
  schedule: '用图片排好接下来要做的事，减少催促和争执。',
}

describe('C4 manuals 常量（参考 d22–d26 / m16–m20）', () => {
  it('exports exactly the five reference ids in reference order', () => {
    expect(MANUAL_IDS).toEqual(['zones', 'pride', 'planb', 'thermometer', 'schedule'])
    expect(Object.keys(MANUALS).sort()).toEqual([...MANUAL_IDS].sort())
  })

  it('every manual is a draft (badge) with verbatim title and short', () => {
    for (const id of MANUAL_IDS) {
      const manual = MANUALS[id]
      expect(manual.draftBadge, id).toBe(true)
      expect(manual.title, id).toBe(TITLES[id])
      expect(manual.short, id).toBe(SHORTS[id])
    }
  })

  it('「怎么做」步骤数与参考一致（zones5 / pride5 / planb3 / thermometer5 / schedule5）', () => {
    for (const id of MANUAL_IDS) {
      expect(MANUALS[id].sections.steps, id).toHaveLength(STEP_COUNTS[id])
    }
  })

  it('「可以这样说」条数与参考一致（zones3 / pride3 / planb2 / thermometer2 / schedule2）', () => {
    for (const id of MANUAL_IDS) {
      expect(MANUALS[id].sections.say, id).toHaveLength(SAY_COUNTS[id])
    }
  })

  it('是什么/什么时候用/要留意各为单段，出处行存在且标注家长简介', () => {
    for (const id of MANUAL_IDS) {
      const sections = MANUALS[id].sections
      expect(sections.what, id).toHaveLength(1)
      expect(sections.when, id).toHaveLength(1)
      expect(sections.caution, id).toHaveLength(1)
      expect(sections.what[0].length, id).toBeGreaterThan(20)
      expect(sections.when[0].length, id).toBeGreaterThan(10)
      expect(sections.caution[0].length, id).toBeGreaterThan(10)
      expect(sections.source, id).toContain('本页是家长简介')
    }
  })

  it('逐字抽查：与 texts JSON 原文完全一致（每份手册至少 2 处整句）', () => {
    // zones (d22)
    expect(MANUALS.zones.sections.what[0]).toBe(
      '把感受和身体的状态分成四个区，用颜色来代表：蓝色区是能量低，比如累、难过、无聊；' +
        '绿色区是平静、专注、准备好；黄色区是能量升高，比如烦躁、紧张、兴奋过头；' +
        '红色区是非常强烈、快要失控，比如暴怒、惊慌。没有哪个区是“坏”的，每个区都很正常。' +
        '重点是先认出自己在哪个区，再选一个办法帮自己回到合适的状态。',
    )
    expect(MANUALS.zones.sections.steps[1]).toBe('每天找一两个时刻问：“你现在在哪个区？”大人也说出自己的区。')
    expect(MANUALS.zones.sections.say[0]).toBe('「我看到你的拳头握得很紧，你现在是不是在黄色区？」')
    expect(MANUALS.zones.sections.caution[0]).toBe(
      '不要把红色区当成惩罚，也不要说“你又在红色区了”。孩子年纪小的时候，可以先只用两三种颜色。',
    )
    // pride (d23)
    expect(MANUALS.pride.sections.steps[0]).toBe('P 具体表扬（Praise）：清楚说出你喜欢的行为。')
    expect(MANUALS.pride.sections.say[1]).toBe('孩子：「这是大房子。」你：「你搭了一座大房子。」（复述）')
    expect(MANUALS.pride.sections.source).toBe(
      '来自亲子互动治疗（Parent-Child Interaction Therapy，PCIT），由 Sheila Eyberg 博士发展。' +
        '本页是家长简介，不能代替由受训治疗师进行的 PCIT。',
    )
    // planb (d24)
    expect(MANUALS.planb.sections.when[0]).toBe(
      '同一个问题一再发生的时候。最好提前谈，在双方都平静时进行，不在冲突当下。',
    )
    expect(MANUALS.planb.sections.steps[2]).toBe(
      '邀请一起想办法：“我们能不能想个办法，既照顾到你的想法，也照顾到我的担心？”' +
        '选一个双方都觉得做得到的办法，试一段时间，再一起检讨。',
    )
    // thermometer (d25)
    expect(MANUALS.thermometer.sections.steps[2]).toBe(
      '为每一级选一个办法：1 到 2 级可以说出来，3 级去喝水或深呼吸，4 到 5 级先到安全的地方，大人陪着。',
    )
    expect(MANUALS.thermometer.sections.say[0]).toBe('「我看你现在大概是 3 级，要不要先去喝口水？」')
    // schedule (d26)
    expect(MANUALS.schedule.sections.steps[4]).toBe('行程有变化时，提前换卡，并告诉孩子。')
    expect(MANUALS.schedule.sections.say[1]).toBe('「先刷牙，然后就可以看书了。」')
  })

  it('每份手册的插图资产已拷入 src/assets/ref/（A1 资产清单）', () => {
    for (const id of MANUAL_IDS) {
      expect(existsSync(`${REF_ASSET_DIR}/tool-${id}.jpg`), `tool-${id}.jpg`).toBe(true)
    }
  })
})
