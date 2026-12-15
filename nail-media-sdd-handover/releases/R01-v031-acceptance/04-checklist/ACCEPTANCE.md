# 验收清单
| ID | 验收条件 | 状态 | 证据 |
|---|---|---|---|
| AC-T01 | 备份可读、原库不被测试写入 | PASS | `sdd/changes/active/CHG-20261208-001/evidence/r01/backup-manifest.txt`；4 库 integrity_check=ok；恢复演练 OK；测试前后原库 SHA256 完全一致 |
| AC-T02 | 原286测试基线不退化，差异有解释 | PASS | `evidence/r01/env.json`；pytest 286 passed / 0 failed / 0 warnings；SDD validator errors 0；UI --strict findings 0；前端构建 exit 0；openapi 30 paths/35 ops |
| AC-T03 | L01-L08逐项记录 | NOT_RUN | 待补 |
| AC-T04 | L09-L13及PR6专项记录 | NOT_RUN | 待补 |
| AC-T05 | 无未批准阻断缺陷 | NOT_RUN | 待补 |
| AC-T06 | 用户批准R01 | NOT_RUN | 待补 |

每项至少包含正例、适用的异常/边界、实际测试节点或人工证据。
AC-T01/AC-T02 为本地实测（2026-12-15，分支 `release/r01-v031-acceptance`，基线 00543a5），不代表浏览器或真实采集验收通过。
