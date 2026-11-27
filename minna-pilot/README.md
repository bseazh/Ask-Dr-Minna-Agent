# Minna Hybrid Parenting Video Pilot（复刻自 dr-chau）

复刻 dr-chau-source 的"数字人混合试点"产品与架构，语音出口换成 **MiniMax
克隆音色**，数字人口型沿用 **Anam**（经 LiveKit worker 驱动）。

## 与 dr-chau 原版的差异（全部改动点）

| 项 | dr-chau 原版 | 本复刻 |
| --- | --- | --- |
| 语音通道 | Anam 浏览器 SDK（STT+TTS+口型一家） | LiveKit 房间 + `worker/agent_pilot.py`：qwen3-asr-flash-realtime（百炼）→ pilot 后端 → MiniMax bidi TTS → Anam 口型 |
| 音色 | Anam 内置 | MiniMax 克隆：国语\|英语 → `MINIMAX_VOICE_ZH_EN`（默认 `minna_cn_clone02`）；粤语 → `MINIMAX_VOICE_YUE`（默认 clone02 + `language_boost: "Chinese,Yue"`，独立粤语音色克隆好后改一个环境变量即切换） |
| 语言选项 | 仅英语 | 落地页选择 国语 / English / 粤语；会话语言驱动提示词、固定话术、检索过滤与音色 |
| LLM | DeepSeek（OpenAI 兼容） | DashScope qwen3.6-plus（OpenAI 兼容；`enable_thinking: false` 自动按 provider 适配） |
| 大脑/流程 | FastAPI 拥有全部决策 | **保持不变**：安全门 → 共情澄清 → 混合检索 → 单视频 fail-closed 推荐 → 固定交接词 → 播放 → 文字追问 |
| 时延 | Anam 内部优化 | 修掉全量等待：worker 按句流式送 TTS、MiniMax 音频逐块推流（不等整段合成）、VAD 尾点 1000ms（原 1500ms） |
| 品牌 | Dr. Chau | Dr. Minna |

产品状态机不变：`landing → voice_conversation（≤5分钟）→ finding_video →
avatar_handoff → video_playback → post_video_text / 新一轮`。无匹配不硬推，
固定话术入"待审问题"队列。

## 目录

```text
backend/    FastAPI：安全、共情、检索、推荐、会话与 LiveKit token 签发
frontend/   React 公众页（语言选择器 + LiveKit 语音舞台）+ 内容工作室
worker/     LiveKit 语音 worker（ASR → 页面流程 → MiniMax TTS → Anam 口型）
scripts/    视频导入 / 下载 / 冒烟脚本（与原版一致）
```

## 快速启动（本机开发）

1. 后端 + 前端（纯文字流程无需任何外部 key）：

```bash
cp .env.example .env
cd backend
python3.12 -m venv .venv && .venv/bin/pip install -e '.[dev]'
.venv/bin/uvicorn app.main:app --reload --port 8000

cd ../frontend
npm install && npm run dev   # Vite 代理 /api 到 8000
```

打开 `http://localhost:5173`。无 LIVEKIT 配置时自动落到 mock 模式（文字 +
浏览器 TTS），整条状态机可用。

2. 语音链路（需要 LiveKit / Anam / DashScope / MiniMax key）：

```bash
cd worker
python3.12 -m venv .venv && .venv/bin/pip install -r requirements.txt
export LIVEKIT_URL=... LIVEKIT_API_KEY=... LIVEKIT_API_SECRET=...
export ANAM_API_KEY=... ANAM_AVATAR_ID=... ANAM_AVATAR_MODEL=cara-4
export DASHSCOPE_API_KEY=... MINIMAX_API_KEY=...
export MINIMAX_VOICE_ZH_EN=minna_cn_clone02 MINIMAX_VOICE_YUE=minna_cn_clone02
.venv/bin/python agent_pilot.py dev
```

后端 `.env` 配好同一套 `LIVEKIT_*` 后，前端会拿到房间 token，直接进入
live 语音。

## 数据流（语音轮）

```text
页面（语言选择 → POST /api/sessions {language} → 房间 token）
  └─ LiveKit 房间 pilot-<sessionId>
worker：麦克风 → qwen ASR（server VAD 1000ms）
  └─ asr_final → 页面
页面：POST /api/rounds/respond → 共情回复（审核文本）
  └─ {type:'say'} → worker：分句 → MiniMax 逐块流式 → Anam 口型
  └─ say_done → 页面推进状态
readyForRecommendation → POST /api/rounds/recommend → 交接词 → 播视频
```

## 音色与语言

- 选择器：`国语 / English / 粤语`（会话级，创建会话时生效）。
- `zh|en` 共用一个音色；`yue` 独立音色，未克隆完成前用同一音色 +
  `language_boost: "Chinese,Yue"` 保证粤语发音。
- 检索按会话语言过滤视频目录；该语言目录为空时回退全量，分数不达阈值
  照走 no-match 固定话术并入待审队列（fail-closed 不变）。

## 内容导入（与原版一致）

见 `scripts/import_video_sheet.py`（21 条英文目录已在
`backend/app/data/dr_minna_videos_english.csv`）。中文/粤语视频通过后台
`/admin` 录入或扩展 CSV 导入，`language` 字段填 `zh` / `yue`。

## 安全与隐私

同原版：高风险输入固定话术、只推荐服务器返回的活跃视频、默认不存对话
文本、原始音频不落盘。安全正则已补国语/粤语模式（自杀/虐待/药物/就医等）。

## 已知边界（v1）

- 嵌入模型仍为 `BAAI/bge-small-en-v1.5`；中文视频目录规模化后需换
  `bge-small-zh-v1.5` 并评估分词（当前中文按单字分词）。
- 粤语 ASR 依赖 qwen ASR 自动语种；如需强制可在 worker session.update
  里指定。
- worker 与 Anam 之间为跨境段；LiveKit SFU 在腾讯云国内，家长侧到
  LiveKit 为国内段。
