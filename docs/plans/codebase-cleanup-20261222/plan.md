# Plan：全库清理 Phase 2 分批执行（codebase-cleanup-20261222）

- 状态：draft（随 spec 签核后生效）
- Spec：[intent/codebase-cleanup-20261222/spec.md](../../../intent/codebase-cleanup-20261222/spec.md)
- 执行者：另一个会话（便宜模型）。**规则：严格按本文件顺序执行；每一步的验证命令输出必须与「预期」一致，不一致就停下来报告，不要自行发挥。**
- 附件（已在本机全量验证过的目标状态，直接复制使用）：
  - `attachments/engine/` — Go 引擎 34 个改动文件（保持目录结构）+ `DELETED-FILES.txt`（70 个要删的引擎文件）
  - `attachments/frontend/` — 前端 7 个目标文件 + `DELETED-FILES.txt`（只删 package-lock.json）
  - `attachments/config/tencent-voice.yaml` — deploy 配置目标版

## 0. 基线锚点

- 分支：从 `main`（`8b92179`）切出 `chore/codebase-cleanup-20261222`，本批所有提交在该分支上。
- 工作区必须干净才开始：`git status --short` 输出为空。
- 每批一个 commit，commit message 前缀 `cleanup(wave2)`。
- 回滚锚点：开工前先打轻量标签 `git tag pre-cleanup-20261222`（只打本地，不 push）。

## 1. 改动文件总账（existing/new-by-this-task）

| 类别 | existing（改） | new-by-this-task（本文档目录，已就位） |
|---|---|---|
| Go 引擎 | 34 个文件（见 `attachments/engine/`）+ 删 70 个文件 + `stubs/` 目录 | — |
| Python | `inference/server.py`、`scripts/minna_run.py`、`pyproject.toml`、`Makefile`、`infra/config/{cyberverse,minna-voice}.yaml`、`infra/config/env`、删 230 个跟踪文件 | — |
| 前端 | 7 个文件（见 `attachments/frontend/`）+ 删 `package-lock.json` | — |
| deploy | `deploy/tencent-voice.yaml`（用 `attachments/config/tencent-voice.yaml` 覆盖） | — |
| minna-core | `tests/scripts/test_phase3_cleanup_baseline.py`（仅此一个业务文件） | — |
| 文档 | 见第 6 批清单 | `archive/` 移入若干（git mv，不新增内容） |

**上游预期：无。** 本批不依赖任何未合并的上游改动；若基线不是 `8b92179` 且 `cv-engine/server/internal/api/router.go` 与下文锚点不符，停止并报告。

## 2. 批次顺序与操作

### B0 · 开工闸（5 分钟）

```bash
cd /path/to/github-repo
git status --short                       # 预期：空
git rev-parse --short HEAD               # 预期：8b92179
git checkout -b chore/codebase-cleanup-20261222
git tag pre-cleanup-20261222
```

### B1 · Go 引擎（最大批，全部机械操作）

下线清单：omni 实时管道、Direct WebRTC（direct/mediapeer）、录制（recording）、任务队列（agenttask）、RAG（rag 包 + knowledge/conversations/tasks 路由）、设置/启动配置 API（settings.go、settings/config 路由）、idle-video 生成、test-voice、baidu_xiling_live.go、两个 smoke/main 工具、stubs/。红线 `ws/agent_hub.go` 一字不动。

1. 删文件（70 个 + stubs）：
```bash
cd cv-engine/server
while read f; do rm -f "$f"; done < ../../../docs/plans/codebase-cleanup-20261222/attachments/engine/DELETED-FILES.txt
rm -rf stubs
```
预期：`DELETED-FILES.txt` 共 70 行，全部删除成功，无 MISSING。
2. 覆盖改动文件（34 个，保持目录结构）：
```bash
cd <repo>/docs/plans/codebase-cleanup-20261222/attachments/engine
find . -type f -name '*.go' -o -name 'go.mod' -o -name 'go.sum' | while read f; do cp "$f" "<repo>/cv-engine/server/$f"; done
```
3. 验证（预期逐条一致）：
```bash
cd cv-engine/server
gofmt -l ./cmd ./internal                                     # 预期：空
go build ./...                                                # 预期：无输出
go vet ./...                                                  # 预期：无输出
go test ./internal/... ./cmd/...                              # 预期：7 个 ok
go run golang.org/x/tools/cmd/deadcode@latest ./...           # 预期：仅 minna_core_identity.go:68 一行
go run honnef.co/go/tools/cmd/staticcheck@latest -checks U1000 ./...   # 预期：无输出（下载噪音除外）
```
4. `git add -A cv-engine/server && git commit -m "cleanup(wave2): engine — retire omni/direct/recording/tasks/rag pipelines; keep livekit trunk"`,回 B0 目录。

### B2 · Python / inference（退化为健康检查壳）

1. 删目录/文件（在 repo 根执行）：
```bash
rm -rf cv-engine/models cv-engine/inference/pi_bridge cv-engine/inference/rag \
       cv-engine/inference/plugins/voice_llm/persona \
       cv-engine/tests/integration cv-engine/infra/config/asr_models \
       cv-engine/infra/config/avatar_models cv-engine/infra/config/embedding_models \
       cv-engine/infra/config/omni_models cv-engine/infra/config/tts_models \
       cv-engine/infra/config/subagents
rm -f cv-engine/inference/services/rag_service.py \
      cv-engine/inference/plugins/voice_llm/{doubao_config,doubao_protocol,doubao_realtime,gemini_live,openai_realtime_compatible,qwen_omni_realtime,persona_agent}.py \
      cv-engine/inference/plugins/avatar/{flash_head_plugin,live_act_plugin,warmup}.py \
      cv-engine/inference/plugins/asr/whisper_plugin.py \
      cv-engine/inference/plugins/tts/qwen_tts_plugin.py \
      cv-engine/inference/plugins/llm/litellm_plugin.py \
      cv-engine/tests/unit/{test_doubao_plugin,test_persona_agent_plugin,test_qwen_omni_plugin,test_openai_realtime_plugin,test_persona_rag_tool,test_flash_head_plugin,test_live_act_plugin,test_avatar_warmup,test_fp4_gemm,test_rag_engine,test_vector_store,test_whisper_plugin,test_litellm_plugin,test_qwen_tts_plugin}.py \
      cv-engine/infra/{Dockerfile.frontend,Dockerfile.inference,Dockerfile.server,docker-compose.yml} \
      cv-engine/{package.json,package-lock.json,claude.md} \
      cv-engine/scripts/{inference.sh,inference_multi_gpu.sh,persona_subagent_e2e_verify.sh,start_services.sh,chain_connectivity_quick_test.py,voice_chain_connectivity_quick.py,voice_chain_connectivity_silence_sim.py,requirements-minna-avatar.txt} \
      cv-engine/infra/config/llm_models/{atlas,cheaperinference,litellm}.yaml
```
注意：`cv-engine/claude.md` 是软链 → `AGENTS.md`，删除软链本身，AGENTS.md 保留。
2. `inference/server.py` 三处删除（各恰好 1 处，多或少都停）：
   - import 块中的 `rag_pb2_grpc,` 一行；
   - `from inference.services.rag_service import RAGGRPCService` 一行；
   - `_register_grpc_services` 里的 `rag_pb2_grpc.add_RAGServiceServicer_to_server(RAGGRPCService(self.config), self.server)` 两行。
3. `scripts/minna_run.py`：删除 `env['MINNA_FLOWACT_TAP']='true'` 及其上方 3 行注释（`MINNA_VOICE_TEST` 行保留）。
4. `pyproject.toml`：extras 删除 `litellm`、`rag`、`milvus`、`flash_head`、`live_act`、`asr` 六项；`all` 改为 `"cyberverse[inference,llm,tts,omni,agent]"`；`[tool.pytest.ini_options]` 的 `markers = [...]` 块删除。改完 `python3 -c "import tomllib; tomllib.load(open('cv-engine/pyproject.toml','rb'))"` 必须通过。
5. 模板覆盖：`infra/config/cyberverse.yaml`、`minna-voice.yaml`、`env` 三个文件用 B2 附件版覆盖（在本机验证过；内容见执行会话附带的 `attachments/config/`，若无则按 plan 附录 A 手写——三份都在附录 A 原样给出）。
6. Makefile 精简（4 处编辑，见附录 B 原样给出目标版全文，直接整体覆盖 `cv-engine/Makefile`）。
7. 验证：
```bash
cd cv-engine && cp -R ../cv-engine/inference/generated /tmp/keep-generated 2>/dev/null || true
.venv/bin/python -m pytest tests/unit -q -p no:cacheprovider   # 预期：95 passed, 2 skipped
```
（generated/ 是 git-ignored 生成物，机器上已存在；全新克隆需先 `make proto`，与本批无关。）
8. commit：`cleanup(wave2): python — drop retired plugins/models/infra; inference stays as health shell`。

### B3 · 前端

1. 用 `attachments/frontend/` 的 7 个文件按目录覆盖 `cv-engine/frontend/` 下同名文件；`rm cv-engine/frontend/package-lock.json`。
2. 验证：
```bash
cd cv-engine/frontend && npm run type-check   # 预期：无错误
npm run build                                  # 预期：built in ... 无 error
```
3. commit：`cleanup(wave2): frontend — trim chat/api/types/launch-state to the livekit voice trunk`。

### B4 · deploy + 闸测试

1. `cp docs/plans/codebase-cleanup-20261222/attachments/config/tencent-voice.yaml deploy/tencent-voice.yaml`。
2. `minna-core/tests/scripts/test_phase3_cleanup_baseline.py` 两处编辑（见附录 C 原样 diff）。
3. 验证：
```bash
python3 -c "import yaml; yaml.safe_load(open('deploy/tencent-voice.yaml')); print('yaml OK')"
cd minna-core && ./scripts/run_domain_tests.sh all   # 预期：全绿（本机需 PG；无 PG 环境至少跑第 4 步）
```
若无数据库环境，明确在报告里写「run_domain_tests 未跑，原因 X」，不许谎报。
4. commit：`cleanup(wave2): deploy config + release-gate tests aligned with the livekit-only engine`。

### B5 · 文档批次（先动笔的都要能被 grep 验收）

顺序执行，每步后跑对应验证：

1. **图号统一**：活文档（排除 `archive/ docs/history/ docs/reports/ docs/plans/ specs/ devpack/ 000-Assets/ private-workspace/ node_modules/`）中：
   - `3546221` → `4016640`（当前命中：`docs/01_产品与整体架构.md`、`docs/02_开发与接口规范.md`、`docs/research/数字人接入现状_百度曦灵与MiniMax.md`；`devpack/` 两处随归档消失，不用改）。
   - `怡宁`措辞：15 个活文档里「怡宁形象/怡宁数字人」→「Minna 形象（figure 4016640）」。逐文件改，不改句子其余部分。
   - 验证：`grep -rn '3546221' --include='*.md' docs README.md AGENTS.md cv-engine minna-core | grep -v archive | wc -l` 预期 0（cv-engine/server 测试里的 3546221 是任意 fixture 值，不改代码）。
2. **根 README.md / AGENTS.md**：按附录 D 的替换块改（README 定版行 + AGENTS.md L24/L29/L38/L43/L45 五处 + Commands 的 lint 行）。
3. **cv-engine/AGENTS.md**：整体重写为附录 E 版本（删通用说教块，索引改为现存文件真话）。`cv-engine/claude.md` 软链已在 B2 删除，AGENTS.md 里的相关说明行同步删。
4. **docs/08、docs/13、docs/00**：按附录 F 逐处替换。
5. **specs 05/08/09**：文件顶部 YAML 头下加一行 `> **状态：已过时（2026-12-22 清理后）。现行架构见 docs/diagrams/arch-20261209/ 与本文件结尾的实际做法回填。**`。
6. **归档移动**（`git mv`，不改内容）：
   - `specs/10…16 七份` → `archive/specs/`
   - `devpack/` 整目录 → `archive/devpack/`
   - `cv-engine/docs/` 整目录 → `archive/cv-engine-docs/`
   - `docs/refactor-plan.md`、`docs/refactor-spec.md` → `archive/docs/`
   - `cv-engine/README.md` `README.zh-CN.md` `README.ja.md` `README.ko.md` → `archive/cv-engine-readmes/`
   - 同步 `archive/index.md`（每类目加一行）与 `docs/README.md`（编号说明加「10–17 已过时/归档」注）。
7. 验证：`python3 scripts/check_docs_index.py` 预期 `0 missing / 0 broken`。若归档导致断链（还有活文档链接到被移走的文件），把该链接改为 `archive/` 新路径。
8. commit：`cleanup(wave2): docs — figure 4016640 sweep, truth-first README/AGENTS, archive retired specs & devpack`。

### B6 · 总验收（全跑一遍，输出留档）

按 spec.md 第 7 节 9 条逐条执行，把每条的输出（含失败输出）贴进执行报告 `docs/reports/cleanup-20261222-report.md`（新建，格式不限，说人话）。最后：

```bash
git diff --stat main...HEAD | tail -1     # 汇总行贴进报告
git log --oneline main..HEAD              # 预期 5 个 commit（B1-B5 各一）
```

**停在分支上等用户 merge，不 push、不部署。**

## 3. 风险与对策

| 风险 | 对策 |
|---|---|
| 执行会话乱删红线文件 | B1 前先 `git diff --stat` 记录；B6 第 9 条红线目录 diff 必须为空 |
| `go test` 挂在测试文件引用已删符号 | 本计划 B1 的覆盖文件里已含全部测试手术；若仍报编译错，停，把错误贴出来，不要自己改测试断言 |
| 全新环境没有 inference/generated 或 node_modules | generated 用 `make proto` 重生成；前端 `npm install` 后再跑闸（都属环境准备，不算本批改动） |
| minna-core 闸测试因 DB 缺失跑不了 | 允许只跑 tests/scripts 子集；缺 DB 必须如实写进报告 |
| 归档移动造成文档断链 | check_docs_index 兜底；改链只允许指向 archive/ 新路径 |

## 4. Proof（本计划的可信度）

目标状态不是拍的——2026-12-22 在本机 /tmp 全量模拟后逐闸验证过（与基线 `8b92179` 相同输入）：

- Go：`build`/`vet` 干净，7 包 `go test` 全绿，`deadcode` 仅剩 1 项（故意保留的 FR-005 读取器），`gofmt`/`U1000` 空，`make build-go` 成功且不再需要 opus/soxr；`go.mod` 掉 media-sdk/opus/sqlite（pion 系降为间接），`go.sum` 349→296 行。
- Python：95 passed / 2 skipped / 0 failed。
- 前端：`vue-tsc` 0 错误，`vite build` 通过。
- 业务闸：`tests/scripts` 30/30 通过（含本批同步修改后的 phase3 基线测试），`check_docs_index` 绿。
- 数字：引擎 Go 37,345 → 13,171 行（-65%）；删 70 引擎文件 + 3 stubs + 230 个 Python 跟踪文件（models/ 176 个）；`deploy/tencent-voice.yaml` 79→37 行。

## 5. Scenario map（改了会影响谁）

- `ParentAvatarCallPage.vue`：行为不变（信号仍发 `client_media_ready`，百度 PCM 中继、三语路由、单房间复用全保留）；只有 welcome 状态文案消失（FR-028 的欢迎词由 voice-agent 说话，不在页面显示计时，不受影响）。
- `VoiceSessionPage.vue`（免费语音页）：零改动（只用 useLiveKitVoice）。
- 管理端页面：零改动（走 /business-api）。
- `voice-agent`：零改动；引擎 WS 少了 signaling/visual 噪音消息。
- 部署脚本：`deploy_tencent_full.sh`/`health_watchdog.sh` 零改动（inference :15051 保留为健康壳）。

## 6. Out of scope（明确不做）

- F-2 prep 页直付不计量缺陷（独立 intent）。
- 线上 Caddy `/rt/*` 差异处置（服务器 diff 后另案）。
- inference 进程整体退役（B 批只退化为健康壳；等里程碑一收尾另案）。
- `e2e_wave15/16`、`e2e_livekit_voice_verify.py`、`e2e_openviking_chat_verify.py`、MiniMax/ov_cloud 工具脚本的清理（phase2 闸测试仍引用，另案）。
- 任何部署、push、网关变更。

## 7. Alternatives rejected

- **保留 omni 管道做「以后可能用」**：deadcode 证明不可达，git tag 可找回；留着只会继续撒谎。
- **一次性大 commit**：四道闸要能定位是哪批引入的问题，必须分批。
- **顺手修 F-2 计费缺陷**：跨到 `/parent/*` 红线页面 + 计费语义，混进清理会稀释评审。
- **把 Caddy 仓库版当线上版直接覆盖**：AGENTS.md 明令禁止（线上多一条路由）。

---

## 附录 A · 三份模板目标版（原样覆盖）

### A-1 `cv-engine/infra/config/cyberverse.yaml`
（执行会话直接复制 `attachments/config/cyberverse.yaml`；若缺失，用下文。）
```yaml
# cv-engine example configuration.
# Copy the template directory to a local editable config:
#   cp -r infra/config config
#
# Production values live in deploy/tencent-voice.yaml; scripts/minna_run.py
# layers infra/config/minna-voice.yaml on top of it. Since the 2026-12 cleanup
# the engine drives no inference plugin itself — every voice turn runs on the
# voice-agent (brain + MiniMax TTS) — so this template only carries the gRPC
# health-check shell plus the llm.openai plugin the deploy config keeps
# registered. ${VAR} values are expanded from infra/config/env / the environment.

server:
    host: "0.0.0.0"
    http_port: 8080
    grpc_port: 50051
    cors_origins: ["https://www.cyberverse.cc"]

livekit:
    url: "${LIVEKIT_URL}"
    api_key: "${LIVEKIT_API_KEY}"
    api_secret: "${LIVEKIT_API_SECRET}"

inference:
    avatar:
        enabled: false
    llm:
        default: openai

session:
    max_concurrent: 4
    idle_timeout_s: 300
    max_duration_s: 3600

inference_grpc:
    addr: "localhost:50051"
```

### A-2 `cv-engine/infra/config/minna-voice.yaml`
（复制 `attachments/config/minna-voice.yaml`。）
```yaml
# Local-only overrides for the engine runtime config.
# Every production value lives in deploy/tencent-voice.yaml. scripts/minna_run.py
# layers this file on top of that single source before starting local services.
# Keep only local deltas here.
server:
  cors_origins:
  - http://127.0.0.1:15173
session:
  max_concurrent: 4
```

### A-3 `cv-engine/infra/config/env`
（复制 `attachments/config/env`。要点：只留 OPENAI/DASHSCOPE/BAIDU_XILING/LIVEKIT 占位符，全为占位值，无真实凭据。）

## 附录 B · `cv-engine/Makefile` 目标版（整体覆盖）

```make
.PHONY: proto setup setup-agent test test-py test-go build build-go frontend-build server frontend lint clean

# Locate Go 1.25: system package, user SDK install, or PATH fallback
GO ?= $(shell \
  if [ -x /usr/lib/go-1.25/bin/go ]; then echo /usr/lib/go-1.25/bin/go; \
  elif [ -x $(HOME)/sdk/go1.25.9/bin/go ]; then echo $(HOME)/sdk/go1.25.9/bin/go; \
  else echo go; fi)

# Locate Node 22+ via nvm or PATH fallback
NVM_NODE      := $(HOME)/.nvm/versions/node
NODE_BIN      ?= $(shell \
  found=$$(ls -d $(NVM_NODE)/v22.*/bin/node 2>/dev/null | sort -V | tail -1); \
  if [ -x "$$found" ]; then dirname "$$found"; \
  else echo ""; fi)

FRONTEND_DOMAIN ?= www.cyberverse.cc
FRONTEND_WS_BASE ?= wss://$(FRONTEND_DOMAIN)

# Proto generation (Python + Go)
proto:
	./scripts/generate_proto.sh

# First-time setup (install Python deps before proto so grpc_tools is available)
setup:
	pip install -e ".[dev,inference]"
	$(MAKE) proto
	cd frontend && npm install

setup-agent:
	pip install -e ".[agent]"

# Testing
test: test-py test-go

test-py:
	python -m pytest tests/unit -v

test-go:
	cd server && $(GO) test ./... -v

# Development servers
#   The project stack is started by scripts/minna_run.py instead; these targets
#   are the upstream single-service entry points.
server:
	# Load env files and start livekit-enabled server.
	@set -a; [ -f ./.env ] && . ./.env; [ -f ./config/env ] && . ./config/env; set +a; \
	  cd server && $(GO) run -tags livekit ./cmd/cyberverse-server/ --config ../config/cyberverse.yaml

frontend:
	@if [ -n "$(NODE_BIN)" ]; then export PATH=$(NODE_BIN):$$PATH; fi; cd frontend && CHOKIDAR_USEPOLLING=true npm run dev

# Build
build: build-go frontend-build

build-go:
	# Build with the "livekit" tag so LiveKit functionality is enabled in production too.
	# Pure Go since the 2026-12 cleanup: no opus/soxr C libraries are needed.
	cd server && $(GO) build -tags livekit -o ../bin/cyberverse-server ./cmd/cyberverse-server/

frontend-build:
	@if [ -n "$(NODE_BIN)" ]; then export PATH=$(NODE_BIN):$$PATH; fi; cd frontend && VITE_WS_BASE=$(FRONTEND_WS_BASE) npm run build

# Clean generated files
clean:
	rm -f inference/generated/*_pb2*.py
	rm -f server/internal/pb/*.go
	rm -rf bin/
```
（`lint` 保留为空目标占位——AGENTS.md 写着「make lint 是空目标」，不破坏该约定。）

## 附录 C · `minna-core/tests/scripts/test_phase3_cleanup_baseline.py` 两处替换

替换 1（路由清单）：
```python
    for route in (
        "POST /api/v1/sessions",
        "DELETE /api/v1/sessions/{id}",
        "POST /api/v1/sessions/{id}/message",
        "GET /api/v1/sessions",
        # The voice trunk's two WebSocket legs: browser <-> engine and
        # voice-agent <-> engine (pinned by the 2026-12 cleanup).
        "GET /ws/chat/{id}",
        "GET /ws/agent/{id}",
    ):
```
替换 2（deploy 断言翻转）：
```python
    deploy = VOICE_YAML.read_text(encoding="utf-8")
    assert "inference.plugins.tts.minimax_tts_plugin" not in deploy
    assert "inference.plugins.asr.qwen_asr_plugin" not in deploy
    # 2026-12 cleanup: the engine-side direct pipeline (whisper ASR, Qwen TTS,
    # RAG, visual input, TURN, recording) is gone too, and nothing may add its
    # keys back to the deployed config. The engine ignores pipeline.* now.
    for retired in (
        "inference.plugins.asr.whisper_plugin",
        "inference.plugins.tts.qwen_tts_plugin",
        "default: whisper",
        "default: qwen",
        "turn_password",
        "recording:",
    ):
        assert retired not in deploy, retired
```

## 附录 D · 根 README/AGENTS 替换块

D-1 `README.md:5` 定版行改为：
```
定版（2026-12）：数字人 = 百度曦灵（Minna 形象 figure 4016640）；TTS = MiniMax 克隆音色（语速 1.0，`minna_cn_clone03` 不改）；ASR/LLM = 百炼 qwen（跑在 voice-agent 内）；知识库 = OpenViking；引擎 = cv-engine（Go，房间 + WS 中继）+ voice-agent（Python，语音回合）；业务层 = minna-core + PostgreSQL；前端 = Vue 3。
```
D-2 `AGENTS.md`：
- L24 红线改为：`- 引擎（cv-engine/server/）不得读写角色对话历史（2026-12 清理后连读都没有了）；对话与记忆只在 minna-core。`
- L29 改为：`- 语音回合全部在 cv-engine/voice-agent/（livekit-agents）。cv-engine/inference/ 只剩 gRPC 健康检查壳；不要再往里加插件。`
- L38 Architecture 推理行改为：`- cv-engine/voice-agent/：语音接待程序，端口 8082。生产用的识别（qwen streaming STT）和合成（MiniMax bidi 克隆音色）在这里；cv-engine/inference/ 是健康检查壳（15051）。`
- L43 补一句：`cv-engine/server/internal/pb/ 为协议生成物，不要手改。`
- L45 整行删除（待清理清单已清完），替换为：`- 退役代码已随 2026-12 清理删除；历史实现找回用 git tag pre-cleanup-20261222。`
- L58 的 claude.md 说明行删除（软链已移除，只维护 AGENTS.md）。

## 附录 E · `cv-engine/AGENTS.md` 目标版要点（整体重写）

保留文件头 3 条 Project Guidelines；「数字人接入文件索引」按现状重写：
- 架构一句话改为：`数字人厂商只收音频；ASR→brain→TTS 全部在 voice-agent，引擎只建 LiveKit 房间和中继 WebSocket；换厂商不动语音栈。`
- 会话与编排表：`orchestrator.go`（房间生命周期 + HealthCheck）、`session.go`（Session/SessionManager，standard-only）、`character/store.go`（CRUD/保留逻辑）、`api/handlers.go`（sessions 创建/删除/消息 + WS 中继）、`api/router.go`（现存路由清单）、`api/offline_videos.go`（百度专属离线视频）。
- 语音栈表：`voice-agent/{agent,minimax_tts,qwen_stt,qwen_streaming_stt,ws_bridge,ledger_client,preflight}.py`，标明红线（`send_baidu_xiling_audio` + 队列 1024 + `is_final:true`）。
- 百度通道表：`api/baidu_xiling.go`、`api/baidu_xiling_video.go`、`frontend/src/components/BaiduXilingPlayer.vue`、`frontend/src/pages/parent/ParentAvatarCallPage.vue`（三语显式选择 + 单房间复用）；figure `4016640`。
- 运维脚本表：`generate_proto.sh`、`minna_run.py`、`minna_log.py`、`e2e_livekit_voice_verify.py`、`minna_minimax_*.py`、`ov_cloud_*.py`。
- 配置部署表：`deploy/tencent-voice.yaml`、`infra/config/minna-voice.yaml`、brain 指路。
- 踩坑高发区 7 条保留（内容已验证仍成立）。
- 74 行以后的通用「Truth-First」说教块整块删除。

## 附录 F · docs/00、08、13 替换点（先 grep 再改，改前改后各记一行）

- `docs/08_部署与测试入口.md:9-16` 的测试页表格（指向已删测试页/命令）替换为一段：现行入口 = `docs/00` + `AGENTS.md` Commands；e2e 验收脚本清单见 `cv-engine/scripts/`。
- `docs/13_项目目录与文件功能地图.md`：删除 `agenttask/`、`mediapeer/`、`direct/`、`recording/`、`rag/`、`models/`、`inference/plugins` 明细行；orchestrator 描述改为「房间生命周期 + WS 中继」。
- `docs/00_项目现状与入口.md`：现状数字改为 2026-12-22 清理后口径（引擎 ≈13k 行 / voice-agent 主干 / 推理健康壳），并保留原入口链接。
