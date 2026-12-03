# SDD 工程资产
统一入口为根目录 AGENTS.md。治理规则在 governance/，长期规格在 specs/，增量需求在 changes/，工具配置为 config.json，模板在 templates/。JSON 中的文件路径相对于仓库根目录；代码和测试仍位于原目录。历史基线 SHA 不变。后续 scripts、skills、workflows 按需创建。

## CLI
从仓库根运行：
- python sdd/cli.py status
- python sdd/cli.py validate
- python sdd/cli.py analyze
- python sdd/cli.py new-change --id CHG-20261203-099 --title "需求名称" --domain collection
新变更默认 proposed/NOT_RUN，验收占位必须人工补充。analyze 仅报告结构差距，不推断业务语义。verify/archive 暂不自动化。
