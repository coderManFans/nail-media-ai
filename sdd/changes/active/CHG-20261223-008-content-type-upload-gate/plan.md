# 计划

1. `nail_media/tool/llm/ollama_client.py`
   - 新增 `CONTENT_RULES`，在提示词中先判断 content_type 并列举制作过程线索。
   - 输出 schema 属性顺序把 `content_type`/`description`/`visual_evidence` 前置，强制模型先看内容类型与视觉证据。
   - 新增 `verify_process` / `PROCESS_VERIFY_PROMPT`：对 finished 做聚焦二次复核。
2. `nail_media/model/tag_schema.py`
   - 增加 `process_cues`、`resolve_content_type`、`apply_content_correction`（否定分句不计入）。
   - `TagsV2.result()` 对描述/视觉证据/文字命中的 finished 纠正为 process 并保留复核信息；`apply_content_correction(force=True)` 支持复核降级。
3. `nail_media/service/tagging/tag_pipeline.py`
   - finished 后调用二次复核（只降级）；复核异常置 review 并记录 `process_verification_unavailable`，不阻断主打标。
   - OCR 后应用文字纠偏；新增 `shas` 过滤与 CLI `--sha` 支持定向重打标。
4. `nail_media/service/cloud/export_manifest.py`
   - `qualify_image` 增加 `content_type == "finished"` 硬门槛。
5. `nail_media/service/cloud/works_manifest.py` + `scripts/publish_works.py`
   - `load_finished_shas`（v2 成功标签 + 人工标签优先）、`filter_finished_works`；发布前过滤并报告剔除数量。
6. 测试 `tests/test_content_type_and_upload_gate.py` + 既有测试夹具补齐 content_type=finished。
