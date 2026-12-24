# R01 检查点 Review（T01/T02 完成后）— 2026-12-15

审查范围：`00543a5..1fce545`（3 个提交，63 文件 / +1007 行，全部为文档与证据，无代码变更）
审查角色：本地 Coding Agent 自审 + 可复核命令（不含业务验收批准）

## 1. 是否满足 SDD 九步与治理

| 检查项 | 结论 | 依据 |
|---|---|---|
| 变更集合法性 | PASS | `sdd/scripts/validate.py --collected` errors 0 |
| 规则归属不冲突 | PASS | R01 映射进 CHG-20261208-001，未新建重叠规则；`change.json/traceability.json/acceptance.feature` 未修改 |
| 治理文件未被覆盖 | PASS | `git diff --stat 00543a5..HEAD -- sdd/governance sdd/specs sdd/config.json sdd/scripts AGENTS.md` 为空 |
| 未降低门禁 | PASS | 未改 CI、未加 skip/xfail、未删断言；pytest 仍 286 passed |
| 未伪造结果 | PASS | 全部结果附命令、退出码、证据文件；未执行项明确 NOT_RUN |
| 可追溯 | PASS | 任务 ↔ 验收 ↔ 证据：`tasks.md` R01-T01/T02 ↔ `AC-T01/AC-T02` ↔ `evidence/r01/*` |

## 2. 行为与数据保护（INV-01..07）

| 不变量 | 结论 | 证据 |
|---|---|---|
| INV-01 任务状态/重试/取消/单写锁 | 未触碰代码，状态机无语义变化 | `git diff --name-only` 无 `nail_media/**` |
| INV-02 SHA/来源/去重 | 未触碰；备份与快照保留原值 | `data-snapshot.json`、`sqlite-schema.sql` |
| INV-03 人工标签优先 | 未触碰；备份含 `manual_tags` 16 条、`nail_part_candidates` 32 条 | `backup-manifest.txt` |
| INV-04 冲突不直接确认 | 未触碰 | — |
| INV-05 API 契约 | 契约已快照，未修改任何字段/路径 | `openapi-snapshot.json`（30 paths / 35 ops） |
| INV-06 归档白名单 | 未执行归档/同步 | — |
| INV-07 数据库迁移 | **未执行迁移**；原库测试前后 SHA256 完全一致 | `env.json`、`ORIGINAL_DATA_UNCHANGED=YES` |

生产锁：`production.lock`、`scheduler-worker.lock` 存在且未被删除或改写；本轮未启动/停止任何调度进程。

## 3. 数据备份质量

- 4 个 SQLite 库使用 `mode=ro` + `.backup` 在线备份，`integrity_check` 4/4 为 `ok`。
- 关键表行数与源库逐一相等（media 14 / crawler_assets 191 / image_tags 182 / manual_tags 16 / tag_review_queue 21 / nail_part_candidates 32 / image_clusters 188 / video_assets 14 / image_recommendations 163）。
- 图片 191 张全量复制；config 与元数据（catalog.jsonl、history、collection-history、local-job、sync-history、tag-comparison、reports、job-logs）已备份。
- 恢复演练：备份 catalog 复制到临时目录后可查询、读校验 ok。
- 备份位于仓库外，未入库；`runtime/` 仍在 .gitignore 中。

## 4. 交接规格包兼容性结论

- 可兼容执行；R01 不修改任何现有治理文件。
- 两处**必须**修正后才能直接使用的差异，已在 `r01-compatibility.md` 记录：
  1. 新建 R01 变更并复用 COL/ASSET/TAG-BR-001 会触发 validator 的 `Overlapping active rule` → 改为映射进现有变更。
  2. 交接包 `CQ-001..015`、`UI-001..013`、`INV-01`、`AC-T01`、`L01` 均不符合规则 ID 正则 `^[A-Z]+-[A-Z]+-\d{3}$`；`UI-001..013` 与现有 `ui-standards.md` 重复，应引用不复制。
- 治理版本 1.1.0 升级是连锁改动（需同步全部 change.json 含 archived），留 R02 单独评审。

## 5. 发现的问题（本轮未修，建议登记）

| ID | 问题 | 影响 | 建议阶段 |
|---|---|---|---|
| R01-RV-01 | 交接包 `progress/*` 与 `sdd/changes/**` 状态双源 | 状态可能不一致 | 已在 CURRENT_STATUS.md 加从属声明；R02 收敛为单一来源 |
| R01-RV-02 | `frontend/package-lock.json` 未入库，CI 用 `npm install` | 构建不可复现 | R02 |
| R01-RV-03 | 本地 Node 25 / CI Node 22、PATH 无 `python` | 本地与 CI 结果可能分叉 | R02 固定版本与命令 |
| R01-RV-04 | 本地开发服务（8000/5173）仍在运行 | UAT 期间可能写入真实库 | T03 前需决定：停止服务或用隔离副本端口 |
| R01-RV-05 | `baseline-001` 仍 draft/NOT_RUN | validator 只给警告，不能称基线已验证 | R01 收敛时（需批准） |
| R01-RV-06 | PR6 CI 的 1 warning 在本地未复现 | 警告归因未知 | 不承担结论；R02 记录 warning 基线 |

## 6. 检查点结论

- R01-T01、R01-T02 具备可复核证据，判定 **PASS**（本地自动化层面）。
- R01-T03–T06 仍 **NOT_RUN**；R01 阶段整体 **未完成、未批准**。
- 阻塞/待决策项：是否停止本地开发服务、是否批准进入 T03/T04 浏览器 UAT。
- 未执行、不得声称为通过的项：浏览器 UAT、真实采集、真实模型精度、覆盖率、lint/类型、e2e。