# 任务依赖
| ID | 任务 | 前置 | 交付 | 状态 |
|---|---|---|---|---|
| T01 | 契约与架构测试 | R02 | API快照、SQLite结构、导入依赖、状态机与事务测试 | TODO |
| T02 | 任务样板 | T01 | task_store/task_runs/scheduler/jobs拆分应用与存储，锁和取消回归 | TODO |
| T03 | 采集素材 | T02 | 渠道端口、来源事务、文件完整性、去重/聚类 | TODO |
| T04 | 标签复核 | T02 | 模型端口、候选服务、人工确认事务、推荐更新 | TODO |
| T05 | 检索归档 | T03,T04 | 查询与向量适配、元数据白名单、同步边界 | TODO |
| T06 | 前端拆分 | T04 | Review/AssetDialog/useWorkspace拆分typed API与组件，Vitest/Playwright | TODO |
| T07 | 全量门禁 | T05,T06 | 债务归零或批准例外，覆盖率阈值、依赖审计、架构测试 | TODO |
| T08 | 收敛归档 | T07 | 更新领域规格、治理、基线、证据及回滚说明 | TODO |
