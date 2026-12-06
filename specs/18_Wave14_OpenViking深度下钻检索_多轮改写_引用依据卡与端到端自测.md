# Spec 18 (Wave 14)：OpenViking L0→L1→L2 深度下钻检索、多轮上下文改写、引用依据卡与端到端自测闭环

> **状态**：已与产品负责人通过 `/grill-me` 全部 4 项决策对齐（2026-12-07）
> **调度模式**：`haizhao` 4-Agent Swarm（`0:main` 纯统筹，并行派发 `1:worker-be` / `2:worker-fe` / `3:ops`）
> **部署目标**：腾讯云生产 `134.175.154.244`（`https://call-minna.hehaizhao.site`）

---

## 一、核心目标与四大硬决策（已锁定）

1. **OpenViking L0→L1→L2 并发深度下钻（告别 300 字摘要截断）**：
   - 先调自建 OpenViking `:1933` `POST /api/v1/search/search`（`limit=10`）召回候选，并保持周博士目录 `dr-minna-library-xian-lian-xin-zai-jiao-lu` 优先置顶（占前 2 槽，其余 17 本育儿书补第 3 槽）。
   - 对入选 Top-3 命中**并发**（`asyncio.gather`）下钻调用：
     - 优先 `GET /api/v1/content/read?uri=...`（L2 完整正文，腾讯云实测仅 11ms）；若为目录或读取失败则自动回退 `GET /api/v1/content/overview?uri=...`（L1 概览，实测 5–43ms），再回退 `abstract`（L0）。
   - 清洗正文里的 HTML 注释（如 `<!-- Page 14 -->`）、页码噪声与重复标题，每条保留最多 **800 字符**（语音通道 500 字符）的实质育儿方法、场景示例与亲子话术喂给 LLM。
   - **严格时延保护**：语音通道（`X-Minna-Channel: voice` 或 engine 请求）总检索预算 **≤ 800ms**，文字通道（`X-Minna-Channel: text`）总检索预算 **≤ 1200ms**；超时立即用已拿到的 L0/L1 结果进入 LLM，绝不拖慢语音首音（≤ 2.0s）。
2. **多轮上下文检索改写（解决短句追问搜不到）**：
   - `/api/v1/chat/text` 请求体新增可选 `history: list[{role, content}]`（最近 4 轮），透传给 `brain` 的 `messages` 数组；LiveKit 语音链路本身已带多轮 `messages`。
   - 当本轮用户消息较短（如 ≤ 18 字，或包含「怎么办/然后呢/还是不听/那如果/为什么/點算/what if」等指代/追问词）且存在前文时，自动结合前 1–2 轮用户问题核心语义拼装检索查询（零额外 LLM 延迟，纯轻量上下文融合），确保追问同样精准命中 OpenViking！
3. **「嘴上不念引用，背后真引用 + 界面有清晰标识」**：
   - **正文与语音播报红线不变**：回答正文和 MiniMax 语音朗读依然严格保持去 AI 味、自然口语、**0 处 `viking://`、0 处 `(出处: ...)`、0 处书名目录或 Markdown**。
   - **结构化 `citations` 元数据通道（向后兼容）**：
     - `brain` 在 SSE 流中输出两条轻量元数据帧（OpenAI 兼容，不影响既有 `choices[0].delta.content` 消费）：
       1. 开始检索时：`data: {"minna_meta": {"stage": "searching", "label": "正在查阅周博士资料…"}}\n\n`
       2. 检索完成后、LLM 正文输出前：`data: {"minna_meta": {"stage": "citations", "latency_ms": 380, "rewritten_query": false, "citations": [...]}}\n\n`
     - 每条 `citation` 结构（**严禁包含原始 `viking://` URI、`.md` 文件名或英文 slug**）：
       ```json
       {
         "title": "《先连心，再教路》",
         "section": "情绪像水：先疏导，再引流",
         "excerpt": "情绪像水一样需要疏导而不是堵住，先看清孩子处在红灯还是黄灯状态，再用温和陪伴帮他降回思考区。",
         "depth": "L2",
         "is_dr_minna": true
       }
       ```
     - **完整 18 本育儿书中文友好书名映射**（覆盖 OpenViking `:1933` `parenting-books/` 下全部目录，包括 `dr-minna-library-xian-lian-xin-zai-jiao-lu` → `《先连心，再教路》`）。
   - **前端双端展示（文字 `/parent/chat` + 语音 `/parent/voice`）**：
     - 检索阶段在即将生成的周博士回复位显示轻盈柔和的「正在查阅周博士资料…」状态动效（零 Emoji，精致内联 SVG）。
     - 回复气泡下方展示克制的奶油绿可折叠胶囊：**`周博士理念 · 参考 N 处`**（无周博士命中时显示 `育儿资料库 · 参考 N 处`），默认收起不打扰阅读；点击展开精致参考依据卡片，显示中文书名、章节主题、精炼要点摘录与 `深度原文 / 概览` 小标签（无技术黑话如 `L2` 或 `viking://`）。
4. **不做跨会话长期记忆**：本波不引入跨会话用户记忆，专注把 OpenViking 知识库深度下钻、多轮改写、引用依据卡与端到端自测做到极致。

---

## 二、后端任务清单（`1:worker-be`）

### BE-1：OpenViking L0→L1→L2 并发下钻 + 多轮改写 + 结构化 Citations（`minna-core/minna/brain/`）
- 新建 [minna-core/minna/brain/knowledge.py](file:///Users/Apple/Documents/Project/Ask-Dr-Minna-Agent/github-repo/minna-core/minna/brain/knowledge.py)（或在 `app.py` 拆出独立清晰模块，便于单测）：
  1. **18 本书完整中文标题映射表** `BOOK_TITLE_MAP`（动态覆盖 `viking://resources/parenting-books/<slug>/...` 下全部 18 本书）+ 章节标题提取器（从文件名或 L2 正文首行 `# ...` 提取可读中文/英文标题，去除 `Dr-Minna-Library_`、`v0.2_2`、哈希后缀、`.md`、下划线等噪声）。
  2. **多轮上下文检索改写** `build_retrieval_query(messages: list[dict]) -> tuple[str, bool]`：
     - 取最新一条 user 消息；若长度 ≤ 18 字或命中指代追问模式，自动向前提取最近 1–2 条 user 消息核心片段拼接（总长 ≤ 200 字），返回 `(query, rewritten=True)`。
  3. **并发 L0→L1→L2 下钻** `retrieve_context_deep(query: str, channel: str = 'text', rewritten: bool = False) -> RetrievalResult`：
     - 先调 `/api/v1/search/search`（`limit=10`, raw UTF-8 `ensure_ascii=False`），周博士目录置顶前 2 槽，若首查未命中周博士再触发一次 boost 检索；
     - 在剩余预算内（`voice` 总上限 `0.8s`，`text` 总上限 `1.2s`），用 `asyncio.gather` + `asyncio.wait_for` 对入选 Top-3 并发拉取 `GET /api/v1/content/read?uri=...`（L2）→ 失败/目录则 `GET /api/v1/content/overview?uri=...`（L1）→ 否则保留 L0 `abstract`；
     - 清洗正文噪声，返回 `RetrievalResult(context_text, citations, latency_ms, dr_minna_hit, depths_used, rewritten_query)`；
     - `ov_knowledge_latency.log` 仅记录统计指标（`latency_ms`, `dr_minna_hit`, `depths`, `rewritten`, `citation_count`，严格零原文）。
- 更新 [minna-core/minna/brain/app.py](file:///Users/Apple/Documents/Project/Ask-Dr-Minna-Agent/github-repo/minna-core/minna/brain/app.py)：
  - 接收 `X-Minna-Channel`（`text` | `voice`，默认 `voice` 以保低延迟）；
  - 在 SSE 响应中先发射 `minna_meta (stage="searching")`，检索完成后发射 `minna_meta (stage="citations", citations=[...])`，再流式输出 LLM 正文（正文严格走既有去 AI 味、零引用清洗门禁）；
  - 非流式 JSON 响应中同步附带 `minna_meta` 字段。

### BE-2：`/api/v1/chat/text` 透传多轮 `history` 与 `X-Minna-Channel: text`
- 更新 [minna-core/minna/api/app.py](file:///Users/Apple/Documents/Project/Ask-Dr-Minna-Agent/github-repo/minna-core/minna/api/app.py)（及请求 schema）：
  - `TextChatRequest` 增加可选 `history: list[dict[str, str]] | None = None`（仅保留最近 4 条 `user`/`assistant`，单条截断 500 字，严禁记录日志原文）；
  - 转发给 `brain /v1/chat/completions` 时携带 `X-Minna-Channel: text` 与组装好的 `messages = [*history, {"role": "user", "content": req.message[:2000]}]`；
  - 透传 `brain` 的 `minna_meta` SSE 帧给前端。

### BE-3：语音实时链路透传 `minna_meta` 到 `/ws/chat/{sessionId}`
- 检查 [cv-engine/inference/plugins/llm/openai_plugin.py](file:///Users/Apple/Documents/Project/Ask-Dr-Minna-Agent/github-repo/cv-engine/inference/plugins/llm/openai_plugin.py) 与 [cv-engine/server/internal/orchestrator/orchestrator.go](file:///Users/Apple/Documents/Project/Ask-Dr-Minna-Agent/github-repo/cv-engine/server/internal/orchestrator/orchestrator.go)：
  - 确保 `openai_plugin.py` 解析 `brain` SSE 时遇到 `minna_meta` 帧**不会报错或当作正文朗读**，而是通过安全元数据事件（或 gRPC/WS 扩展事件 `kb_status` / `citations`）透传给前端 `/ws/chat/{sessionId}`（如 `{"type": "kb_status", "stage": "searching", "label": "正在查阅周博士资料…"}` 与 `{"type": "citations", "citations": [...]}`）；
  - 若 `openai_plugin.py` 侧 gRPC 协议改动过大，也允许在 `orchestrator` 调用 `brain` 或通过现有 `wsHub.BroadcastJSON` 推送 `kb_status` / `citations` 事件，要求：**语音播报正文绝不混入元数据，前端语音字幕气泡稳定收到真实 `citations`**。

### BE-4：端到端全自动自测脚本（`cv-engine/scripts/e2e_openviking_chat_verify.py`）
新建并跑通 `cv-engine/scripts/e2e_openviking_chat_verify.py`，支持 `--target prod` 与 `--target loopback`，执行以下硬门禁：
1. **L0→L1→L2 深度下钻实证**：针对周博士「先连心，再教路」典型问题（情绪爆发、写作业拖拉、睡前磨蹭）校验 `citations` 非空、至少 1 条 `depth == "L2"`、`is_dr_minna == True`、中文标题可读且 **0 处 `viking://` / `.md` / 原始 slug 泄露**。
2. **多轮上下文改写实证**：连续 2 轮测试（第 1 轮「孩子写作业发脾气怎么办」→ 第 2 轮仅发短句「那他还是不听怎么办」带 `history`），校验第 2 轮 `rewritten_query == True` 且依然命中 OpenViking 返回有效 `citations`。
3. **三语零泄露 & 去 AI 味回归**：普通话 / 粤语 / 英语各跑 2 轮，校验正文 0 处 `viking://` / `(出处: ...)` / AI 套话 / Markdown，同时 `citations` 结构完整。
4. **时延红线**：`voice` 通道检索耗时 `<= 800ms`（P95 `<= 1000ms`），`text` 通道检索耗时 `<= 1200ms`。
5. **单测**：补齐 `minna-core` `pytest` 单测（L0/L1/L2 下钻回退、多轮改写、18 本书中文映射、SSE `minna_meta` 解析、零泄露清洗）与 Go 单测。

---

## 三、前端任务清单（`2:worker-fe`）

### FE-1：SSE / WS 元数据通道与公共引用依据组件
- 更新 [cv-engine/frontend/src/services/parentAuth.ts](file:///Users/Apple/Documents/Project/Ask-Dr-Minna-Agent/github-repo/cv-engine/frontend/src/services/parentAuth.ts)（`streamChatText`）与 [cv-engine/frontend/src/services/sessions.ts](file:///Users/Apple/Documents/Project/Ask-Dr-Minna-Agent/github-repo/cv-engine/frontend/src/services/sessions.ts)：
  - `streamChatText` 支持可选 `history` 参数与可选回调 `{ onMeta?: (meta: ChatKnowledgeMeta) => void }`；
  - `parseSseLine` 识别 `chunk.minna_meta`（`stage === 'searching' | 'citations'`），走 `onMeta` 回调而不拼入正文。
- 新建公共组件 [cv-engine/frontend/src/components/parent/CitationPill.vue](file:///Users/Apple/Documents/Project/Ask-Dr-Minna-Agent/github-repo/cv-engine/frontend/src/components/parent/CitationPill.vue)：
  - **风格**：贴合全站奶油绿温暖极简视觉，**零 Emoji**（用精致线性书本/展开内联 SVG）；
  - **默认折叠态**：克制小胶囊，含周博士命中时显示 `周博士理念 · 参考 N 处`（其余显示 `育儿资料库 · 参考 N 处`），带平滑旋转箭头；
  - **点击展开态**：柔和浅奶绿卡片列出每条依据的中文书名、章节主题、精炼摘要与「深度原文 / 概览」小徽标（严格防御性过滤，绝不渲染任何 `viking://`）。
  - 同步提供轻量检索中提示状态条（`正在查阅周博士资料…` + 柔和脉冲呼吸点）。

### FE-2：接入文字对话 (`/parent/chat`) 与语音对话 (`/parent/voice`)
- 更新 [cv-engine/frontend/src/pages/parent/TextChatPage.vue](file:///Users/Apple/Documents/Project/Ask-Dr-Minna-Agent/github-repo/cv-engine/frontend/src/pages/parent/TextChatPage.vue)：
  - 每次发送携带最近 4 轮 `history`；
  - 检索阶段展示「正在查阅周博士资料…」，收到首字后平滑过渡为流式气泡；
  - 回复气泡下方渲染 `<CitationPill :citations="turn.citations" />`（有依据才渲染，默认折叠，可点击展开）。
- 更新 [cv-engine/frontend/src/composables/useLiveKitVoice.ts](file:///Users/Apple/Documents/Project/Ask-Dr-Minna-Agent/github-repo/cv-engine/frontend/src/composables/useLiveKitVoice.ts) 与 [cv-engine/frontend/src/pages/parent/VoiceSessionPage.vue](file:///Users/Apple/Documents/Project/Ask-Dr-Minna-Agent/github-repo/cv-engine/frontend/src/pages/parent/VoiceSessionPage.vue)：
  - 消费 `/ws/chat/{sessionId}` 的 `kb_status` 与 `citations` 事件（及文字输入降级路径的 `onMeta`）；
  - 在右侧实时字幕区，周博士思考时显示「正在查阅周博士资料…」，回复字幕气泡下方渲染 `<CitationPill :citations="turn.citations" />`。

### FE-3：前端验证与 Playwright E2E
- `npm run type-check` & `npm run build` 0 错误；
- 新增/更新 Playwright E2E（覆盖 `/parent/chat` 与 `/parent/voice`）：
  - 校验发送问题后出现检索状态 → 气泡下方出现 `周博士理念 · 参考 N 处` 胶囊 → 点击展开看到中文书名与摘要 → 全页 0 处 `viking://`、0 处 Emoji；
  - 校验第 2 轮短句追问请求体携带 `history` 数组。

---

## 四、运维部署与全链路自测清单（`3:ops`）

1. 在 `haizhao` 构建前端静态产物；若有 Go 改动则在腾讯云安全限核 `go build -p 1` 编译 `cyberverse-server`（严禁在 4C4G 腾讯云跑 `npm run build`）。
2. 部署至腾讯云 `134.175.154.244`，按序重启 `minna-tencent@brain`、`minna-tencent@inference`、`minna-tencent@engine`、`minna-api`。
3. 在真实公网 `https://call-minna.hehaizhao.site` 跑完并留存实证输出：
   - `cv-engine/scripts/e2e_openviking_chat_verify.py --target prod`（全部硬门禁 PASS）；
   - `cv-engine/scripts/e2e_livekit_voice_verify.py`（Wave 12 回归 PASS）；
   - `scripts/e2e_prod_verify.py` & `scripts/health_watchdog.sh`（12/12 PASS）；
   - Playwright 面向生产真流校验 `/parent/chat` 与 `/parent/voice` 引用依据卡点击展开 PASS。
