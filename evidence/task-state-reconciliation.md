# TASK-BR-003：取消状态跨三处落点的对账

问题：取消/结束要写三个互不相干的落点——
`local-job.json`（后台作业）、`collection-tasks.sqlite3`（任务状态）、`task-runs.sqlite3`（运行历史）。
进程被强杀时可能只写成一处，于是出现"任务停着但运行历史还在跑"这类鬼状态。
此前只是"已知限制"，没有任何收敛代码。

实现：`nail_media/task/reconcile.py`

- `plan(root)` 只读计算修正方案；`apply(root)` 执行；`reconcile(root)` 先拿生产锁再执行。
- 收敛方向只朝"更安全"：取消意图优先；无存活进程的 running 记为 blocked（中断），
  **绝不自动改回 pending**，必须人工 reset 才能再跑。
- 幂等：第二次对账 `changed` 全为 0。
- 接入点：`collection_admin.run()` 与 `collection_scheduler.tick()` 在各自的
  `recover_exclusive()` 之后调用 `apply()`——恰好都在持有生产锁的区间内。

## 真实运行（本机 runtime，dry-run）

```
python -m nail_media.task.reconcile --dry-run --root runtime/media-library
→ {"alive": false, "cancel_requested": false,
   "fixes": {"task_cancel": [], "task_block": [], "run_cancel": []},
   "job": {"state": "failed", "pid": 11679, "kind": "collection"}}
```

真实库当前是一致的：作业进程 11679 已退出、状态 failed、没有卡在 running/cancelling 的任务或运行，
因此**不需要任何修正**。dry-run 本身在生产锁内执行，未触碰任何数据。

## 未做

- 对账不是事务：三个文件分属不同 SQLite，仍存在两次写入之间被杀的窗口，
  但下一次对账会收敛。要做到真正原子，需要把三处合并成一个库，属于数据迁移，未在本轮做。
- 只在拿到生产锁时对账；拿不到锁（另一 worker 在跑）时直接抛 `BlockingIOError`，不会误判中断。
