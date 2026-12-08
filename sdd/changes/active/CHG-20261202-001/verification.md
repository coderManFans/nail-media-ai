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
