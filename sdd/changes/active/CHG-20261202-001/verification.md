# 验证证据
基线 commit 32b98953ba29ec01b9c52b12f590182f13f2687c：GitHub Actions run 46846421518，python -m pytest -v，退出码1，111 passed / 1 failed。失败 test_task_store.py::test_interrupted 旧断言允许重置 running，与目标安全规则冲突。
本次调整测试以验证拒绝重置、独占恢复、显式重置及幂等；新提交结果待 CI。未修改生产代码。前端及真实采集 NOT_RUN。

RED: commit 4f86383b45a471866e5dab022b37fd7b52e1140c, CI 47058194019: 138 passed, 1 failed (test_expired_lease_never_reclaims_running), frontend success. GREEN patch pending CI. Manual entry lock ownership and cancellation still open.

## CI evidence
Commit `782292dd3409968a9dbe83e6233d6748ac3d9d3c`: PR run 47268431180 and push run 47268425268 completed successfully (Python tests, validator, frontend build). Exact test count not independently extracted. New process-boundary test pending CI. Live collection and browser acceptance NOT_RUN. Full rule verification remains pending.

## Final review checkpoint
Commit 78f293a36da864255a0db04c6e0fef09548e4cc6: PR CI 47281295986 and push CI 47281290814 success, including real inherited-lock process test. Review found finish/cancel race (conditional update added) and resume order/limit mismatch (checkpoint order and original limit cap restored, regression test added). New CI pending. Remaining risks: cross-database cancellation atomicity, complete scheduler subprocess lifecycle and browser/live collection acceptance not verified. No release approval or verified baseline yet.

CI 47981200932 and 47981195223 succeeded for 4f9f7b078237e65803db4d8ee9efb8baf8de9790. Added deterministic cancellation race regression and offline real scheduler process start/stop test; new CI pending. Cross-database atomicity remains a limitation; no live collection or browser acceptance claimed.

## Release candidate decision
Evidence commit b837ddbe1c0e378b5692bda808067812a3e86661: PR CI 47989279194 and push CI 47989271962 both successful. Python suite, SDD validator and frontend build passed; exact test count not extracted. Offline scheduler subprocess and cancellation race tests passed. Six rules have automated evidence; TASK-BR-003 remains partial because cancellation across separate SQLite databases is not atomic on abrupt interruption. For this local single-worker release candidate the residual risk is proposed for explicit acceptance, not silently waived. Browser acceptance and live collection remain NOT_RUN. Change remains verifying; do not archive as fully verified. Human approval required before merge. Follow-up: consolidate cancellation transaction/reconciliation and fault-injection tests.

## 2026-12-19 补证（B 组欠账）

| 项 | 命令 | 结果 |
|---|---|---|
| 全量测试 | `python -m pytest -q` | 597 passed, 3 warnings（warning 来自显式测试旧 recover 弃用） |
| 锁协议 | `python -m pytest -q tests/test_lock_protocol.py` | 13 passed（含真实子进程传 fd） |
| 取消持久化 | `python -m pytest -q tests/test_cancel_persistence.py` | 4 passed |
| 调度权限 | `python -m pytest -q tests/test_scheduler_api_permissions.py` | 3 passed |
| 加工恢复 | `python -m pytest -q tests/test_processing_resume_assets.py` | 2 passed |
| 租约恢复统一 | `python -m pytest -q tests/test_lease_recovery.py` | 4 passed |
| SDD 校验 | `python sdd/scripts/validate.py --collected` | errors 0 |
| 真实作业 | `POST /api/jobs {"kind":"tags","limit":1}`（真实库） | state success / exit 0，日志 processed 0 |

本轮代码变更：

1. `nail_media/task/local_jobs.py`：取消意图与终态写入 `local-job.json`（原来只有采集任务写 cancel_requested，
   重启后会把已取消的作业显示成"已结束/成功"）；所有作业类型都继承生产锁
   （原来 tags/index/review/recommend 四类裸跑）。
2. `tag_pipeline` / `tag_review` / `recommendation` / `visual_search` / `ocr_backfill` CLI 支持 `--lock-fd`
   并在 CLI 入口取得生产锁。
3. `TaskStore.recover()` 标记弃用并发 DeprecationWarning，永不恢复任务；唯一恢复入口是
   `recover_exclusive()`（需持锁）。

仍为已知限制（不写通过）：

- TASK-BR-003 跨独立 SQLite（task_state / task_runs / local-job.json）的取消不是原子事务，
  进程被强杀时三者可能短暂不一致；本轮只保证"取消意图落盘 + 重启不误报成功"。
- 前端构建与浏览器验收：本轮未跑前端（仅后端改动），记为 NOT_RUN。
- 远端 CI 仍未确认（本地全绿）。
