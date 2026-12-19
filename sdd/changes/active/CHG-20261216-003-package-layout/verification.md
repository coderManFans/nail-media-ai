# 验证记录（2026-12-16）
- 结构：7 个顶层包；根目录仅 `__init__.py`、`__main__.py`；83 个模块全部可导入。
- 契约：`create_app().openapi()` 与 `evidence/r01/openapi-snapshot.json` 的 paths/components **完全一致**（30 path / 35 操作）。
- 测试：`python -m pytest -q` → 286 passed（含新增 6 个结构测试）。
- 治理：`python sdd/scripts/validate.py` → errors 0。
- 兼容：`uvicorn nail_media.api:app` 仍可用（`api/__init__.py` 再导出）。
- 未验证：远端 CI（仓库当前未使用 CI）；前端未改动。

## 追加：api 层拆分（同变更集）
- `application.py` 467 行 → 组合根 33 行 + `context.py` 62 行 + `schemas.py` 60 行 + 6 个路由模块。
- 契约核对：`create_app().openapi()` 的 `info`/`paths`/`components` 与 R01 快照**逐字节一致**，35 个操作无增删。
- 新增结构测试 `test_api_routes_are_split_into_router_modules`（6 个 router 均需 register + 操作数=35）。
- 测试：`python -m pytest -q` → 293 passed；`validate.py` → errors 0。
- 测试调整：`tests/test_lifecycle_api.py` 的 monkeypatch 目标从 `api.Jobs/api.SchedulerJobs/api.collection_admin`
  改为其真实归属模块（`task.local_jobs` / `task.scheduler_jobs` / `task.collection_admin`），避免依赖转发别名。
