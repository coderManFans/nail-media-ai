# 任务（CHG-20261223-006）

## E13 素材列表筛选已批准成品（EDIT1-BR-013）
- [x] 前置：EDIT1-BR-008 工作台、EDIT1-BR-006 API 通过；规则 EDIT1-BR-013
- 文件：`nail_media/repository/asset_derivatives.py`、`nail_media/service/editing/editing_service.py`、`nail_media/api/routers/editing.py`、`tests/test_editing_approved_list.py`、`frontend/src/api/editing.ts`、`frontend/src/views/Media.vue`、`frontend/tests/Media.spec.ts`、`contracts/api.md`、`docs/EDITING.md`
- 验收：pytest 新用例 + 编辑域回归、vitest/vue-tsc/build、ui_validate、validate.py。
