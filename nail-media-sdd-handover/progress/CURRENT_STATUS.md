# 当前状态
> 状态从属声明：本目录为项目级进度仪表，验收判据以 `sdd/changes/**` 内的 tasks/verification/traceability 为准；本文件不替代 validator 契约。

- 阶段：R01 进行中（T01–T04 完成；T05 待批准、T06 未开始）；R02/R03/R04 未开始。
- 基线SHA：00543a53cb22399a4130867a86f5396028c99135（本地 main = origin/main）。
- 工作分支：`release/r01-v031-acceptance`。
- 映射：R01 映射进 active `CHG-20261208-001`，兼容性分析见 `sdd/changes/active/CHG-20261208-001/r01-compatibility.md`。
- 已完成：环境与备份（备份位于仓库外 `nail-media-ai-backups/R01-T01-20261215T225021`，恢复演练通过，原库未被测试写入）；全量基线（pytest 286 passed，SDD validator errors 0，UI --strict findings 0，前端构建通过，API/SQLite 快照已保存）。
- 已完成（2026-12-16）：L01–L18 浏览器业务 UAT 全部通过（隔离副本 `nail-media-ai-uat/R01`，仅离线 fixture，无真实采集）；发现 DEF-01/OB-01..03 与 INCIDENT-R01-01。
- 已按用户指令停止原 API(8000)/Vite(5173)，改用隔离副本 8100/5174。`config/collection.json` 本地未提交修改保留未动。
- 下一步：R01-T05 缺陷处置决策（DEF-01 是否本轮修复）→ T06 全量回归与阶段验收。
- 待用户决策：DEF-01 修复时机；INCIDENT-R01-01 是否为你本人 22:51 的人工保存。
