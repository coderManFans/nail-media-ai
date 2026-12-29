# 计划

1. `nail_media/service/editing/collage_split.py`：自动分隔带检测、手动行列切分、白边裁切、临时预览计划存储与安全读取。
2. 核对入库：校验 `confirm_reviewed`、所选序号、plan 来源与原图 SHA；持生产锁在事务内写入 `images/` 与 `crawler_assets`；同 sha 幂等复用，失败清理新文件。
3. `nail_media/api/routers/editing.py`：新增 `POST /api/editing/splits/preview`、`GET /api/editing/splits/{plan_id}/tiles/{index}/image`、`POST /api/editing/splits/{plan_id}/commit`；沿用 `check_write`、功能开关与错误码映射。
4. 前端：`CollageSplit.vue` 弹窗（方式/行列/裁白边/预览/切图核对勾选/确认入库/结果清单）；`editing.ts` 客户端；`Editing.vue` 工作台入口。
5. 测试：`tests/test_editing_collage_split.py` 后端 + `frontend/tests/CollageSplit.spec.ts` 前端；更新 HTTP 契约操作数。
6. SDD 规则 `EDIT1-BR-016`、变更集、索引与证据。
