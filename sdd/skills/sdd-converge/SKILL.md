---
name: sdd-converge
description: 收敛规格及归档
---
# 收敛规格及归档
先读取 AGENTS.md、sdd/workflows/development.md 及相关治理规范。
仅在用户批准及必要验证通过后更新长期规格，记录合并提交并归档；不得自动合并。

## CLI 操作
运行 python sdd/cli.py archive --id <ID> 查看阻塞原因；当前命令只读，始终需要人工审核证据。归档通过独立 PR，不自动移动文件。
