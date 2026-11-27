# Minna pilot voice worker

LiveKit worker：数字人语音链路的"声音输入输出设备"。流程决策全部在 pilot
后端（FastAPI），worker 只负责：

1. 把房间里的麦克风音频流给 DashScope `qwen3-asr-flash-realtime`（server VAD），
   把转写结果以 data message 发给页面（`asr_interim` / `asr_final`）。
2. 收到页面送来的审核文本 `{type:'say', text, language}` 后：
   按句切分 → MiniMax bidi TTS（**逐块流出**，不等整段合成）→ Anam 引擎驱动
   口型，音频+视频发布回房间；说完回 `{type:'say_done', text}`。
3. 语言 → 音色映射：
   - 国语 / 英语 → `MINIMAX_VOICE_ZH_EN`（默认 `minna_cn_clone02`）
   - 粤语 → `MINIMAX_VOICE_YUE`（默认同 clone02 + `language_boost: "Chinese,Yue"`；
     粤语独立音色克隆好后改这个环境变量即可）

## 运行

```bash
cd worker
python3.12 -m venv .venv
.venv/bin/pip install -r requirements.txt
export LIVEKIT_URL=wss://... LIVEKIT_API_KEY=... LIVEKIT_API_SECRET=...
export ANAM_API_KEY=... ANAM_AVATAR_ID=... ANAM_AVATAR_MODEL=cara-4
export DASHSCOPE_API_KEY=... MINIMAX_API_KEY=...
export MINIMAX_VOICE_ZH_EN=minna_cn_clone02   # 国语|英语音色
export MINIMAX_VOICE_YUE=minna_cn_clone02     # 粤语音色（克隆好后替换）
.venv/bin/python agent_pilot.py dev
```

可选：`MINIMAX_TTS_MODEL`（默认 speech-2.8-hd）、`VOICE_SILENCE_MS`
（ASR 尾点静音，默认 1000）。

## 时延设计（对照交接 brief 七条病根）

- ASR：bidi WS 流式 + server VAD 1000ms 尾点
- 说话：句子级流式（EchoLLM 按句吐块），TTS 逐块推流，首块即播
- 说话期间丢弃 ASR 转写（单轮说话制），打断用 `{type:'interrupt'}`
