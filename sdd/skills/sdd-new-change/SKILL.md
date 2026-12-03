---
name: sdd-new-change
description: 创建结构化变更集
---
# 创建结构化变更集
先读取 AGENTS.md、sdd/workflows/development.md 及相关治理规范。
读取 config、索引和模板；确认范围、基线及规则，创建 change.json、plan.md、tasks.md、acceptance.feature、traceability.json、verification.md。初始 proposed/NOT_RUN。

## CLI 操作
使用 python sdd/cli.py new-change --id <ID> --title <TITLE> --domain <DOMAIN>，已有规则可重复传 --rule。新增规则先明确规格增量；生成文件仅为草案。
