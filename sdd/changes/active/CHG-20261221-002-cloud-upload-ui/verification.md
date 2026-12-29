# 验证证据

## 工程验证（已执行，2026-12-21）

| 命令 | 结果 |
|---|---|
| `.venv/bin/python -m pytest tests/test_cloud_router.py -q` | 7 passed |
| `.venv/bin/python -m pytest -q`（全量） | 692 passed, 3 warnings |
| `python sdd/scripts/validate.py` | errors 0（rules 已注册到 asset-management spec，trace=pending_verification；前端静态契约用 Python 节点覆盖，前端行为另由 vitest 覆盖） |
| `cd frontend && npm test` | 6 files, 49 passed（含 CloudUpload.spec.ts 4 项） |
| `cd frontend && npm run build` | 成功（vue-tsc 通过，dist 更新；仅有既有 chunk>500kB 警告） |

契约更新：`tests/test_package_layout.py` 的 HTTP 操作数 41→43（新增 status/upload 2 操作），
`ALLOWED_EDGES` 新增 `("api","tool")`（cloud 路由复用 tool/cloud 上传器），均注明 CHG-20261221-002 理由。

## 待执行（阻塞：云环境未开通、无凭证）

- T7 真实上传 1 张图到云开发环境，确认小程序端可见。

## 说明
- 本变更不执行任何真实云上传，不声明云端行为已验收。
- 规则状态为 pending_verification，未标记 verified。
