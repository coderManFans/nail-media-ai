# 计划：去除图片文字（CHG-20261223-005）

- 新增 `nail_media/tool/media/editing/text_removal.py`（`text_removal`，cpu，60s，最多一次）。
- 复用 `nail_media/tool/vision/ocr.py::text_boxes` 与 OpenCV Telea 修复；与 `watermark_removal` 独立工具，
  避免改变去水印的保守自动策略。
- 注册表/契约 schema/能力接口同步；前端 `RecipeEditor` 增加「去除文字」步骤与中文参数/说明；
  `TOOL_LABELS` 增补；不可用原因阻止添加。
- 测试：`tests/test_editing_text_removal.py` + 更新既有 9 工具基线为 10 + 全量回归与前端构建。
- 证据：`evidence/E12.md`（红灯/绿灯、真实素材 smoke、人工观感 BLOCKED、风险）。
