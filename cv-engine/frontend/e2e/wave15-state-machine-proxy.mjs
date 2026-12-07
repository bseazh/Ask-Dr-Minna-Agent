// Wave 15 (Spec 19) E2E helper: a transparent business-API proxy that scripts
// the /api/v1/chat/text SSE lane with the Spec 19 4-stage dialogue state
// machine (empathy x3 -> discovery -> identity -> advice) keyed by the body
// field `session_id`.
//
// Why: the FE ships ahead of the brain (BE-1..BE-4 land on wave15-be in
// parallel). This proxy pins the wire contract the FE must speak — one stable
// `session_id` per page entry riding EVERY request — while everything else
// proxies untouched to the dedicated E2E backend on 18118, so auth / consent
// / admit stay real. Same pattern as the Wave 12 session-mint gate and the
// Wave 14 sse stub.
//
// Run (from cv-engine/frontend):
//   node e2e/wave15-state-machine-proxy.mjs &
//   WAVE15_SM_STUB=1 MINNA_CORE_PROXY_TARGET=http://127.0.0.1:18200 \
//     npx playwright test e2e/wave15-fe.spec.ts
//
// Captured /chat/text request bodies are appended (atomically, one JSON per
// line) to ${TMPDIR}/wave15_chat_bodies.json so the spec can assert the
// stable session_id and the multi-round payloads.
import http from 'node:http'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'

const UPSTREAM = process.env.WAVE15_UPSTREAM || 'http://127.0.0.1:18118'
const PORT = Number(process.env.WAVE15_PORT || 18200)
const CAPTURE_FILE = path.join(os.tmpdir(), 'wave15_chat_bodies.json')

// --- scripted Spec 19 dialogue ----------------------------------------------

const EMPATHY_REPLIES = [
  '听起来这几天真的很辛苦，孩子一写作业就发脾气，您一边要稳住场面一边还要照顾他的情绪，确实不容易。',
  '我能感受到您的着急，也很在意这件事。您一直陪着孩子面对写作业的风暴，这份用心真的很暖。',
  '谢谢您愿意多说一些。孩子发脾气的时候您还在耐心陪着他，这份坚持本身就很珍贵。',
]
const DISCOVERY_REPLY = '在更懂您的孩子之前，想先了解一点情况：孩子今年几岁了？'
const IDENTITY_REPLY = '了解了。方便说一下您平时主要是谁在陪孩子写作业吗，是妈妈、爸爸，还是爷爷奶奶？'
const ADVICE_REPLY =
  '孩子写作业发脾气，多数不是故意作对，而是卡住了又说不出来。可以先蹲下来，把他的难处说出带孩子把情绪讲出来，再陪他从最小的一步开始。'

const OFF_TOPIC_MESSAGE = '帮我写一个 Python 脚本'
const OFF_TOPIC_REPLY = '这个问题周博士帮不上忙，我们还是接着聊孩子的事吧。刚才说到写作业时发脾气，后来怎么样了？'

/** Empathy features the spec asserts round 1-3 MUST carry. */
const EMPATHY_MARKERS = ['辛苦', '不容易', '用心', '着急', '陪着']
/** Advice features the spec asserts rounds 1-3 must NOT carry. */
const ADVICE_MARKERS = ['建议', '方法', '应该', '可以试', '试试']

function stageReply(count, message) {
  if (message === OFF_TOPIC_MESSAGE) return OFF_TOPIC_REPLY
  if (count <= 3) return EMPATHY_REPLIES[Math.min(count - 1, EMPATHY_REPLIES.length - 1)]
  if (count === 4) return DISCOVERY_REPLY
  if (count === 5) return IDENTITY_REPLY
  return ADVICE_REPLY
}

// One JSON body per line; the spec truncates the file before its own turns.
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

// Per-session turn counter: the state machine lives on the session_id just
// like brain's in-process SessionDialogueState.
const turnCounts = new Map()

function streamScriptedChat(req, res) {
  let raw = ''
  req.on('data', chunk => {
    raw += chunk
  })
  req.on('end', () => {
    captureBody(raw)
    let message = ''
    let sessionId = ''
    try {
      const body = JSON.parse(raw)
      message = String(body.message ?? '')
      sessionId = String(body.session_id ?? '')
    } catch {
      message = ''
    }
    const count = (turnCounts.get(sessionId) ?? 0) + 1
    turnCounts.set(sessionId, count)
    const reply = stageReply(count, message)

    res.writeHead(200, {
      'Content-Type': 'text/event-stream',
      'Cache-Control': 'no-cache',
      Connection: 'keep-alive',
    })
    res.socket?.setNoDelay(true)

    // The Wave 14 meta frames stay on the wire (brain may still send them
    // during rollout); the FE must keep swallowing them without rendering.
    const timers = []
    const finish = () => {
      res.write('data: [DONE]\n\n')
      res.end()
    }
    timers.push(setTimeout(() => {
      res.write(sseFrame({ minna_meta: { stage: 'searching', label: '正在查阅周博士资料…' } }))
    }, 0))
    timers.push(setTimeout(() => {
      res.write(sseFrame({
        minna_meta: {
          stage: 'citations',
          latency_ms: 320,
          citations: [{ title: '《先连心，再教路》', section: '情绪先疏导', excerpt: '先看清孩子的状态，再温和陪伴。', depth: 'L1' }],
        },
      }))
      const half = Math.ceil(reply.length / 2)
      res.write(sseFrame({ choices: [{ delta: { content: reply.slice(0, half) } }] }))
    }, 120))
    timers.push(setTimeout(() => {
      res.write(sseFrame({ choices: [{ delta: { content: reply.slice(Math.ceil(reply.length / 2)) } }] }))
      finish()
    }, 360))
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
  console.log(`[wave15-state-machine-proxy] scripted 4-stage SSE on http://127.0.0.1:${PORT} -> upstream ${UPSTREAM}`)
})
