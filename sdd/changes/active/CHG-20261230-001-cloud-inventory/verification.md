# 验证 — CHG-20261230-001-cloud-inventory

## 自动化验证（已运行）
- 新增后端测试：`.venv/bin/python -m pytest tests/test_cloud_inventory.py tests/test_delete_non_finished_cloud.py -q` → 17 passed。
- 新增前端测试：`cd frontend && npx vitest run tests/CloudInventory.spec.ts` → 7 passed。
- 契约同步：`tests/test_package_layout.py`、`tests/test_editing_api.py`、`tests/test_editing_publication.py`、`tests/test_editing_regression.py`（OpenAPI 操作数 75→77）通过。
- 前端既有相关回归：`npx vitest run tests/CloudUpload.spec.ts tests/Editing.spec.ts tests/PlanEditor.spec.ts` → 44 passed。
- 全量后端、前端测试、前端构建、`sdd/scripts/ui_validate.py`、`sdd/scripts/validate.py --collected` 结果见 evidence/T07.md。

## 未执行 / 剩余风险
- T08 真实 COS 生产对账与删除：BLOCKED（缺生产 COS 凭证与负责人显式授权；仓库内仅允许 fake client 单测，禁止对真实桶自动执行）。
- 真实小程序端下架联动未在真机验证；仅验证删除后 `config/works-source.json` 与云端 `meta/works.json` 发布载荷（fake client）。
- 本地素材数量大时全量返回条目的性能未做压测（当前使用表格滚动与筛选；后续可加分页）。
