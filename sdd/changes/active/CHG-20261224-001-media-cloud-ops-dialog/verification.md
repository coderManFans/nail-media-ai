# 验证证据

状态：局部验证通过（E15 PASS（局部）），人工界面验收待负责人确认

| 步骤 | 规则 | 状态 | 证据 |
|---|---|---|---|
| E15 云端操作弹框 | EDIT1-BR-015 | PASS（局部） | `evidence/E15.md` |

- 红：`npx vitest run tests/Media.spec.ts` → 2 failed / 14 passed（新增弹框用例失败于「底部仍内联 .cloud-upload」）
- 绿：`npx vitest run` → 7 files / 91 passed；`npx vue-tsc --noEmit` 0 error；`npm run build` 成功
- `pytest -q tests/test_editing_ui.py tests/test_cloud_router.py tests/test_cloud_delete.py tests/test_cloud_delete_sync.py tests/test_asset_cloud_actions.py tests/test_workbench_permanent_delete.py` → 59 passed
- 全量 `pytest -q` → 8 failed / 1033 passed（失败项为既有未提交工作区改动导致：API 操作数 65≠64、发布脚本、local_purge 等，与本次前端模板改动无关；`test_editing_baseline` 已随 EDIT1-BR-015 更新通过）
- `python sdd/scripts/ui_validate.py` → 0 findings；`python sdd/scripts/validate.py --collected` → errors 0
- 人工浏览器验收：NOT_DONE（待负责人刷新素材管理页点击「云端操作」确认观感）
