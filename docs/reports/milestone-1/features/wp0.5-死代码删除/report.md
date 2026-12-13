# WP0.5 前端死代码与孤儿资源删除 · 记录

## 一句话效果

前端带着 19 个谁也到不了的文件（6479 行：旧 WebRTC 直连链路 2557 行、角色编辑 12 组件等）、7.6MB 演示图和 1335 行没人引用的三语文案在仓库里，每个改前端的人和 AI 都要先分辨哪些是活的。现在全部删掉：引用图脚本固化成 `scripts/check_frontend_reachability.py` 随手可跑，构建产物逐字节核过没变，`@anam-ai/js-sdk` 和 `pinia` 两个零使用依赖一并卸载。

## 改前

> 2026-12-13 在 main `5ce2c1d` 上实测。

1. 19 个不可达文件 6479 行（引用图从 `src/main.ts` 出发数出）：12 个组件（`AppHeader`/`AvatarUpload`/`CharacterCard`/`ChatPanel`/`ControlBar`/`CvSelect`/`KnowledgeSourceManager`/`LanguageSwitcher`/`SetupBanner`/`TaskProgressCard`/`VideoPlayer`/`VoiceWaveform`）+ `useWebRTC.ts`/`useDirectWebRTC.ts`（2557 行，迁移提交 `3201690` 把通话页换成 `useLiveKitVoice` 后不可达，Q-22 已确认删）+ `useVisualInput.ts` + `stores/characters.ts`/`settings.ts`（整个 stores/ 目录随之消失）+ `launchModePreference.ts`/`voice.ts`。`CitationPill.vue` 是第 20 个不可达文件但按计划保留（WP5 要重新接上）。
2. `public/liukanshan/` 7 张演示图 7.6MB、`public/icons.svg` 8KB——代码里零引用，只有治理文档在描述删除这件事时提到它们。
3. `@anam-ai/js-sdk` 依赖全仓零 import；`pinia` 只剩 `main.ts:9` 一次空注册（stores 删完后没有任何 store）。
4. 文案孤儿：15 个整组命名空间零引用（`appHeader`/`common`/`landing`/`setup`/`characterList`/`characterCard`/`avatarUpload`/`characterEdit`/`settings`/`launch`/`offlineVideo`/`session`/`controlBar`/`visualInput`/`voices`，每组 393 个 key ×3 语言）；活组里 14 个散 key（`locale.zh/en/zhHans/zhHant`、`chat` 6 个、`u` 4 个）只被待删文件引用。plan 写的是「9 组 + 23 key」，按 plan 自己的规矩以重跑脚本为准（两法各数一遍：整组按命名空间字面引用数、散 key 按叶子 key 逐一反查）。
5. 三份文档把待删组件登记成「在用」：`intent/openviking-integration/repo-capabilities.json` CAP-04 列 13 个源文件、`specs/16:87` 与架构正文模块 19 写着通话页还在用 WebRTC 直连（迁移提交 `3201690` 之后早已不是）。

## 改后

- 引用图脚本固化：`scripts/check_frontend_reachability.py`（入口 `src/main.ts`，解析 `from`/裸 `import`/动态 `import()`，无别名配置已核实；内置护栏——发现 `import.meta.glob`/`defineAsyncComponent`/全局组件注册就拒绝分析退出 2，保证静态解析完整性）。输出：58 可达 / 20 不可达 6746 行，与 plan 3.1 逐文件一致。
- 删除 19 文件 + `liukanshan/` 7 图 + `icons.svg`（27 个文件，提交 `5d6db88`）。
- `messages.ts` 4257 → 2922 行（-1335）：15 整组 ×3 语言 + 14 散 key ×3 语言，精确命中预期计数（45 块 + 42 行）；`locale.switchLabel`（ParentHeader 在用）与 `parent.knowledge.*`（CitationPill 6 key）保留。
- 依赖卸载（提交 `cbb62c2`）：`@anam-ai/js-sdk`、`pinia` 出 package.json 与锁文件，`main.ts` 空注册删除。
- 三份文档改掉：CAP-04 剪到只剩 `BaiduXilingPlayer.vue` 并加注记；specs/16:87 与架构正文模块 19 各加「已过时 · 2026-12-13 注」（历史保留，现状以注为准）；架构正文顺手把 4213 行的 messages.ts 行数、已不存在的 `useRealtimeVoice.ts`/Anam 前端文件等过时事实改到当前实况。

## 怎么验证的

| 验证 | 结果 |
|---|---|
| 基线（删前）：type-check + `npm run build` | 双绿；构建 709ms。plan 提到的「12-10 构建失败」在本 HEAD 不复现——当日记录是生产 bundle 校验环节的问题（懒加载 chunk 路径），非本地构建问题；删后好坏可归因于删除本身 |
| 引用图脚本 vs plan 3.1 清单 | 逐文件一致（20 个 6746 行）；第二法独立交叉验证：19 个待删文件里只有 2 条入边，且都来自同批待删文件（AppHeader→LanguageSwitcher、ChatPanel→TaskProgressCard），e2e 与 src 外零引用 |
| 孤儿文案两法核对 | 法 A（命名空间字面引用）数出 15 组；法 B（叶子 key 逐一反查）确认活组散 key 14 个/语言；`t(\`…\${…}\`)` 动态拼 key 全仓只有 `admin.uploadCenter.*` 一处（不在删除范围）；字符串拼接 key 零处 |
| 删后 type-check + 构建 | 双绿，构建 430ms |
| 样式留底对比 | 29 个 chunk CSS：28 个与删前**逐字节一致**（连内容哈希都没变）；`index.css` 只少了 210 个 Tailwind 工具类，逐个反查——剩余全部模板的字面 class 候选与消失类**零交集**（唯一疑似 `md` 是文件扩展名字符串，非 CSS 类；剩余代码里唯一的动态模板 `` `text-${turnSeq}` `` 是 DOM 元素 id 不是类名） |
| E2E 全量 | 74 passed / 4 skipped / 0 failed（与基线持平）。首轮跑出 2 失败均为环境问题：`05-queue` 是 18118 后端漏了 `MINNA_MAX_CONCURRENT_AVATAR=1`（config 头部要求，补上即过）；brain 门控用例转跳是后端漏了 `BRAIN_INTERNAL_TOKEN`（补上即过）；capture_gallery 单跑即过（并发时序抖动）。修正后全量复跑绿 |
| 其余两套门禁 | minna-core 773 passed / 4 skipped；cv-engine pytest 231 passed + `go test ./...` 全 ok（之前一次 2 failed 是从 `cv-engine/server` 目录跑 pytest 的 cwd 假象，按 make test 原样从 cv-engine 根跑全绿） |
| 资源收尾 | E2E 用后即收：18118 uvicorn pkill、`minna_run stop`，六个端口（18100/15051/18080/15173/5199/18118）lsof 全空，无残留进程；测试重截的 10 张截图已 `git checkout` 还原 |

## 提交号

- `5d6db88`：删除本体（19 文件 + 静态资源 + 孤儿文案 + 引用图脚本 + 三份文档）
- `cbb62c2`：依赖卸载（锁文件单独提交，按 plan 要求）

## 没做的、已知问题

- `services/api.ts` 的 `createAnamSessionToken`（封装 `/sessions/:id/anam/session-token`）零调用方，且引擎侧已无对应端点——不在 plan 的删除清单里，本轮按清单执行不扩围；登记待后续清理。
- 引擎侧会话创建仍保留 Anam 后端分支（`server/internal/api/handlers.go:399-407`），属引擎范围，WP0 不动（K10）。
- `CitationPill.vue`（267 行）仍是不可达文件，按 plan 保留到 WP5 重新接上；`check_frontend_reachability.py` 每次都会把它列出来，属预期。
