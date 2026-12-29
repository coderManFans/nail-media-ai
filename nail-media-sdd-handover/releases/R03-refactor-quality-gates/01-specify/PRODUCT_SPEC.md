# 分层重构与质量门禁
优先级：P1
范围：保持行为的渐进式重构，先样板再推广。

业务目标：API快照、SQLite结构、导入依赖、状态机与事务测试；task_store/task_runs/scheduler/jobs拆分应用与存储，锁和取消回归；渠道端口、来源事务、文件完整性、去重/聚类；模型端口、候选服务、人工确认事务、推荐更新；查询与向量适配、元数据白名单、同步边界；Review/AssetDialog/useWorkspace拆分typed API与组件，Vitest/Playwright；债务归零或批准例外，覆盖率阈值、依赖审计、架构测试；更新领域规格、治理、基线、证据及回滚说明。
非目标：未经批准的新业务、真实采集、技术栈替换、生产数据迁移。
继承 architecture/INVARIANTS.md 和现有领域规格；冲突先澄清。
