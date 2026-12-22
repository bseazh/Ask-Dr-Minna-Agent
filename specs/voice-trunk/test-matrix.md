# 测试矩阵（voice-trunk）

| AC | 验证点 | 测试 | 层 | 状态 |
|---|---|---|---|---|
| AC-VT-01 | 非 standard 拒绝 | `TestMinnaCV10RejectsNonStandard` | unit(Go) | PASS |
| AC-VT-01 | direct 拒绝/缺省 livekit | `TestNormalizeStreamingModeTable` | unit(Go) | PASS |
| AC-VT-02 | 早到信号排队重放（红线） | `TestAgentHubEnqueueOrSendReplaysOnRegister` | unit(Go) | PASS |
| AC-VT-02 | 契约侧红线扫描 | `test_red_line_client_media_ready_is_queued_not_dropped` | contract | PASS |
| AC-VT-03 | PCM 事件分发 | `useChat transcript handling > baidu_xiling_audio events reach the registered handler` | unit(前端) | PASS |
| AC-VT-03 | 引用卡短 slug 拦截（D-F09-3 已修） | `drops short 2-3 segment kebab slugs like iy-ignore` | unit(前端) | PASS |
| AC-VT-03 | 晚到 citations 回填当前回复（D-F09-5 已修） | `attaches late citations to the current assistant bubble` | unit(前端) | PASS |
| AC-VT-03 | agent 零改动兼容面 | `test_agent_meta.py`（21 条） | unit(voice-agent) | PASS |
| AC-VT-04 | 三语音色路由 | `TestTTSVoiceForLanguageTable` | unit(Go) | PASS |
| AC-VT-05 | 百度响应契约（红线） | `TestCreateSessionBaiduCharacterReturnsH5AudioConfig` | unit(Go) | PASS |
| AC-VT-05 | 无凭据 503 | `TestCreateSessionBaiduCharacterRequiresH5Credentials` | unit(Go) | PASS |
| AC-VT-05 | 无 preview 回退缩略图 | `TestCreateSessionBaiduCharacterFallsBackToThumbnailStandby` | unit(Go) | PASS |
| AC-VT-06 | 欢迎词基线 | `test_greeting_baseline.py`（11 条） | unit(voice-agent) | PASS |
| AC-VT-06 | 页面无欢迎词状态 | `e2e/wave10-full-modules.spec.ts:119` | e2e | 未覆盖（stale 断言，Q-1/KI-2） |
| AC-VT-07 | 健康检查壳 | `test_inference_server.py` | unit(推理) | PASS |
| AC-VT-08 | 双 WS 路由+内部令牌门 | `test_agent_ws_route_and_engine_session_guard` | contract | PASS |
