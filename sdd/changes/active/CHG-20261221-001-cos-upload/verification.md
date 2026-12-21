# 验证证据

## 工程验证（已执行，2026-12-21）

| 命令 | 结果 |
|---|---|
| `.venv/bin/python -m pytest tests/test_cos_manifest.py tests/test_cos_uploader.py -q` | 11 passed |
| 真实 catalog 导出 `load_manifest_rows(...)` | 345 行，与 success 合格数一致 |
| `.venv/bin/python -m pytest -q`（全量） | 674 passed, 11 failed（均为本 Change Set 缺 traceability.json 所致，补齐后复测见下） |

## 待执行（阻塞：云环境未开通、无凭证）

- T6 真实上传 1 张图到云开发环境，确认 `x-cos-meta-fileid` 元数据写入且小程序端可见。
- T7 小程序端接入 cloud fileID 显示真图。

## 说明
- 本变更未执行任何真实云上传，不声明云端行为已验收。
- 规则状态为 draft，未标记 verified。
