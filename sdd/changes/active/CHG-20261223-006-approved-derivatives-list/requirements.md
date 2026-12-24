# 需求：素材列表筛选查看已批准加工成品（EDIT1-BR-013）

来源：用户 2026-12-23 确认方案 A：仅把已批准成品在素材列表中可筛选查看（本地展示，不发布云端）。

## 范围与边界

- 素材管理工具栏新增「素材范围」筛选：原始素材（默认）/ 加工成品（仅在素材加工功能开启时显示）。
- 加工成品视图只列 `review_status=APPROVED` 的成品，只读；`PENDING`/`REJECTED` 不在该视图出现。
- 列表字段：成品缩略图、版本与类型（精修/超分/裁剪/预览）、来源原图缩略图、处理方案名称、成品尺寸、审核时间、发布状态（未发布/发布中/已发布等，来自 publication 记录）、操作「对比」（弹窗并排原图/成品）。
- 分页（limit 24）、空状态、加载、错误中文提示；不展示原始 JSON/技术日志；不复制文件到 images/，不新增 crawler_assets，不改小程序作品 ID，不发布 COS。
- 接口：`GET /api/editing/derivatives?review_status=APPROVED&source_sha=&limit=&offset=`，只读；
  功能关闭时 503 FEATURE_DISABLED（除 capabilities 外既有约定）；非法状态 422；返回分页结构与发布状态。
- 既有原始素材视图、云端上传/删除、交互与发布/删除保护逻辑不变；加工成品视图不提供云端上传/删除按钮。

## 验收条件

1. 后端列表默认只返回 APPROVED，含 recipe_name 与 publication_status，可按 review_status/source_sha 过滤，分页与非法参数校验正确；
2. 功能关闭时 503；接口只读（GET），不产生副作用；
3. 素材管理可出现「素材范围」筛选，切到加工成品后加载已批准列表并展示结构化中文信息、空/加载/错误状态；
4. 点「对比」打开原图/成品并排对比弹窗；
5. 原始素材视图与现有批量云端操作不受影响；
6. 前端 vitest、build、vue-tsc 与 pytest、ui_validate、validate 均通过并记录证据。
