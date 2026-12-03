# AI 开发入口
先读 sdd/governance/constitution.md、sdd/governance/testing-policy.md、sdd/config.json、sdd/specs/index.json。按索引读取相关领域规格及代码。
每项行为变更先建立 Change Set，绑定基线和治理版本，明确验收条件、影响范围及测试，再实现。使用独立分支和 PR；不得未经审核合并。禁止将未运行测试写为通过。完成时记录 commit、命令、结果、剩余风险；批准后收敛规格并归档。初始化期间已有代码不视为已验收。
