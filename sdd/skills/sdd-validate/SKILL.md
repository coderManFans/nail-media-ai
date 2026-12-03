---
name: sdd-validate
description: 运行确定性规格校验
---
# 运行确定性规格校验
先读取 AGENTS.md、sdd/workflows/development.md 及相关治理规范。
运行 development.md 的结构及节点检查；修复错误，保留草案警告，不将结构通过解释为业务通过。

## CLI 操作
使用 python sdd/cli.py validate；完整检查先收集 pytest 节点，再传 --collected。python sdd/cli.py analyze 输出结构差距。
