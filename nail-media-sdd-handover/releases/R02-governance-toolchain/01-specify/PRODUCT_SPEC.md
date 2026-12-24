# 工程治理与工具链
优先级：P0
范围：建立可执行规范、实测基线和增量门禁。

业务目标：映射CQ规则到constitution/AGENTS/validator/skills，保留原规则；Ruff format/lint、pytest-cov、mypy分模块、版本固定；ESLint flat config、Vue/TS、Prettier、lockfile、npm ci；保存全量违规、覆盖率、复杂度、依赖审计和版本；保留原CI，新增增量检查、报告、hook、失败fixture；核实分支保护、批准阈值与债务期限。
非目标：未经批准的新业务、真实采集、技术栈替换、生产数据迁移。
继承 architecture/INVARIANTS.md 和现有领域规格；冲突先澄清。
