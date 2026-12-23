# 计划：素材列表筛选已批准加工成品（CHG-20261223-006）

- 后端：`AssetDerivatives.list_by_review`（按审核状态/原图缩略过滤 + 关联 recipe 名称 + 分页），
  `EditingService.list_approved_derivatives` 附带 publication_status，路由 `GET /api/editing/derivatives`。
- 前端：`api/editing.ts` 增加 `listApprovedDerivatives` 与 recipe_name 字段；`Media.vue` 在素材管理工具栏
  增加「素材范围」筛选（仅 capabilities.enabled 时显示加工成品选项）；加工成品只读表格 + 对比弹窗
  （复用 CompareViewer），隐藏原素材批量云端操作栏，分页/加载/空/错误状态齐全。
- 文档/契约：`contracts/api.md`、`docs/EDITING.md`；测试：`tests/test_editing_approved_list.py`、
  `frontend/tests/Media.spec.ts`，既有 OpenAPI 基线更新（新增 1 个操作）。
