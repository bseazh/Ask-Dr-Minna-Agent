# F17 知识材料导入与版本 · 核对关单

- **所属里程碑**:Milestone 1 对齐 · 收尾核对批
- **对应功能**:F17(知识材料导入与版本)
- **完成日期**:2026-12-13
- **性质**:**核对关单,零代码变更**——知识材料的导入链与版本管理在 Phase 4 与 OpenViking 接入波次已交付,本批核对映射并登记证据。

## 六栏记录

| 栏 | 内容 |
| --- | --- |
| 一句话效果 | 知识材料(文档/音视频)上传后先进审核,批准发布才进大脑检索白名单,下架 60 秒内退出白名单;每份材料带版本号(资产/版本/审核三表,首次上传即 v1),OpenViking strict 模式下解析失败把版本标 failed 不让坏数据进检索;上传管线支持真实 viking URI inline 入库,转写/解析失败留明确本地标记——导入与版本能力齐备,全部有用例锁定。 |
| 改前 | 总表 F17 标「未开始」。 |
| 改后 | 能力映射:数据模型 `knowledge_assets`/`knowledge_versions`/`knowledge_reviews` 三表(`minna/domains/knowledge/service.py:1-14`,资产带 `current_version_id`,首次上传 `create_asset_with_version` 生成 v1,`service.py:50`);导入链=上传(多部分管线 `test_multipart_upload_pipeline_whitelist_and_search`)→审核分离与白名单生命周期(`test_knowledge_review_separation_and_whitelist_lifecycle`,与 F16 内容审核同一套批准门)→发布进白名单;下架 SLA=`test_takedown_exits_brain_whitelist_within_60s_sla`(响应写回前已退出大脑白名单);音视频=转写 mock→DashScope 降级(`test_audio_transcribe_mock_then_dashscope_degrades`);**版本**=OV strict 模式解析失败标版本 failed(`test_ov_strict_mode_marks_version_failed`)、队列 run key 幂等(`test_queue_run_key_is_idempotent`);Postgres 后端全生命周期(`test_pg_upload_whitelist_unpublish_lifecycle`);资产上传 inline 入库真 viking URI(`test_assets_upload_inline_ingest_real_viking_uri`)、降级留显式本地标记(`test_assets_upload_degraded_keeps_explicit_local_marker`);内部检索只走已发布白名单(`service.py:272`)。脑侧 OpenViking 云端检索由环境开关接入(既有交付)。 |
| 怎么验证的 | 上述用例全部在刚推送的全量 minna-core **831 passed / 4 skipped / 0 failed**(2026-12-13 实测)内。零新增测试,零代码改动。 |
| 提交号 | docs:`待回填`(本记录与总表一起提交) |
| 没做的已知问题 | ①合同 6.7 的 24 份教学摘要**分批入库进度**是运营/内容侧工作(第一批 07/14/18/19/23 样板、逐份审批),入库通道本表已验证,具体哪些材料进了生产库看评估记录(T4 评测证据链);②「版本 diff/回滚到旧版本」UI 未做——版本表与 current_version_id 已支撑数据层,管理端界面按需再加;③材料的原文预览(docx/pdf 文本层提取)已有(`test_build_preview_docx_extracts_real_text`),扫描版 PDF 明确提示走 OpenViking 解析(`test_build_preview_pdf_without_text_layer_notes_openviking`)。 |

## 测试入口

- `cd minna-core && MINNA_DATABASE_URL='postgresql+psycopg://postgres@127.0.0.1:5432/minna_test' PYTHONPATH=. ../cv-engine/.venv/bin/pytest tests/domains/test_knowledge.py -q`
