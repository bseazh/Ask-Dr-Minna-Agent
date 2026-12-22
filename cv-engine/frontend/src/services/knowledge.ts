/**
 * Wave 14 (Spec 18): shared knowledge-citation contract.
 *
 * The brain streams two lightweight `minna_meta` SSE frames (stage
 * "searching" / "citations") ahead of the spoken reply, and the voice engine
 * relays the same knowledge as `kb_status` / `citations` events on
 * /ws/chat/{sessionId}. Everything UI-facing is normalised here so the
 * citation pill, the searching hint and the SSE/WS parsers share one
 * defensive sanitation pass: no `viking://` URIs, no `.md` filenames, no raw
 * English slugs and no emoji ever reach the rendered parent surfaces.
 */

export interface ChatKnowledgeCitation {
  title: string
  section?: string
  excerpt?: string
  /** Backend wire value ("L0"/"L1"/"L2"); mapped to plain-language badges in the UI. */
  depth?: string
  is_dr_minna?: boolean
}

export interface ChatKnowledgeMeta {
  stage: 'searching' | 'citations'
  label?: string
  latency_ms?: number
  rewritten_query?: boolean
  citations?: ChatKnowledgeCitation[]
}

export interface ChatHistoryTurn {
  role: 'user' | 'assistant'
  content: string
}

export interface EngineKnowledgeEvent {
  kind: 'kb_status' | 'citations'
  stage: 'searching' | 'citations'
  label: string
  citations: ChatKnowledgeCitation[]
}

const SEARCHING_STAGES = new Set(['searching'])
const CITATION_STAGES = new Set(['citations'])

/** Raw-URI / filename / English-slug leakage: hard red line, never rendered.
 *  Slug semantics mirror the brain's _SLUG_TOKEN_RE: `iy-*` book slugs are a
 *  leak at ANY segment count (D-F09-3: "iy-ignore" slipped through the old
 *  3+-segment rule), while generic kebab tokens stay at 3+ so ordinary
 *  parenting vocabulary ("time-out") survives. */
const TECH_LEAK_RE = new RegExp(
  'viking://'                       // raw OpenViking URI
  + '|\\.md\\b'                     // markdown filename
  + '|\\b(?:iy-[a-z0-9]+(?:-[a-z0-9]+)*|[a-z0-9]+(?:-[a-z0-9]+){2,})\\b',
  'i',
)

/** Emoji + variation selectors + ZWJ: the whole site is emoji-free by design. */
const EMOJI_RE = /[\p{Extended_Pictographic}\u{FE0F}\u{200D}\u{20E3}]/gu

/** Markdown noise that must not leak from the deep-read excerpts. */
const MARKDOWN_NOISE_RE = /[#*`_]{1,}|^\s*\d+\.\s/gm

export function containsEmoji(text: string): boolean {
  EMOJI_RE.lastIndex = 0
  return EMOJI_RE.test(text)
}

export function containsTechnicalLeak(text: string): boolean {
  return TECH_LEAK_RE.test(text)
}

/** Strip emoji, markdown noise and control chars; collapse to one tidy line. */
function sanitizeLine(value: unknown, maxLength: number): string {
  if (typeof value !== 'string') return ''
  const flat = value
    .replace(/<[^>]+>/g, '')
    .replace(MARKDOWN_NOISE_RE, ' ')
    .replace(EMOJI_RE, '')
    .replace(/[\r\n\t]+/g, ' ')
    .replace(/\s{2,}/g, ' ')
    .trim()
  return flat.length > maxLength ? `${flat.slice(0, maxLength).trimEnd()}…` : flat
}

/**
 * Defensive citation pass: drop any field that still carries technical
 * leakage, drop the whole entry when nothing readable remains, and cap the
 * excerpt length so the expanded card stays a calm skim.
 */
export function sanitizeCitations(raw: unknown): ChatKnowledgeCitation[] {
  if (!Array.isArray(raw)) return []
  const cleaned: ChatKnowledgeCitation[] = []
  for (const entry of raw) {
    if (!entry || typeof entry !== 'object') continue
    const source = entry as Record<string, unknown>
    const title = sanitizeLine(source.title, 80)
    if (!title || containsTechnicalLeak(title)) continue
    const section = sanitizeLine(source.section, 80)
    const excerpt = sanitizeLine(source.excerpt, 220)
    const citation: ChatKnowledgeCitation = {
      title,
      ...(section && !containsTechnicalLeak(section) ? { section } : {}),
      ...(excerpt && !containsTechnicalLeak(excerpt) ? { excerpt } : {}),
      ...(typeof source.depth === 'string' ? { depth: source.depth } : {}),
      ...(source.is_dr_minna === true ? { is_dr_minna: true } : {}),
    }
    cleaned.push(citation)
  }
  return cleaned
}

/** "L2" is 深度原文 (full deep-read); everything else stays a calm 概览. */
export function isDeepRead(depth: string | undefined): boolean {
  return depth === 'L2'
}

/** The pill headline follows the strongest hit: 周博士理念 vs 育儿资料库. */
export function isDrMinnaCitations(citations: ChatKnowledgeCitation[]): boolean {
  return citations.some(citation => citation.is_dr_minna === true)
}

/**
 * SSE wire shape: brain emits bare `data: {"minna_meta": {...}}` frames and
 * the business API may relay them inside an OpenAI-style chunk as a sibling
 * of `choices`. Unknown stages resolve to null and are never treated as text.
 */
export function parseSseKnowledgeMeta(payload: unknown): ChatKnowledgeMeta | null {
  if (!payload || typeof payload !== 'object') return null
  const chunk = payload as Record<string, unknown>
  const meta =
    chunk.minna_meta && typeof chunk.minna_meta === 'object'
      ? (chunk.minna_meta as Record<string, unknown>)
      : (() => {
          const choices = chunk.choices
          const choice = Array.isArray(choices) ? (choices[0] as Record<string, unknown> | undefined) : undefined
          const delta = choice?.delta as Record<string, unknown> | undefined
          return delta?.minna_meta && typeof delta.minna_meta === 'object'
            ? (delta.minna_meta as Record<string, unknown>)
            : null
        })()
  if (!meta) return null
  const stage = typeof meta.stage === 'string' ? meta.stage : ''
  if (SEARCHING_STAGES.has(stage)) {
    const out: ChatKnowledgeMeta = { stage: 'searching' }
    if (typeof meta.label === 'string' && meta.label) out.label = sanitizeLine(meta.label, 60)
    return out
  }
  if (CITATION_STAGES.has(stage)) {
    const out: ChatKnowledgeMeta = { stage: 'citations', citations: sanitizeCitations(meta.citations) }
    if (typeof meta.label === 'string' && meta.label) out.label = sanitizeLine(meta.label, 60)
    if (typeof meta.latency_ms === 'number') out.latency_ms = meta.latency_ms
    if (meta.rewritten_query === true) out.rewritten_query = true
    return out
  }
  return null
}

/**
 * Voice-engine wire shape on /ws/chat/{sessionId}: `{"type":"kb_status",...}`
 * and `{"type":"citations",...}` events (Spec 18 BE-3). Anything else (and
 * anything leaky) resolves to null so transcript handling stays untouched.
 */
export function parseEngineKnowledgeEvent(data: unknown): EngineKnowledgeEvent | null {
  if (!data || typeof data !== 'object') return null
  const frame = data as Record<string, unknown>
  const kind = frame.type === 'kb_status' || frame.type === 'citations' ? frame.type : null
  if (!kind) return null
  const stage = typeof frame.stage === 'string' ? frame.stage : kind === 'kb_status' ? 'searching' : 'citations'
  if (SEARCHING_STAGES.has(stage)) {
    const label = typeof frame.label === 'string' && frame.label && !containsTechnicalLeak(frame.label)
      ? frame.label
      : ''
    return { kind, stage: 'searching', label, citations: [] }
  }
  if (CITATION_STAGES.has(stage)) {
    return { kind, stage: 'citations', label: '', citations: sanitizeCitations(frame.citations) }
  }
  return null
}

/**
 * Build the multi-turn retrieval window (Spec 18 BE-2): the last `max`
 * completed turns, mapped to brain roles, each capped at 500 characters.
 */
export function buildHistoryWindow(
  turns: Array<{ role: 'parent' | 'minna' | 'doctor'; content: string }>,
  max = 4,
): ChatHistoryTurn[] {
  return turns
    .filter(turn => turn.content.trim())
    .slice(-max)
    .map(turn => ({
      role: turn.role === 'parent' ? ('user' as const) : ('assistant' as const),
      content: turn.content.trim().slice(0, 500),
    }))
}
