# 验收标准（voice-trunk）

- **AC-VT-01**（VT-2）非 standard 模式 400；`direct` 传输 400；缺省落在 livekit+standard。
- **AC-VT-02**（VT-5, 红线）`client_media_ready` 早到必须入队重放（`EnqueueOrSend` + pending）。
- **AC-VT-03**（VT-4, 红线）PCM 中继事件形状：`request_id/audio/first/last`，16k PCM16 base64；`useChat` 正确分发到注册的处理器。
- **AC-VT-04**（VT-3）粤=`minna_yue_clone01`，中/英=`minna_cn_clone03`。
- **AC-VT-05**（VT-7, 红线）百度会话响应：`baidu_xiling` 配置齐全；无 H5 凭据 503；形象 preview 作为待机视频。
- **AC-VT-06**（VT-6）页面无「欢迎词」状态（欢迎词由 agent 播报）；e2e 旧断言待修（Q-1）。
- **AC-VT-07**（VT-8）推理进程只回健康检查；`/api/v1/health` 的 `inference_connected` 必须看字段。
- **AC-VT-08**（VT-1）浏览器/agent 双 WS 路由存在且 agent 入口有内部令牌门。
