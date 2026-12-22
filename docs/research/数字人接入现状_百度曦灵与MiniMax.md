# 数字人接入现状：百度曦灵 + MiniMax

2026-11-27。回答一个问题：**数字人这条链路现在是怎么跑通的，代码和凭据在哪。** 选型过程（18 家厂商怎么比、为什么选百度）见 `../000-Assets/research/vendor-docs/`，这里只讲现状。

---

## 一、用的是什么

| 项 | 选型 | 说明 |
| --- | --- | --- |
| 数字人产品 | 百度曦灵「**云渲染交互组件-2D 数字人**」，H5 版接入 | 官方文档就是 https://cloud.baidu.com/doc/AI_DH/s/ylywx77oh ，本地存档在 `百度曦灵官方文档/接入文档_云渲染交互H5版.md` |
| 形象 | Minna，官方公共形象（形象 ID 4016640） | 免费；1080×1920 竖版 |
| 声音 | MiniMax speech-2.8-hd，周博士的克隆音色 `minna_cn_clone02` | 支持普通话、粤语、英语；语速定版 1.0 |
| 语音识别 | 百炼 qwen ASR | 静音 2500ms 判定说完 |
| 回答 | brain 调百炼 qwen-flash | 安全检查、知识库检索都在 brain 里 |

一句话：**听、想、说都是我们自己的，百度只负责「把声音变成会动的脸」。** 换数字人厂商不影响语音和问答。

---

## 二、一次通话是怎么走的

```
家长在网页上说话
  浏览器采集麦克风，经 WebRTC 送到引擎
  百炼 ASR 识别成文字
  brain：安全检查、检索知识库、生成回答、输出检查
  MiniMax 把回答合成 16kHz PCM
  引擎把音频切块，经 WebSocket 下发到浏览器
  浏览器里的 BaiduXilingPlayer 把音频转交给百度 iframe
  百度在云端驱动口型，画面通过 RTC 回到浏览器
```

最后三步是百度特有的：音频不经过我们的服务器推给百度，而是**由浏览器中转**给 iframe。

---

## 三、代码在哪

| 环节 | 文件 | 做什么 |
| --- | --- | --- |
| 会话配置 | `cv-engine/server/internal/api/baidu_xiling.go` | 读环境变量 `BAIDU_XILING_APP_ID`、`BAIDU_XILING_APP_KEY`，用 HMAC 签一个有效期 1 小时的令牌，拼出 iframe 地址（`https://open.xiling.baidu.com/cloud/realtime?token=…&figureId=…`）。另有按形象 ID 查公共形象库的接口 |
| 音频下发 | `cv-engine/server/internal/orchestrator/orchestrator.go` | `runBaiduXilingSpeechAudio` 把 TTS 音频按不超过 48000 字节切块，广播 `baidu_xiling_audio` 事件 |
| 播放器 | `cv-engine/frontend/src/components/BaiduXilingPlayer.vue` | 加载 iframe；等 RTC 连上且信令通道就绪后才推音频；用 `postMessage` 发 `AUDIO_STREAM_RENDER`；打断发 `TEXT_RENDER` 带 `<interrupt>` |
| 通话页 | `cv-engine/frontend/src/pages/SessionPage.vue` | 45 秒内数字人没就绪，自动降级成纯语音，把缓存的音频直接播出来，通话不中断 |
| 独立测试页 | `cv-engine/frontend/src/embed/baidu/BaiduTestPage.vue` | `/minna/baidu`，含语言、情感、语速选择 |
| 角色配置 | 角色的 `avatar_backend` 为 `baidu_xiling`，`baidu_xiling.figure_id` 指定形象 | 在角色编辑页选 |
| 连通性冒烟 | `cv-engine/server/cmd/baidu_xiling_smoke` | `go run ./cmd/baidu_xiling_smoke -seconds 4` |

还有一条**备用路线**：`baidu_xiling_live.go` 实现的是「直播组件」的服务端直推协议（由服务器开房、直接把 PCM 推给百度，浏览器自己拉流播放）。代码和冒烟都通过了，但生产没接，因为它需要另买「直播组件」。按之前的评估，并发路数到十路左右再切过去才划算。

---

## 四、凭据在哪

| 服务 | 本地 | 服务器 |
| --- | --- | --- |
| 百度曦灵 | `cv-engine/config/env`（不入库） | 私有目录下的 `baidu.env` |
| MiniMax | `private-workspace/minimax.env` | 私有目录下的 `minimax.env` |
| 百炼 | `private-workspace/bailian.env` | 私有目录下的 `bailian.env` |

凭据只在服务端。iframe 地址里带签名令牌，前端拿不到 appKey。

---

## 五、费用

| 项 | 价格 | 备注 |
| --- | --- | --- |
| 云渲染交互-2D 并发 | 7 天 800 元；1 个月 2,400 元；1 年 24,000 元（每路） | 官方价格文档，2026-11-15 存档 |
| 交互时长包 | 30 分钟 39 元；600 分钟 299 元；6,000 分钟 1,800 元 | 不限并发；2026-11-18 的购买页价格，以购买页为准 |
| 形象 | 官方公共形象免费 | 定制形象另计 |
| MiniMax | 按字符计费 | 克隆音色 7 天不用会被回收，日常调用即保活 |

**试用组件已在 2026-11-22 到期。** 2026-11-25 实测会话仍能创建，但试用到期后的实际可用状态需要确认，正式使用前要购买。

月通话时长在约 4,800 分钟以下选时长包更划算，以上选包月。

---

## 六、踩过的坑

- 角色被「部分更新」时，后端和形象配置曾被清空，导致数字人连不上。已修复，并有单元测试。直接调接口改角色时要带上完整的数字人字段。
- 百度 H5 冷启动可能超过 15 秒，就绪超时已放宽到 45 秒。
- 百度的完成回执不回显上行请求 ID，不能按 ID 去匹配。
- 改角色配置、改运行时配置后，腾讯云上要重启引擎才生效；服务器上的运行时配置是 `deploy/tencent-voice.yaml`，不是 `minna-voice.yaml`。

---

## 七、已退场的厂商

讯飞、Vidu、DUIX、阿里、火山 FlowAct 的代码已于 2026-11-20 删除，需要时用 git 标签 `pre-cleanup-20261120` 找回。它们的文档存档在 `../000-Assets/research/vendor-docs/`。没有新的明确要求，不要把它们接回来。

Anam 那条试验线（`anma-direct`、`anam-mvp`、`anam-livekit`、`Anma` 四个工作区）是短期的技术试验，媒体节点在境外，不满足试点要求数据留在境内的约束，不属于交付方案。
