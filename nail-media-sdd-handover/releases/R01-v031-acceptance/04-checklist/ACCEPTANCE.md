# 验收清单
| ID | 验收条件 | 状态 | 证据 |
|---|---|---|---|
| AC-T01 | 备份可读、原库不被测试写入 | PASS（含 1 项待确认事件） | `sdd/changes/active/CHG-20261208-001/evidence/r01/backup-manifest.txt`；4 库 integrity_check=ok；恢复演练 OK；pytest 前后原库 SHA256 一致。`INCIDENT-R01-01`：22:51:14 UTC 真实库多 1 条 manual_tags，来源待确认 |
| AC-T02 | 原286测试基线不退化，差异有解释 | PASS | `evidence/r01/env.json`；pytest 286 passed / 0 failed / 0 warnings；SDD validator errors 0；UI --strict findings 0；前端构建 exit 0；openapi 30 paths/35 ops |
| AC-T03 | L01-L08逐项记录 | PASS | `evidence/r01/uat-l01-l18.md` §1；仅离线 fixture，无真实采集 |
| AC-T04 | L09-L13及PR6专项记录 | PASS | 同上 L09–L18；含取消、批量、冲突、六轮失败注入、单批一致 |
| AC-T05 | 无未批准阻断缺陷 | PASS（已批准处置） | 阻断 0；`DEF-01` 经用户批准推迟 R02，`OB-01..03` 登记提示项，`INCIDENT-R01-01` 用户确认不回滚并关闭。见 `r01-defects.md`、`02-clarify/DECISIONS.md` D-R01-04/05 |
| AC-T06 | 用户批准R01 | PASS | 全量回归 `evidence/r01/t06-regression.md`（提交 `5e7b436`/`7419664`：286 passed / 0 skipped，validator errors 0，UI 0，构建 exit 0）；**用户于 2026-12-16 批准 R01 阶段验收** |

每项至少包含正例、适用的异常/边界、实际测试节点或人工证据。
AC-T01/AC-T02 为本地实测（2026-12-15），AC-T03/AC-T04 为隔离副本 UAT 实测（2026-12-16）。真实网络采集、真实模型精度、覆盖率与前端单测仍未执行。
