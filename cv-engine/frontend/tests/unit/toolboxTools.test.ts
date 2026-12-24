// tests/unit/toolboxTools.test.ts
// B7（UI 对齐 07_WEBSITE）：工具箱 hub（参考 07_WEBSITE/src/toolbox.tsx 的
// ToolboxHub 组件，桌面 d21 / 移动 m15）的五张固定工具卡常量。
// 本测试钉住：恰好 5 个 id（参考站 TOOLS 表同序）、title/blurb 逐字文案
// （唯一来源 07_WEBSITE/src/texts/d21-toolbox.json；2026-12-24 与 m15 移动稿
// 逐字比对零漂移）、manualRoute 指向 C4 建成的 /parent/manual-<id>、
// photo 指向 A1 拷入的 src/assets/ref/ 资产、大照片热区几何（d21 HOTSPOTS 逐值）。
import { existsSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, expect, it } from 'vitest'
import { TOOLBOX_HOTSPOTS, TOOLBOX_TOOLS, type ToolboxToolId } from '../../src/constants/toolboxTools'

// vitest 以 frontend/ 为工作目录运行（package.json scripts.test）。
const REF_ASSET_DIR = resolve(process.cwd(), 'src/assets/ref')

// 逐字文案（07_WEBSITE/src/texts/d21-toolbox.json 的 value 原文，含标点）。
const TITLES: Record<ToolboxToolId, string> = {
  zones: '情绪调节区',
  pride: 'PRIDE 技巧（PCIT）',
  planb: '协作解决问题 · B 计划',
  thermometer: '情绪温度计',
  schedule: '视觉时间表',
}
const BLURBS: Record<ToolboxToolId, string> = {
  zones: '用四种颜色，帮孩子说出自己现在的状态。',
  pride: '每天五分钟特别游戏时间，用五个技巧陪孩子玩。',
  planb: '平静的时候，和孩子一起想办法解决反复出现的难题。',
  thermometer: '用 0 到 5 级，看见情绪有多强，提前准备应对的办法。',
  schedule: '用图片排好接下来要做的事，减少催促和争执。',
}

// d21 toolbox-open.jpg（1536×1152）里五件工具的热区，百分比 x/y/w/h
// （07_WEBSITE/src/toolbox.tsx 的 HOTSPOTS 表逐值）。
const REF_HOTSPOTS: Record<ToolboxToolId, [number, number, number, number]> = {
  zones: [19.3, 22.6, 24.4, 17.5],
  pride: [47.5, 19.4, 13, 17.9],
  planb: [26, 42.5, 36.5, 18.6],
  thermometer: [62.9, 17.9, 18.5, 49.8],
  schedule: [24.1, 61.1, 38.4, 15.3],
}

describe('B7 toolboxTools 常量（参考 d21 / m15 工具箱 hub）', () => {
  it('exports exactly the five reference ids in reference order', () => {
    expect(TOOLBOX_TOOLS.map(tool => tool.id)).toEqual([
      'zones',
      'pride',
      'planb',
      'thermometer',
      'schedule',
    ])
  })

  it('every card carries the verbatim d21 title and blurb', () => {
    for (const tool of TOOLBOX_TOOLS) {
      expect(tool.title, tool.id).toBe(TITLES[tool.id])
      expect(tool.blurb, tool.id).toBe(BLURBS[tool.id])
    }
  })

  it('每张卡都指向 C4 建成的使用说明路由 /parent/manual-<id>', () => {
    for (const tool of TOOLBOX_TOOLS) {
      expect(tool.manualRoute, tool.id).toBe(`/parent/manual-${tool.id}`)
    }
  })

  it('每张卡的照片资产已拷入 src/assets/ref/（A1 资产清单）', () => {
    for (const tool of TOOLBOX_TOOLS) {
      expect(existsSync(`${REF_ASSET_DIR}/tool-${tool.id}.jpg`), `tool-${tool.id}.jpg`).toBe(true)
      expect(tool.photo, tool.id).toContain(`tool-${tool.id}`)
    }
  })

  it('大照片 toolbox-open.jpg 已拷入，热区几何与参考站 HOTSPOTS 表逐值一致', () => {
    expect(existsSync(`${REF_ASSET_DIR}/toolbox-open.jpg`)).toBe(true)
    expect(Object.keys(TOOLBOX_HOTSPOTS).sort()).toEqual(
      ['zones', 'pride', 'planb', 'thermometer', 'schedule'].sort(),
    )
    for (const id of Object.keys(REF_HOTSPOTS) as ToolboxToolId[]) {
      expect(TOOLBOX_HOTSPOTS[id], id).toEqual(REF_HOTSPOTS[id])
      const [x, y, w, h] = TOOLBOX_HOTSPOTS[id]
      // 百分比几何必须落在图片内（右上角越界即热区写错）。
      expect(x).toBeGreaterThanOrEqual(0)
      expect(y).toBeGreaterThanOrEqual(0)
      expect(x + w).toBeLessThanOrEqual(100)
      expect(y + h).toBeLessThanOrEqual(100)
    }
  })
})
