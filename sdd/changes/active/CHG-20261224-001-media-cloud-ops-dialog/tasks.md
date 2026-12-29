# 任务（CHG-20261224-001）

## E15 素材列表云端操作弹框（EDIT1-BR-015）
- [x] 规则 EDIT1-BR-015 注册到 `sdd/specs/domains/media-editing/spec.md`
- [x] 失败测试先行：`frontend/tests/Media.spec.ts` 弹框用例 + `tests/test_editing_ui.py` 静态断言
- [x] 实现：`frontend/src/views/Media.vue` 工具栏「云端操作」按钮 + `el-dialog` 承载 `CloudUpload`
- [x] 文档：`docs/EDITING.md` 7.1 补充云端操作弹框说明
- [x] 验证：vitest / vue-tsc / build / pytest / ui_validate / validate
