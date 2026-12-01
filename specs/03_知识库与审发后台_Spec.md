# Spec 03：知识库管道与审发管理后台（M11）

> 归属赛道：**Track B（知识后台）** ｜ 对应波次：**Wave 1** ｜ 前置依赖：**Spec 01**

---

## 一、定位与修改边界

- **做什么**：实现管理员上传 PDF/DOCX/MP3/MP4/工具文档、强制记录授权来源、音视频自动转写、OpenViking 异步入库轮询、Dr Minna 独立审核发布、已发布白名单过滤、以及下架 60 秒内生效。
- **不做什么**：不直接把 18 本出版验证书当作正式对外语料；不让未审核文档进入 Brain 检索结果。
- **独占修改目录**：`minna-core/minna/domains/knowledge/`、`minna-core/minna/worker/ov_ingest.py`、`minna-core/minna/worker/transcribe.py`、`minna-core/tests/domains/test_knowledge.py`、`cv-engine/frontend/src/pages/admin/Knowledge*.vue`。

---

## 二、业务规则与不可违背红线

1. **授权记录必填（C11）**：上传任何知识文件时 `license_source` 不得为空，否则后端直接返回 `400 LICENSE_REQUIRED`。
2. **审发分离（D-3）**：上传者不能审批自己上传的版本，后端强校验 `reviewer_id != uploader_id`，违反直接返回 `403 SELF_APPROVAL_FORBIDDEN`（即使角色是 `ops` 也不例外）。
3. **白名单硬隔离**：Brain 检索 OpenViking 时，只保留命中 URI 属于 `GET /api/v1/internal/knowledge/whitelist`（即 `publish_status == 'published'`）的片段。草稿、待审、驳回、下架文档 **0 曝光**。
4. **下架 ≤ 60 秒生效**：点击下架立即将 PostgreSQL 中该版本置为 `unpublished`（白名单秒级剔除），同时异步入队删除 OpenViking 对应资源。
5. **音视频转写**：OpenViking 不直接解析音视频，必须先经 `worker/transcribe.py`（双模 `TRANSCRIBE_BACKEND=mock|dashscope`）转成规范 Markdown 再入库。

---

## 三、状态机与核心接口

- **状态流转**：`draft` → (`transcribing` 音视频) → `parsing` → `pending_review` → `published` / `rejected`；`published` → `unpublished`。
- **核心接口**：
  - `POST /api/v1/admin/knowledge/upload`（角色：`uploader` / `ops`）
  - `GET /api/v1/admin/knowledge/versions` & `GET /api/v1/admin/knowledge/versions/{id}/preview`
  - `POST /api/v1/admin/knowledge/versions/{id}/review`（角色：`reviewer` / `ops`，决策：`approved` / `rejected` / `unpublished`）
  - `GET /api/v1/internal/knowledge/whitelist`（供 Brain 读取已发布 URI 集合）

---

## 四、按部就班执行步骤

- [x] **Step 1（Wave 0）**：完成 `domains/knowledge/router.py` 状态机骨架与单测。
- [ ] **Step 2（Wave 1）**：接入双模存储 `STORAGE_BACKEND=local|cos` 保存原件并计算 `checksum_sha256`，持久化写入 `knowledge_assets` / `knowledge_versions` / `knowledge_reviews`。
- [ ] **Step 3（Wave 1）**：实现 `worker/transcribe.py`（百炼 ASR + mock）与 `worker/ov_ingest.py`（封装现有 `ov_cloud_upload.py` 两步上传与轮询）。
- [ ] **Step 4（Wave 1）**：在 `brain/app.py` 的 `retrieve_context` 中接入已发布白名单过滤与来源标注返回。
- [ ] **Step 5（Wave 1）**：在 `cv-engine/frontend` 新建 `/admin/knowledge`（上传与解析状态）与 `/admin/review`（审核预览与发布/下架）。

---

## 五、强制自检测试（Test Plan）

| 用例编号 | 测试场景 | 输入与操作 | 预期结果 |
| --- | --- | --- | --- |
| `T-03-01` | 缺授权来源拦截 | 上传文档时 `license_source` 传空或空格 | 返回 `400 LICENSE_REQUIRED` |
| `T-03-02` | 上传人自审拦截 | 同一账号上传后尝试调用 `/review` 批准 | 返回 `403 SELF_APPROVAL_FORBIDDEN` |
| `T-03-03` | 审发白名单与 60s 下架 | 独立 `reviewer` 批准 → 查白名单 → 再下架 → 查白名单 | 批准前不在白名单；批准后立即可见；下架后立即移出（≤60s） |
| `T-03-04` | 音频转写与 Brain 引用（Wave 1） | 上传测试 MP3 → Worker 转写解析 → 审核发布 → L1 纯文本提问 | Brain 命中该文档内容并返回出处；未发布文档 0 命中 |

**执行命令**：
```bash
cd github-repo/minna-core && ./scripts/run_domain_tests.sh knowledge
```

---

## 六、阶段验收标准（Stage Gate）

- `./scripts/run_domain_tests.sh knowledge` **全部通过**；
- `cv-engine/frontend` 后台页面 `npm run build` **0 报错**；
- 实测一条「上传 → 独立审核 → L1 提问命中 → 下架不再命中」端到端闭环通过。
