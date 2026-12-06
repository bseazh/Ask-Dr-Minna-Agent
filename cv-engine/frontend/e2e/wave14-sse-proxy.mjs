// Wave 14 (Spec 18) E2E helper: a transparent business-API proxy that scripts
// the /api/v1/chat/text SSE lane with the Spec 18 `minna_meta` frames
// (stage searching / citations) ahead of the streamed reply.
//
// Why: the FE ships ahead of the brain (BE-1/BE-2). These locks pin the wire
// contract the backend must speak — exactly like the Wave 12 session-mint
// gate in 07-voice-page.spec.ts. Everything else proxies untouched to the
// dedicated E2E backend on 18118, so auth / consent / admit stay real.
//
// Run (from cv-engine/frontend):
//   node e2e/wave14-sse-proxy.mjs &
//   WAVE14_SSE_STUB=1 MINNA_CORE_PROXY_TARGET=http://127.0.0.1:18199 \
//     npx playwright test e2e/wave14-citations.spec.ts
//
// Captured /chat/text request bodies are appended (atomically) to
// ${TMPDIR}/wave14_chat_bodies.json so the spec can assert the Wave 14
// multi-round `history` payload.
import http from 'node:http'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'

const UPSTREAM = process.env.WAVE14_UPSTREAM || 'http://127.0.0.1:18118'
const PORT = Number(process.env.WAVE14_PORT || 18199)
const CAPTURE_FILE = path.join(os.tmpdir(), 'wave14_chat_bodies.json')

// --- scripted Spec 18 conversations -----------------------------------------

const Q1 = '孩子写作业发脾气怎么办？'
const Q2 = '那还是不听怎么办'
const Q_VOICE = '孩子早上不肯起床怎么办？'

// Slow lanes for the evidence screenshots: a long searching window so the
// calm "正在查阅周博士资料" state can be captured reliably. Never used by
// the E2E assertions.
const Q_SLOW_CHAT = '孩子沉迷手机怎么办？'
const Q_SLOW_VOICE = '孩子写作业总是拖拉怎么办？'

const A1 = '先蹲下来，和孩子一起把情绪说出来。'
const A2 = '先连心再教路：用温和陪伴帮孩子降回思考区。'
const A_VOICE = '提前十分钟给出预告，给孩子一个可以掌控的过渡。'

const DR_CITATION = {
  title: '《先连心，再教路》',
  section: '情绪像水：先疏导，再引流',
  excerpt: '情绪像水一样需要疏导而不是堵住，先看清孩子处在红灯还是黄灯状态，再用温和陪伴帮他降回思考区。',
  depth: 'L2',
  is_dr_minna: true,
}

// Deliberately leaky entry: the FE sanitizer must drop it, the pill then
// counts only the two clean references (周博士理念 · 参考 2 处).
const LEAKY_CITATION = {
  title: 'viking://resources/parenting-books/Dr-Minna-Library_ch04.md',
  section: 'Dr-Minna-Library_ch04_v0.2',
  excerpt: 'read parenting-books-emotions.md for details',
  depth: 'L2',
  is_dr_minna: true,
}

const LIB_CITATION = {
  title: '《正面管教》',
  section: '先连接，再纠正',
  excerpt: '孩子感觉更好，才能做得更好；先连接情感，再引导行为。',
  depth: 'L1',
}

const VOICE_CITATION = {
  title: '《如何说孩子才会听，怎么听孩子才肯说》',
  section: '起床的仪式感',
  excerpt: '提前十分钟给出预告，给孩子一个可以掌控的过渡，比反复催促更有效。',
  depth: 'L1',
}

const SCRIPTS = {
  [Q1]: {
    searchingAfterMs: 0,
    citationsAfterMs: 900,
    citations: [DR_CITATION, LEAKY_CITATION, LIB_CITATION],
    rewritten: false,
    reply: A1,
  },
  [Q2]: {
    searchingAfterMs: 0,
    citationsAfterMs: 600,
    citations: [LIB_CITATION],
    rewritten: true,
    reply: A2,
  },
  [Q_VOICE]: {
    searchingAfterMs: 0,
    citationsAfterMs: 700,
    citations: [VOICE_CITATION],
    rewritten: false,
    reply: A_VOICE,
  },
  [Q_SLOW_CHAT]: {
    searchingAfterMs: 0,
    citationsAfterMs: 6000,
    citations: [DR_CITATION, LIB_CITATION],
    rewritten: false,
    reply: A1,
  },
  [Q_SLOW_VOICE]: {
    searchingAfterMs: 0,
    citationsAfterMs: 6000,
    citations: [VOICE_CITATION],
    rewritten: false,
    reply: A_VOICE,
  },
}

// One JSON body per line: the spec truncates the file before its own round,
// so nothing from earlier tests/probes ever leaks into an assertion.
function captureBody(raw) {
  let entry
  try {
    entry = JSON.stringify(JSON.parse(raw))
  } catch {
    entry = JSON.stringify({ raw })
  }
  fs.appendFileSync(CAPTURE_FILE, `${entry}\n`)
}

function sseFrame(payload) {
  return `data: ${JSON.stringify(payload)}\n\n`
}

function streamScriptedChat(req, res) {
  let raw = ''
  req.on('data', chunk => {
    raw += chunk
  })
  req.on('end', () => {
    captureBody(raw)
    let message = ''
    try {
      message = String(JSON.parse(raw).message ?? '')
    } catch {
      message = ''
    }
    const script = SCRIPTS[message] ?? SCRIPTS[Q1]

    res.writeHead(200, {
      'Content-Type': 'text/event-stream',
      'Cache-Control': 'no-cache',
      Connection: 'keep-alive',
    })
    res.socket?.setNoDelay(true)

    const timers = []
    const finish = () => {
      res.write('data: [DONE]\n\n')
      res.end()
    }

    timers.push(setTimeout(() => {
      res.write(sseFrame({ minna_meta: { stage: 'searching', label: '正在查阅周博士资料…' } }))
    }, script.searchingAfterMs))

    timers.push(setTimeout(() => {
      res.write(sseFrame({
        minna_meta: {
          stage: 'citations',
          latency_ms: 380,
          rewritten_query: script.rewritten,
          citations: script.citations,
        },
      }))
      // The reply streams as two OpenAI-style deltas after the citations.
      const half = Math.ceil(script.reply.length / 2)
      res.write(sseFrame({ choices: [{ delta: { content: script.reply.slice(0, half) } }] }))
    }, script.citationsAfterMs))

    timers.push(setTimeout(() => {
      res.write(sseFrame({ choices: [{ delta: { content: script.reply.slice(Math.ceil(script.reply.length / 2)) } }] }))
      finish()
    }, script.citationsAfterMs + 400))

    // NOTE: on Node >= 16 `req` "close" fires as soon as the request body has
    // been consumed — long before the SSE stream is done — so the abort
    // watcher must ride the RESPONSE close (a real client disconnect).
    res.on('close', () => {
      timers.forEach(clearTimeout)
    })
  })
}

function proxyToUpstream(req, res) {
  const upstream = new URL(UPSTREAM)
  const preq = http.request(
    {
      host: upstream.hostname,
      port: upstream.port,
      path: req.url,
      method: req.method,
      headers: { ...req.headers, host: `${upstream.hostname}:${upstream.port}` },
    },
    pres => {
      res.writeHead(pres.statusCode ?? 502, pres.headers)
      pres.pipe(res)
    },
  )
  preq.on('error', () => {
    if (!res.headersSent) res.writeHead(502, { 'Content-Type': 'application/json' })
    res.end(JSON.stringify({ detail: { code: 'E2E_STUB_UPSTREAM_DOWN' } }))
  })
  req.pipe(preq)
}

const server = http.createServer((req, res) => {
  if (req.method === 'POST' && req.url?.startsWith('/api/v1/chat/text')) {
    streamScriptedChat(req, res)
    return
  }
  proxyToUpstream(req, res)
})

server.listen(PORT, '127.0.0.1', () => {
  console.log(`[wave14-sse-proxy] scripted SSE on http://127.0.0.1:${PORT} -> upstream ${UPSTREAM}`)
})

const shutdown = () => {
  server.closeAllConnections?.()
  server.close(() => process.exit(0))
}
process.on('SIGINT', shutdown)
process.on('SIGTERM', shutdown)
