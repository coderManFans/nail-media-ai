# task-management
状态：DRAFT / 未完整审计
目标范围：任务CRUD、调度、有限重试、取消及加工隔离。
当前实现线索见索引；存在代码不等于验收通过。待补充稳定规则ID、验收场景、实际行为差异及验证证据。
## 目标规则（待批准）
- TASK-BR-001 网络异常有限重试，最多三次。
- TASK-BR-002 登录、授权、验证码、限流及未知异常阻塞。
- TASK-BR-003 取消后持久化状态，不自动重新执行。
  - 实现口径：`task/reconcile.py` 在持有生产锁时对账 `local-job.json` / `task_state` / `task_runs`；
    收敛方向只有"更安全"（cancelled 或 blocked），永不改回 pending；幂等；无锁时抛 `BlockingIOError`。
- TASK-BR-004 加工失败保留素材，独立重试不重新采集。
- TASK-BR-005 调度启停需授权，单工作者，停止不启动新任务。
- TASK-BR-006 执行记录含开始、结束、结果及诊断。
现有测试线索：test_collection_lifecycle.py；尚未核实通过。规则003至005存在待实现或待核实差距。

- TASK-BR-007 正在运行的任务不得直接重置；确认工作者退出且持有独占生产锁后，才可标记中断为 blocked；显式重置后方可重新执行。旧租约恢复入口仍待统一。
