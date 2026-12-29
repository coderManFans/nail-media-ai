# 计划（CHG-20261223-007）

- `useWorkspace.ts`：新增 `viewMode: 'list' | 'cards'`（默认 list，带 localStorage 记忆与 try/catch 容错）。
- `Media.vue`：修复 gallery 的 `v-else` 为显式 `v-if`；按 `(page, mediaScope, viewMode)` 互斥渲染
  原始素材表格/卡片、加工成品表格/卡片、智能检索卡片；工具栏加切换按钮；卡片模式隐藏云端批量勾选条；
  加工成品卡片视图增加空状态。
- `tests/test_editing_ui.py`：新增静态 UI 断言；`frontend/tests/Media.spec.ts`：新增互斥与切换用例。
- 文档：`docs/EDITING.md` 7.1 补充列表/卡片切换说明；证据 `evidence/E14.md`。
