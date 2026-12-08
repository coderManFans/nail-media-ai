# AI 开发入口
先读 sdd/governance/constitution.md、sdd/governance/testing-policy.md、sdd/config.json、sdd/specs/index.json。按索引读取相关领域规格及代码。
每项行为变更先建立 Change Set，绑定基线和治理版本，明确验收条件、影响范围及测试，再实现。使用独立分支和 PR；不得未经审核合并。禁止将未运行测试写为通过。完成时记录 commit、命令、结果、剩余风险；批准后收敛规格并归档。初始化期间已有代码不视为已验收。

执行流程见 sdd/workflows/development.md；按需读取 sdd/skills/*/SKILL.md。提交前运行 python sdd/scripts/validate.py，CI 校验测试节点。结构通过不代表业务验收通过。

涉及前端、API 展示契约或业务数据展示时，必须先读 sdd/governance/ui-standards.md，并逐项执行 UI 验收清单。禁止默认展示原始 JSON 或未格式化业务日志。
