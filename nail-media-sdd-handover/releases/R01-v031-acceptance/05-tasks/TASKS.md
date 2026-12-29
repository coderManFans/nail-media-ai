# 任务依赖
映射说明：本阶段不新建 Change Set，任务映射进现有 active 变更 `sdd/changes/active/CHG-20261208-001`（同为 V0.3.1 本地验收，持有 COL/ASSET/TAG-BR-001）。新建同规则变更会触发 validator 的 `Overlapping active rule`。

| ID | 任务 | 前置 | 交付 | 状态 | 证据 |
|---|---|---|---|---|---|
| T01 | 环境与备份 | 无 | 停止写入检查、备份数据库/配置/素材，记录SHA和版本；使用隔离副本 | DONE | `sdd/changes/active/CHG-20261208-001/evidence/r01/backup-manifest.txt`、`env.json` |
| T02 | 全量基线 | T01 | 运行pytest、SDD/UI validator、前端构建；保存API与SQLite结构快照 | DONE | `evidence/r01/{openapi-snapshot.json,sqlite-schema.sql,data-snapshot.json}` |
| T03 | 采集与素材UAT | T02 | 模拟采集、报告、快照、组合过滤、未知历史、字典弹窗 | DONE | `sdd/changes/active/CHG-20261208-001/evidence/r01/uat-l01-l18.md` |
| T04 | 复核UAT | T02 | 单张/批量、轮询、未知候选、人工覆盖、冲突、取消、公平 | DONE | 同上（L09–L18） |
| T05 | 缺陷收敛 | T03,T04 | 每个缺陷复现、失败测试、最小修复、复测 | DONE（处置已批准） | `sdd/changes/active/CHG-20261208-001/r01-defects.md`；DEF-01 推迟 R02 |
| T06 | 阶段验收 | T05 | 全量回归、证据与风险签字 | 回归 DONE / 批准 TODO | `evidence/r01/t06-regression.md` |
