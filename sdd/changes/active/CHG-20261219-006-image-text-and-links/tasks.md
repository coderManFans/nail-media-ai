# 任务（T01–T06）——全部完成（2026-12-19）

每个任务先写失败测试再实现；未执行的命令记 NOT_RUN。

## T01 标签 schema 增加 text
- 修改 `nail_media/model/tag_schema.py`：`TagsV2.text: str = ""`；`result()` 做规范化（去控制字符、合并空白、限 300 字）。
- 测试：`tests/test_tag_text.py::test_text_defaults_to_empty`、`::test_text_is_normalised`、`::test_text_is_truncated`
- 验收：AC-1/AC-3

## T02 本地 OCR 后端（替代 VLM 抄字）
- 新增 `nail_media/tool/vision/ocr.py`（macOS Vision；不可用时 `unavailable`）。
- `nail_media/tool/llm/ollama_client.py` **不加**文字提示词（实测 VLM 抄字漏抄 40%）。
- `nail_media/service/tagging/tag_pipeline.py` 增加 `_attach_text`，写入 `text`/`text_source`，
  OCR 异常不中断打标。
- 新增 `nail_media/service/tagging/ocr_backfill.py` 补历史素材。
- `pyproject.toml` 增加 `ocr` extra（pyobjc-framework-Vision/Quartz）。
- 测试：见 `traceability.json` 的 TAG-BR-003 列表
- 验收：AC-1/AC-2/AC-3

## T03 打标链路透传（不新增模型调用）
- `tag_pipeline.run` 已整体写入 payload，无需改；补测试固定"一次 analyze 调用同时返回标签+文字"。
- 测试：`tests/test_tag_text.py::test_tagging_stores_text_in_one_call`
- 验收：AC-2

## T04 采集访问链接（后端）
- `nail_media/repository/collection_provenance.py`：`source_url` 列幂等迁移 + `record(..., source_url=)`。
- `nail_media/tool/crawler/mediacrawler_import.py`：传入 `url`。
- `nail_media/service/collection/sessions.py`：新增 `access_url(task)`。
- `nail_media/task/collection_admin.py`：事件写入 `access_url`。
- `nail_media/api/routers/assets.py`：`/api/assets` 返回 `source_url`。
- 测试：`tests/test_collection_links.py`（5 例）
- 验收：AC-4/AC-5

## T05 界面
- `frontend/src/components/AssetDialog.vue`：显示"图片文字"与"来源链接"（新窗口打开，`rel=noopener`）。
- `frontend/src/views/Collection.vue`：执行详情显示"访问地址"。
- 测试：`frontend/tests/AssetDialog.spec.ts`（新增）、`Collection.spec.ts`（追加 1 例）
- 验收：AC-7

## T06 回填与验证
- `POST /api/jobs {"kind":"tags","limit":20,"force":true}` 回填存量素材。
- 记录真实运行结果到 `verification.md`。
- 验收：AC-6
