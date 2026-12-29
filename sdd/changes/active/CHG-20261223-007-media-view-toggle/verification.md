# 验证证据

状态：局部验证通过（E14 PASS（局部）），人工界面验收待负责人确认

| 步骤 | 规则 | 状态 | 证据 |
|---|---|---|---|
| E14 素材列表视图切换 | EDIT1-BR-014 | PASS（局部） | `evidence/E14.md` |

- `pytest -q tests/test_editing_ui.py::test_material_list_has_list_card_view_toggle_and_mutually_exclusive_views`：passed
- `npx vitest run`：7 files / 89 passed（追加按钮位置调整后 +1 用例）；`vue-tsc --noEmit` 与 `npm run build` 通过
- `sdd/scripts/ui_validate.py`：0 findings；`validate.py --collected`：errors 0
- 人工浏览器验收：NOT_DONE（待负责人刷新页面点击切换确认观感）
