// 「和 Dr Minna 聊聊」小结卡接推荐视频——源码钉。
// 仓库没有 @vue/test-utils（见 talkModePages.test.ts），沿用「读源码 + 词典」的做法不进 DOM。
//
// 背景（2026-12-31）：推荐视频区块只做在数字人通话挂断页 CallSummaryPage 上，
// 「聊聊」模式的 VoiceSessionPage 小结卡（核心困扰 / 建议 / 沟通话术）压根没接，
// 所以 ADHD 那通「聊聊」挂断后不出推荐视频。这里把两条链路的契约钉住：
//   - 小结卡内嵌推荐区块，挂断后非阻塞请求 POST /catalog/recommend；
//   - L2 语音会话的轮次不落库（chat_messages 没有行），所以内存里的 logTurns
//     必须作为 query 兜底一起送出去，否则后端拿不到上下文只会返回空；
//   - fail-closed：空 / 出错时整块隐藏，不打扰小结。
import { existsSync, readFileSync } from 'node:fs'
import { join, resolve } from 'node:path'
import { describe, expect, it } from 'vitest'
import { baseMessages } from '../../src/i18n/messages'

const srcRoot = resolve(import.meta.dirname, '../../src')

function src(relativePath: string): string {
  const file = join(srcRoot, relativePath)
  return existsSync(file) ? readFileSync(file, 'utf8') : ''
}

/** 取 `(async) function name(...): T { ... }` 的函数体（按大括号配平到收尾的顶格 `}`，
 *  体内 try/catch 的嵌套 `}` 不会提前截断）。 */
function functionBody(source: string, name: string): string {
  const open = source.match(new RegExp(`\\n(?:async )?function ${name}\\([^)]*\\)[^\\n]*\\{`))
  if (!open || open.index === undefined) return ''
  let depth = 1
  let i = open.index + open[0].length
  const start = i
  while (i < source.length && depth > 0) {
    const ch = source[i]
    if (ch === '{') depth++
    else if (ch === '}') depth--
    i++
  }
  return source.slice(start, i - 1)
}

const page = src('pages/parent/VoiceSessionPage.vue')
const summaryPage = src('pages/parent/CallSummaryPage.vue')

type MsgNode = Record<string, unknown>
function deepGet(node: MsgNode, path: string): unknown {
  let value: unknown = node
  for (const part of path.split('.')) value = (value as MsgNode)[part]
  return value
}

describe('VoiceSessionPage 小结卡接推荐视频', () => {
  it('挂断出小结的同时非阻塞拉推荐（showReport 里调 loadRecommendations）', () => {
    const body = functionBody(page, 'showReport')
    expect(body).toContain('void loadRecommendations()')
    // 必须在拉小结之前就发起，和 Brain 小结并行，而不是等小结回来。
    expect(body.indexOf('void loadRecommendations()')).toBeLessThan(body.indexOf('generateSessionReport('))
  })

  it('内存里的通话轮次作为 query 兜底送出去（L2 聊聊不落库）', () => {
    const load = functionBody(page, 'loadRecommendations')
    expect(load).toContain('fetchRecommendedVideos(')
    expect(load).toContain('session_id: sessionId.value || null')
    expect(load).toContain('query: query || null')
    expect(load).toContain('limit: 3')

    const query = functionBody(page, 'transcriptAsQuery')
    expect(query).toContain('logTurns.value')
    expect(query).toContain('.slice(0, 1500)')
  })

  it('fail-closed：出错 / 空结果时清空并隐藏，不抛到小结卡', () => {
    const load = functionBody(page, 'loadRecommendations')
    expect(load).toContain('recItems.value = []')
    expect(load).toMatch(/catch\s*\{[\s\S]*?recItems\.value = \[\]/)
    expect(page).toContain('v-if="recLoading || recItems.length > 0"')
  })

  it('推荐区块嵌在小结卡 section 内部，不是和它互斥', () => {
    const cardStart = page.indexOf('<section v-if="viewState === \'report\'"')
    const recStart = page.indexOf('data-testid="voice-recommendations"')
    const callStart = page.indexOf("viewState === 'call'")
    expect(cardStart).toBeGreaterThan(-1)
    expect(recStart).toBeGreaterThan(cardStart)
    expect(recStart).toBeLessThan(callStart)
    // 推荐 section 的 v-if 不能是 v-else-if——那会和小结卡互斥。
    expect(page).not.toMatch(/v-else-if="recLoading \|\| recItems\.length > 0"/)
  })

  it('推荐卡片可点开播放，带封面 / 时长 / 推荐理由 / 观看引导', () => {
    expect(page).toContain('data-testid="rec-player"')
    expect(page).toContain('data-testid="rec-player-close"')
    expect(page).toContain('@click="openVideo(item)"')
    expect(page).toContain('@click="closeVideo"')
    expect(page).toContain(':src="toMediaUrl(activeVideo.play_url)"')
    expect(page).toContain('formatDuration(item.duration_seconds)')
    expect(page).toContain('item.reason')
    expect(page).toContain(`t('parent.summary.recWatch')`)
  })

  it('重新开聊时清空推荐（不残留上一通的视频）', () => {
    const restart = functionBody(page, 'restartChat')
    expect(restart).toContain('recItems.value = []')
    expect(restart).toContain('activeVideo.value = null')
  })

  it('复用 CallSummaryPage 的 parent.summary.* 文案 key，三语都有', () => {
    for (const key of ['recTitle', 'recLoading', 'recClose', 'recWatch', 'recFallbackMandarin', 'recFallbackOther']) {
      expect(page).toContain(`t('parent.summary.${key}')`)
      for (const locale of ['zh-CN', 'zh-TW', 'en-US']) {
        expect(deepGet((baseMessages as Record<string, MsgNode>)[locale], `parent.summary.${key}`), `${locale}.${key}`).toBeTruthy()
      }
    }
    // 同一套 key 在 CallSummaryPage 上也在用，两条链路口径一致。
    expect(summaryPage).toContain(`t('parent.summary.recTitle')`)
  })

  it('推荐样式类齐（和 CallSummaryPage 同名同款）', () => {
    for (const cls of ['.rec-section', '.rec-heading', '.rec-player-card', '.rec-video', '.rec-grid', '.rec-card', '.rec-thumb', '.rec-duration', '.rec-lang-badge', '.rec-card-title', '.rec-card-reason', '.rec-watch-cta']) {
      expect(page, cls).toContain(`${cls} {`)
      expect(summaryPage, cls).toContain(`${cls} {`)
    }
  })
})
