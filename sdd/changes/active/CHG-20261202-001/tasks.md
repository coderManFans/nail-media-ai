# 实施任务
- [x] 读取基线 CI 日志并定位失败
- [x] 定义 TASK-BR-007 及回归测试
- [ ] 确认修复后的全量 CI
- [x] 审核所有采集入口的锁协议（2026-12-19：tags/index/review/recommend 漏持锁已修，全部入口支持 --lock-fd，`tests/test_lock_protocol.py`）
- [x] 持久化取消状态并补重启测试（2026-12-19：`local-job.json` 记 cancel_requested/终态，`tests/test_cancel_persistence.py`；跨库原子性仍为已知限制）
- [x] 调度启停与 API 权限测试（2026-12-19：`tests/test_scheduler_api_permissions.py` + 既有 stop gate/单工作者用例）
- [x] 加工独立恢复及断点测试（2026-12-19：`tests/test_processing_resume_assets.py`，失败保留素材、恢复不重新采集、只重跑失败阶段）
- [ ] 前端构建及验收
- [ ] 规格收敛与基线批准
