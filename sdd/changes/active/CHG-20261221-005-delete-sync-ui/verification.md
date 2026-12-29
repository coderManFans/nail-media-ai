# 验证证据

状态：PASS（工程验证已执行，2026-12-21）

## 工程验证（已执行）
| 命令 | 结果 |
|---|---|
| `.venv/bin/python -m pytest tests/test_cloud_delete_sync.py -q` | 6 passed |
| `.venv/bin/python -m pytest -q`（全量） | 718 passed, 3 warnings |
| `.venv/bin/python -m pytest --collect-only -q > /tmp/sdd-nodes-005.txt` | 720 节点 |
| `python sdd/scripts/validate.py --collected /tmp/sdd-nodes-005.txt` | errors 0 |
| `cd frontend && npm test -- --run` | 6 files / 54 tests passed（新增 2 项联动测试） |
| `cd frontend && npm run build` | 成功（2.57s） |
| API 层真实 dry-run（带凭证）`POST /api/cloud/delete {keys:[nails/<真实sha>.jpg], dry_run:true, sync_manifest:true}` | HTTP 200 / would_delete=1 / manifest_sync={dry_run:true, would_remove_works:1, remaining_works:330} |
| 上述 dry-run 前后 `shasum config/works-source.json` | 55893316897fbf3... 前后一致（未写源清单） |
| 上述 dry-run 前后 `curl /meta/works.json` | HTTP 200 / 197803 bytes（未写云端） |

## 真实删除/发布（未执行）
- 未执行真实云端删除与真实 works.json 发布（不可逆，需用户显式授权）。
- 真实删除路径由 CLI `delete_from_cloud.py --sync-manifest` 的既有真实 dry-run 验证（CHG-004）与本次 API 参数传递测试共同守护。
- 前端真实删除经 ElMessageBox 二次确认 + 后端 check_write + confirm_authorized 三重闸门。

## 说明
- 规则 SYNC-BR-001..004 状态 pending_verification（工程验证通过，真实删除/发布未验收）。
- 工作台提交在独立分支 feat/cos-upload，未合并。
- 默认 sync_manifest=true（前端勾选默认开），用户可取消勾选以只删云端对象、不下架作品。
