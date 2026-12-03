---
name: sdd-implement
description: 按批准规格实施
---
# 按批准规格实施
先读取 AGENTS.md、sdd/workflows/development.md 及相关治理规范。
确认批准及分支，按任务先写失败测试，再修改最小范围代码，记录差距。

## CLI 操作
先运行 python sdd/cli.py status 和 validate；只实施用户已批准的变更，禁止把草案当批准。
