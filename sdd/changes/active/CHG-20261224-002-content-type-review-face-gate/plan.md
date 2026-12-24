# 计划

1. `nail_media/tool/vision/face.py`：macOS Vision `VNDetectFaceRectanglesRequest` 适配器（离线、unavailable 明确回报）。
2. `nail_media/model/tag_schema.py` / `nail_media/tool/llm/ollama_client.py`：`has_face` 字段 + 人脸判定提示词 + schema 优先输出 content_type/has_face；`recommendation_eligible` 排除 has_face。
3. `nail_media/service/tagging/tag_pipeline.py`：打标时人脸检测写入 `has_face`/`has_face_source`；新增 `face_backfill.py` 回填历史标签（不动人工标签）。
4. `nail_media/service/cloud/export_manifest.py` / `works_manifest.py`：`qualify_image` 排除 has_face；合并 manual_tags（人工优先）；排除删除标记素材。
5. `nail_media/api/routers/content_type_review.py`：`GET /api/content-type-review/queue` 与 `POST /api/content-type-review/{sha}/review`；识别依据含 text/text_source；写 manual_tags 并 refresh_manual。
6. `nail_media/api/routers/review.py`：人工标签输入容忍只读元数据并保留 text_source。
7. 前端：`ContentTypeReview.vue` + `contentTypeReview.ts` + `Recognition.vue` 新页签；`labels.ts` 文案；`CloudUpload.vue` 合格图口径说明。
8. 历史数据：对真实库回填 has_face（420 条中 16 条含人脸）。
