# 当前状态
> 状态从属声明：本目录为项目级进度仪表，验收判据以 `sdd/changes/**` 内的 tasks/verification/traceability 为准；本文件不替代 validator 契约。

- 阶段：R01 进行中（T01、T02 完成；T03–T06 未开始）；R02/R03/R04 未开始。
- 基线SHA：00543a53cb22399a4130867a86f5396028c99135（本地 main = origin/main）。
- 工作分支：`release/r01-v031-acceptance`。
- 映射：R01 映射进 active `CHG-20261208-001`，兼容性分析见 `sdd/changes/active/CHG-20261208-001/r01-compatibility.md`。
- 已完成：环境与备份（备份位于仓库外 `nail-media-ai-backups/R01-T01-20261215T225021`，恢复演练通过，原库未被测试写入）；全量基线（pytest 286 passed，SDD validator errors 0，UI --strict findings 0，前端构建通过，API/SQLite 快照已保存）。
- 未开始：L01–L18 浏览器业务 UAT、缺陷收敛、阶段验收与用户批准。
- 下一步：R01-T03 采集与素材 UAT（L01–L08），使用备份派生隔离副本，禁止真实采集。
- 待用户决策：是否停止本地运行中的 API(8000)/Vite(5173) 写入以便进入 UAT；`config/collection.json` 本地未提交修改是否保留。
