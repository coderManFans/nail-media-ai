# 任务（CHG-20261223-005）

## E12 去除图片文字工具（EDIT1-BR-012）
- [x] 前置：EDIT1-BR-003 工具协议通过；规则 EDIT1-BR-012
- 文件：`nail_media/tool/media/editing/text_removal.py`、`nail_media/service/editing/tool_registry.py`、`nail_media/model/editing_schema.py`、`contracts/recipe.schema.json`、`tests/test_editing_text_removal.py`、`frontend/src/components/editing/RecipeEditor.vue`、`frontend/src/composables/useEditing.ts`、`docs/EDITING.md`
- 验收：`pytest -q tests/test_editing_text_removal.py` 与全量回归、vitest/build、validate。
- 完成条件：真实 OCR 烟测与失败/跳过语义；人工观感 BLOCKED。
