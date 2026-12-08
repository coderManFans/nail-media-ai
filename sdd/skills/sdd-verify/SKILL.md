---
name: sdd-verify
description: 收集真实验证证据
---
# 收集真实验证证据
先读取 AGENTS.md、sdd/workflows/development.md 及相关治理规范。
运行 pytest 和适用的前端构建，记录提交、命令、退出码、CI链接；未运行标 NOT_RUN，不虚构结果。

## CLI 操作
干净工作树且依赖已安装时，运行 python sdd/cli.py verify --output /tmp/sdd-evidence-unique。检查 evidence.json 和日志，并独立核实 CI；该命令不自动改变状态。

前端验收读取 UI 规范，运行 python sdd/scripts/ui_validate.py；检查业务字段映射、空值、状态和折叠诊断区。静态扫描不代替浏览器验收。
