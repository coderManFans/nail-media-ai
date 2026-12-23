# 任务（CHG-20261223-004，顺序执行）

## E10 去水印工具（EDIT1-BR-010）
- [x] 前置：EDIT1-BR-003 工具协议 通过；规则 EDIT1-BR-010
- 文件：`nail_media/tool/vision/ocr.py`、`nail_media/tool/media/editing/watermark.py`、`nail_media/service/editing/tool_registry.py`、`nail_media/model/editing_schema.py`、契约 `contracts/recipe.schema.json`、`tests/test_editing_extra_tools.py`、`frontend/src/components/editing/RecipeEditor.vue`、`frontend/src/composables/useEditing.ts`、`docs/EDITING.md`
- 验收：`pytest -q tests/test_editing_extra_tools.py`；证据 `evidence/E10.md`。
- 完成条件：真实 OCR 框 + 修复 + 失败/跳过语义；人工修复观感 BLOCKED 需人工。

## E11 背景虚化工具（EDIT1-BR-011）
- [x] 前置：E10 通过；规则 EDIT1-BR-011
- 文件：`nail_media/tool/vision/foreground.py`、`nail_media/tool/media/editing/background_blur.py`、注册表/前端/文档/测试同上
- 验收：`pytest -q tests/test_editing_extra_tools.py` 与全量回归；证据 `evidence/E11.md`。
- 完成条件：真实 Vision 遮罩烟测 + 合成蒙版断言；人工观感 BLOCKED 需人工。
