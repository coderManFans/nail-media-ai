# 验证证据
基线 commit 32b98953ba29ec01b9c52b12f590182f13f2687c：GitHub Actions run 46846421518，python -m pytest -v，退出码1，111 passed / 1 failed。失败 test_task_store.py::test_interrupted 旧断言允许重置 running，与目标安全规则冲突。
本次调整测试以验证拒绝重置、独占恢复、显式重置及幂等；新提交结果待 CI。未修改生产代码。前端及真实采集 NOT_RUN。

RED: commit 4f86383b45a471866e5dab022b37fd7b52e1140c, CI 47058194019: 138 passed, 1 failed (test_expired_lease_never_reclaims_running), frontend success. GREEN patch pending CI. Manual entry lock ownership and cancellation still open.

## CI evidence
Commit `782292dd3409968a9dbe83e6233d6748ac3d9d3c`: PR run 47268431180 and push run 47268425268 completed successfully (Python tests, validator, frontend build). Exact test count not independently extracted. New process-boundary test pending CI. Live collection and browser acceptance NOT_RUN. Full rule verification remains pending.
