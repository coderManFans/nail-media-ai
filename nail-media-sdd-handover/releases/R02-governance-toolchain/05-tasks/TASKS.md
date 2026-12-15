# 任务依赖
| ID | 任务 | 前置 | 交付 | 状态 |
|---|---|---|---|---|
| T01 | 治理规格归并 | R01 | 映射CQ规则到constitution/AGENTS/validator/skills，保留原规则 | TODO |
| T02 | 后端工具 | T01 | Ruff format/lint、pytest-cov、mypy分模块、版本固定 | TODO |
| T03 | 前端工具 | T01 | ESLint flat config、Vue/TS、Prettier、lockfile、npm ci | TODO |
| T04 | 基线采集 | T02,T03 | 保存全量违规、覆盖率、复杂度、依赖审计和版本 | TODO |
| T05 | CI与pre-commit | T04 | 保留原CI，新增增量检查、报告、hook、失败fixture | TODO |
| T06 | 治理验收 | T05 | 核实分支保护、批准阈值与债务期限 | TODO |
