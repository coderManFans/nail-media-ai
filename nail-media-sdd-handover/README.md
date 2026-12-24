# 美甲素材平台 SDD 本地研发交接规格
版本：草案 1.0｜基准提交：00543a53cb22399a4130867a86f5396028c99135

本包是增量规格提案，不是已实施代码。先解压到仓库外，阅读本文件及 AGENT_EXECUTION.md，再按现有 sdd/templates/change.md、sdd/cli.py 和 validator 的真实契约创建 Change Set。不得直接覆盖现有 sdd/config.json、index.json 或 AGENTS.md。本文档目录是交接目录，不冒充现有 validator 已支持的目录。

R01 → R02 → R03 → R04 串行验收；R02 的工具选型可提前调研但不得抢占 R01 修复。每阶段独立分支、PR、证据和审批。R04 仅规格准入，不授权真实采集。

先读 BASELINE.md、ROADMAP.md、governance/，再读各阶段九步规格。所有验收初始 NOT_RUN。现有业务不因重构改变；用户本地数据不得提交 Git。
