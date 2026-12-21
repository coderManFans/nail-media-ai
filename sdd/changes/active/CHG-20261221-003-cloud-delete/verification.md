# 验证证据

状态：PASS（工程验证已执行，2026-12-21）

## 工程验证（已执行）
| 命令 | 结果 |
|---|---|
| `.venv/bin/python -m pytest tests/test_cos_delete.py tests/test_cloud_delete.py -q` | 13 passed（删除工具+路由） |
| `.venv/bin/python -m pytest tests/test_cos_delete.py tests/test_cloud_delete.py tests/test_package_layout.py tests/test_cloud_router.py tests/test_cos_uploader.py -q` | 33 passed |
| `.venv/bin/python -m pytest -q`（全量） | 704 passed, 3 warnings |
| `.venv/bin/python -m pytest --collect-only -q > /tmp/sdd-nodes.txt` | 706 节点 |
| `python sdd/scripts/validate.py --collected /tmp/sdd-nodes.txt` | errors 0, warnings 35 |
| `cd frontend && npm test -- --run` | 6 files / 52 tests passed（含 3 项删除测试） |
| `cd frontend && npm run build` | 成功（chunk 体积警告为非阻断） |
| `python scripts/delete_from_cloud.py --mode explicit --key nails/a.jpg`（无 --confirm-authorized） | 拒绝执行，退出码 2 |
| 真实凭证 `--mode orphans --dry-run` | 云端列出 331 对象，孤儿 0，未删除任何对象 |
| 真实凭证 `--mode explicit --key nails/<真实>.jpg --key other/danger.txt --dry-run` | would_delete=1，越界 key 被 rejected，未删除 |

## 真实云端删除（未执行）
- 未执行任何真实删除。dry-run 已验证列举/差集/白名单/授权闸门。
- 真实删除需用户在有凭证环境显式 `--confirm-authorized` 或前端二次确认；不可逆，用户自行决定。
- 小程序端为静态清单 `utils/cloud_works.js`，删除云端对象后仍需改清单并重新提审发布，线上才会下架；本次未跨项目改写该文件（非目标）。

## 说明
- DEL-BR-001..004 规则状态为 pending_verification（工程验证通过，真实云端删除未验收）。
- 提交在独立分支 `feat/cos-upload`，未合并。
