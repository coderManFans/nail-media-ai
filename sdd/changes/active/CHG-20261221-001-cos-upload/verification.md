# 验证证据

## 工程验证（已执行，2026-12-21）

| 命令 | 结果 |
|---|---|
| `.venv/bin/python -m pytest tests/test_cos_manifest.py tests/test_cos_uploader.py -q` | 11 passed |
| 真实 catalog 导出 `load_manifest_rows(...)` | 345 行，与 success 合格数一致 |
| `python sdd/scripts/validate.py` | errors 0（rules 已注册到 asset-management spec，trace=status pending_verification） |
| `python scripts/upload_to_cloud.py --dry-run --limit 3` | 输出 3 个目标 key，未读凭证未联网 |
| `python scripts/upload_to_cloud.py --limit 1`（无 --confirm-authorized） | 拒绝执行，退出码 2 |
| `.venv/bin/python -m pytest -q`（全量） | 685 passed, 3 warnings |

提交：`aedb7ac`（模块+SDD）、`5117f7b`（CLI 入口），均在独立分支 `feat/cos-upload`，未合并。

## 待执行（阻塞：云环境未开通、无凭证）

- T6 真实上传 1 张图到云开发环境，确认 `x-cos-meta-fileid` 元数据写入且小程序端可见。
- T7 小程序端接入 cloud fileID 显示真图。

## 说明
- 本变更未执行任何真实云上传，不声明云端行为已验收。
- 规则状态为 draft，未标记 verified。
