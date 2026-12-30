# 香港 AWS 服务器与 Anam SFU 运维手册

> 本文档仅记录基础设施参数、CLI 入口与日常运维命令，**严禁写入任何密钥、Token 或私钥正文**。

## 1. 服务器与云资源清单

| 项目 | 值 |
| --- | --- |
| 云厂商 / 区域 | AWS `ap-east-1`（香港，`ap-east-1c`） |
| AWS 账号 / IAM | `186969931904` / `cli-user-zh`（本机 `aws` CLI 默认配置） |
| 实例 ID / 规格 | `i-03e1b1cfd7cea8d86` / `c6a.xlarge`（4 vCPU / 8 GiB RAM / 48 GB EBS + 4 GB Swap） |
| 操作系统 | Ubuntu 24.04.5 LTS |
| 弹性公网 IP (EIP) | `95.40.145.70`（`eipalloc-04ea4ca1c892ce800`，内地直连与海外均通；已替换被封锁的临时 IP `54.46.71.21`） |
| 安全组 | `sg-0c10322a348bbc4a7`（`sprouts-hk-web-sg`） |
| 开放端口 (`0.0.0.0/0`) | TCP `22, 80, 443, 7881`；UDP `7882, 50000-50200` |
| 正式域名 | `https://minna-hk.hehaizhao.site/`（DNSPod `A` 记录 `minna-hk -> 95.40.145.70`，`RecordId: 2505161032`） |
| 密钥文件（本机） | `/Users/Apple/Documents/Project/Ask-Dr-Minna-Agent/000-Assets/客户资料/网站账号/sprouts-hk-key.pem`（权限 `0600`） |
| S3 视频存储桶 | `ask-dr-minna-videos-hk-186969931904`（`ap-east-1`，私有桶、Block Public Access、SSE-S3 AES256、CORS 允许 `minna-hk.hehaizhao.site`） |
| EC2 IAM 角色 | `minna-hk-s3-videos-role` / Instance Profile `minna-hk-s3-videos-profile`（最小权限，仅限上述 S3 桶读写与预签名，EC2 无需静态 AWS 密钥） |

### 1.1 S3 视频库前缀结构（`s3://ask-dr-minna-videos-hk-186969931904/`）

- `raw/01 Emotions and resilience/` … `raw/13 Founder and brand/`：13 个已分类主题目录（188 条视频）
- `raw/_Root_Unsorted/`：根目录未归类/长版原始视频（34 条视频）
- `raw/_Posters/<sha1_12>.jpg`：222 张 480px 宽 JPEG 视频封面缩略图
- `raw/_Index/`：原始索引表（`Ask Dr Minna video index.xlsx`、`Draft Markdown/`、`Working files/`）
- `raw/media_probe.json`：`ffprobe` 全量视频元数据（时长、分辨率、编码、封面路径）
- `raw/videos_catalog.json`：统一编目与 8 分类映射清单（由视频编目流水线产出）

## 2. SSH 登录与云 CLI 常用命令

本机若开启 Clash/Mihomo TUN 代理，代理节点通常会拦截出站 TCP 22；SSH 时加 `-B en0` 走直连网卡即可：

```bash
ssh -B en0 -i "/Users/Apple/Documents/Project/Ask-Dr-Minna-Agent/000-Assets/客户资料/网站账号/sprouts-hk-key.pem" \
  -o IdentitiesOnly=yes ubuntu@95.40.145.70
```

AWS CLI（查询实例 / 安全组 / EIP）：

```bash
aws ec2 describe-instances --region ap-east-1 --instance-ids i-03e1b1cfd7cea8d86
aws ec2 describe-security-groups --region ap-east-1 --group-ids sg-0c10322a348bbc4a7
aws ec2 describe-addresses --region ap-east-1
```

DNSPod（腾讯云 `tccli`，管理 `hehaizhao.site` 解析）：

```bash
/Users/Apple/.local/bin/tccli dnspod DescribeRecordList --Domain hehaizhao.site --Subdomain minna-hk
```

## 3. 服务拓扑（`/opt/minna-hk`）

| 组件 | 运行方式 | 监听端口 / 路径 | 说明 |
| --- | --- | --- | --- |
| Caddy (`2.10-alpine`) | Docker Compose (`/opt/minna-hk/compose.yaml`, `host`) | `80` / `443` | 自动 Let's Encrypt HTTPS，静态站 `/srv/minna-hk`；反代 `/livekit/*`、`/api/v1/sessions*`、`/ws/chat/*`、`/business-api/*` |
| LiveKit SFU (`latest`) | Docker Compose (`/opt/minna-hk/compose.yaml`, `host`) | TCP `7880`（回环）, TCP `7881`, UDP `50000-50200` | `rtc.node_ip: 95.40.145.70` |
| PostgreSQL (`pgvector:pg16`) | Docker Compose (`/opt/minna-hk/compose.yaml`) | `127.0.0.1:5432` | 持久化卷 `pgdata`，库名 `minna_prod` |
| `minna-hk-core` | systemd | `127.0.0.1:18110` | `minna-core` 业务 API（FastAPI） |
| `minna-hk-brain` | systemd | `127.0.0.1:18100` | Dr. Minna Brain 编排服务（百炼 `qwen3.6-plus`） |
| `minna-hk-engine` | systemd | `127.0.0.1:18080` | Go `cyberverse-server`（`AVATAR_PROVIDER=anam_sfu`） |
| `minna-hk-voice-agent` | systemd | LiveKit Worker | `cv-engine/voice-agent/agent.py start`（`LIVEKIT_URL=wss://minna-hk.hehaizhao.site/livekit`，Anam `768x1152` + MiniMax `speech-2.8-hd` + 百炼 `qwen3-asr-flash-realtime`） |

> **关键运维注意点**：
> 1. `minna-hk-voice-agent` 的 `LIVEKIT_URL` **必须是公网 WSS 地址**（`wss://minna-hk.hehaizhao.site/livekit`），不能填 `ws://127.0.0.1:7880`，否则 Anam 云端引擎会以 `400: loopback blocked` 拒接。
> 2. 配置文件 `/opt/minna-hk/minna.env` 与 `/opt/minna-hk/livekit.yaml` 仅存于服务器，权限 `0600`，不入库。
> 3. 回退到百度曦灵只需在 `/opt/minna-hk/minna.env` 中将 `AVATAR_PROVIDER` 改为 `baidu_xiling` 并重启 `minna-hk-engine`。

## 4. 常用重启与排查命令

```bash
# 查看容器与 systemd 状态
cd /opt/minna-hk && sudo docker compose ps
sudo systemctl status minna-hk-core minna-hk-brain minna-hk-engine minna-hk-voice-agent --no-pager

# 重启全部后端与语音代理
sudo systemctl restart minna-hk-core minna-hk-brain minna-hk-engine minna-hk-voice-agent

# 查看实时日志
sudo journalctl -u minna-hk-voice-agent -u minna-hk-engine -f
cd /opt/minna-hk && sudo docker compose logs -f livekit caddy

# 快速探活
curl -sf https://minna-hk.hehaizhao.site/api/v1/health && echo
curl -sf https://minna-hk.hehaizhao.site/business-api/health && echo
curl -sf https://minna-hk.hehaizhao.site/livekit/ && echo
```
