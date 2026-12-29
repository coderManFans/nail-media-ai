# 计划（CHG-20261224-001）

- `frontend/src/views/Media.vue`
  - 新增 `cloudDialogOpen = ref(false)` 状态；
  - 工具栏 `.toolbar-actions` 在 `mediaScope==='assets'` 时增加「云端操作」按钮，点击置 `cloudDialogOpen=true`；
  - 移除底部内联 `<CloudUpload>`，改为 `el-dialog`（`workspace-dialog`、`width="min(920px,92vw)"`、`append-to-body`、`destroy-on-close`）内渲染 `<CloudUpload/>`，弹框 body 设置 `max-height:72vh; overflow-y:auto`；
  - `cloud-bar`（勾选批量上传/删除）与表格行内单条操作保持不变。
- UI 验收清单（UI-001..005）：展示组件为 `el-dialog` + 现有 `CloudUpload`（descriptions/tag/alert/table）；字段映射不变；空/加载/错误状态沿用 CloudUpload 中文提示；无原始 JSON/日志例外区域，无新增 `/pre`、`JSON.stringify` 或对象插值。
- 测试：
  - `frontend/tests/Media.spec.ts` 新增「云端操作弹框」用例（默认不渲染面板、按钮打开弹框、关闭时不请求云端接口）；
  - `tests/test_editing_ui.py` 新增静态断言（`Media.vue` 不再内联 `<CloudUpload v-if=.../>` 在页面底部，存在「云端操作」按钮与 el-dialog 包裹）；
  - 文档：`docs/EDITING.md`、`sdd/specs/domains/media-editing/spec.md` 增加 EDIT1-BR-015。
- 回滚：仅前端模板改动，回退单文件即可。
